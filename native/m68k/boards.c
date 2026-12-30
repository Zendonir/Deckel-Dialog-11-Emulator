/*
 * boards.c - several 680x0 boards on one Musashi core (Dialog 11 emulator).
 *
 * Every board has its own CPU context, a 4 KiB page table for directly mapped
 * memory (ROM/RAM held by the host) and host callbacks for everything else.
 */
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include "m68k.h"

#define MAX_BOARDS 8
#define PAGE_BITS 12
#define PAGE_SIZE (1u << PAGE_BITS)
#define PAGE_MASK (PAGE_SIZE - 1)
#define PAGES (1u << (32 - PAGE_BITS))
#define HISTORY 4096
#define MAX_BREAKPOINTS 64
#define MAX_READ_FAULTS 16

typedef uint32_t (*io_read_fn)(int board, uint32_t addr, int size);
typedef void (*io_write_fn)(int board, uint32_t addr, int size, uint32_t value);
typedef int (*ack_fn)(int board, int level);

typedef struct {
    int used, running;
    unsigned cpu_type;
    uint32_t addr_mask;
    uint8_t **rd, **wr;             /* page -> host memory, NULL: callback */
    void *ctx;
    io_read_fn io_read;
    io_write_fn io_write;
    ack_fn ack;
    uint32_t history[HISTORY], history_pos;
    uint64_t instructions;
    uint32_t bp[MAX_BREAKPOINTS], bp_pc;
    int nbp, bp_hit;
    uint32_t faults[MAX_READ_FAULTS];
    int nfaults;
    int watch_on, watch_hit;
    uint32_t watch_lo, watch_hi, watch_addr, watch_pc;
} board_t;

static board_t boards[MAX_BOARDS];
static int cur = -1;

extern void d11_68000_data_read_bus_error(unsigned int address);   /* m68kcpu.c */

/* -- CPU hooks ------------------------------------------------------------ */
void d11_instr_hook(unsigned int pc)
{
    board_t *b = &boards[cur];
    b->history[b->history_pos++ & (HISTORY - 1)] = pc;
    b->instructions++;
    for (int i = 0; i < b->nbp; i++)
        if (b->bp[i] == pc) {
            b->bp_hit = 1;
            b->bp_pc = pc;
            m68k_end_timeslice();
        }
}

static int int_ack(int level)
{
    board_t *b = &boards[cur];
    return b->ack ? b->ack(cur, level) : (int)M68K_INT_ACK_AUTOVECTOR;
}

static void reset_instruction(void) { }

/* -- bus ------------------------------------------------------------------ */
static int one_page(uint32_t a, int size) { return (a & PAGE_MASK) + size <= PAGE_SIZE; }

static uint32_t big_endian(const uint8_t *p, int size)
{
    uint32_t v = 0;
    for (int i = 0; i < size; i++) v = v << 8 | p[i];
    return v;
}

static uint32_t bus_read(uint32_t a, int size)
{
    board_t *b = &boards[cur];
    a &= b->addr_mask;
    if (b->nfaults && b->running && size == 2 && (m68k_get_reg(NULL, M68K_REG_SR) & 0x2000))
        for (int i = 0; i < b->nfaults; i++)
            if (a == b->faults[i]) {           /* empty slot: bus error */
                d11_68000_data_read_bus_error(a);
                return 0xffff;
            }
    if (one_page(a, size)) {
        uint8_t *p = b->rd[a >> PAGE_BITS];
        return p ? big_endian(p + (a & PAGE_MASK), size) : b->io_read(cur, a, size);
    }
    uint32_t v = 0;
    for (int i = 0; i < size; i++) {
        uint32_t x = (a + i) & b->addr_mask;
        uint8_t *p = b->rd[x >> PAGE_BITS];
        v = v << 8 | (p ? p[x & PAGE_MASK] : (uint8_t)b->io_read(cur, x, 1));
    }
    return v;
}

static void bus_write(uint32_t a, int size, uint32_t v)
{
    board_t *b = &boards[cur];
    a &= b->addr_mask;
    if (b->watch_on)
        for (int i = 0; i < size; i++) {
            uint32_t x = (a + i) & b->addr_mask;
            if (x >= b->watch_lo && x <= b->watch_hi) {
                b->watch_hit = 1;
                b->watch_addr = a;
                b->watch_pc = m68k_get_reg(NULL, M68K_REG_PPC);
                m68k_end_timeslice();
                break;
            }
        }
    if (one_page(a, size) && !b->wr[a >> PAGE_BITS] && !b->rd[a >> PAGE_BITS]) {
        b->io_write(cur, a, size, v);
        return;
    }
    for (int i = 0; i < size; i++) {
        uint32_t x = (a + i) & b->addr_mask;
        uint8_t *p = b->wr[x >> PAGE_BITS], d = (uint8_t)(v >> (8 * (size - 1 - i)));
        if (p) p[x & PAGE_MASK] = d;
        else b->io_write(cur, x, 1, d);
    }
}

unsigned int m68k_read_memory_8(unsigned int a) { return bus_read(a, 1); }
unsigned int m68k_read_memory_16(unsigned int a) { return bus_read(a, 2); }
unsigned int m68k_read_memory_32(unsigned int a) { return bus_read(a, 4); }
void m68k_write_memory_8(unsigned int a, unsigned int v) { bus_write(a, 1, v); }
void m68k_write_memory_16(unsigned int a, unsigned int v) { bus_write(a, 2, v); }
void m68k_write_memory_32(unsigned int a, unsigned int v) { bus_write(a, 4, v); }

/* Reads without side effects: unmapped bytes are 0, no callback. */
static uint32_t peek(uint32_t a, int size)
{
    board_t *b = &boards[cur];
    uint32_t v = 0;
    for (int i = 0; i < size; i++) {
        uint32_t x = (a + i) & b->addr_mask;
        uint8_t *p = b->rd[x >> PAGE_BITS];
        v = v << 8 | (p ? p[x & PAGE_MASK] : 0);
    }
    return v;
}
unsigned int m68k_read_disassembler_8(unsigned int a) { return peek(a, 1); }
unsigned int m68k_read_disassembler_16(unsigned int a) { return peek(a, 2); }
unsigned int m68k_read_disassembler_32(unsigned int a) { return peek(a, 4); }

/* -- host interface ------------------------------------------------------- */
static void select_board(int id)
{
    if (cur == id) return;
    if (cur >= 0) m68k_get_context(boards[cur].ctx);
    cur = id;
    m68k_set_context(boards[id].ctx);
}
static void keep(int id) { m68k_get_context(boards[id].ctx); }

int d11_new_board(unsigned cpu_type, io_read_fn r, io_write_fn w, ack_fn ack)
{
    static int initialized = 0;
    if (!initialized) { m68k_init(); initialized = 1; }
    for (int i = 0; i < MAX_BOARDS; i++) {
        if (boards[i].used) continue;
        board_t *b = &boards[i];
        memset(b, 0, sizeof *b);
        b->rd = calloc(PAGES, sizeof *b->rd);
        b->wr = calloc(PAGES, sizeof *b->wr);
        b->ctx = calloc(1, m68k_context_size());
        if (!b->rd || !b->wr || !b->ctx) { free(b->rd); free(b->wr); free(b->ctx); return -1; }
        b->used = 1;
        b->cpu_type = cpu_type;
        b->addr_mask = cpu_type == M68K_CPU_TYPE_68000 ? 0x00ffffff : 0xffffffff;
        b->io_read = r; b->io_write = w; b->ack = ack;
        if (cur >= 0) m68k_get_context(boards[cur].ctx);
        cur = i;
        m68k_set_cpu_type(cpu_type);
        m68k_set_int_ack_callback(int_ack);
        m68k_set_reset_instr_callback(reset_instruction);
        keep(i);
        return i;
    }
    return -1;
}

void d11_free_board(int id)
{
    board_t *b = &boards[id];
    if (id < 0 || id >= MAX_BOARDS || !b->used || b->running) return;
    if (cur == id) cur = -1;
    free(b->rd); free(b->wr); free(b->ctx);
    memset(b, 0, sizeof *b);
}

/* Map host memory at a page-aligned guest address; ptr NULL: back to the callbacks. */
int d11_map(int id, uint32_t start, uint32_t size, uint8_t *ptr, int writable)
{
    board_t *b = &boards[id];
    if (!size || ((start | size) & PAGE_MASK) || (uint64_t)start + size > (uint64_t)b->addr_mask + 1) return -1;
    for (uint32_t o = 0; o < size; o += PAGE_SIZE) {
        b->rd[(start + o) >> PAGE_BITS] = ptr ? ptr + o : NULL;
        b->wr[(start + o) >> PAGE_BITS] = ptr && writable ? ptr + o : NULL;
    }
    return 0;
}

void d11_reset(int id) { select_board(id); m68k_pulse_reset(); keep(id); }

/* About `cycles` CPU cycles. 0: slice done, 1: breakpoint, 2: write watch. */
int d11_run(int id, int cycles)
{
    board_t *b = &boards[id];
    select_board(id);
    b->bp_hit = b->watch_hit = 0;
    b->running = 1;
    m68k_execute(cycles);
    b->running = 0;
    keep(id);
    return b->bp_hit ? 1 : b->watch_hit ? 2 : 0;
}
void d11_stop(void) { m68k_end_timeslice(); }

uint32_t d11_get_reg(int id, int reg) { select_board(id); return m68k_get_reg(NULL, reg); }
void d11_set_reg(int id, int reg, uint32_t v) { select_board(id); m68k_set_reg(reg, v); keep(id); }
void d11_set_irq(int id, int level) { select_board(id); m68k_set_irq(level); keep(id); }
uint64_t d11_instructions(int id) { return boards[id].instructions; }

int d11_set_breakpoints(int id, const uint32_t *pcs, int n)
{
    if (n < 0 || n > MAX_BREAKPOINTS) return -1;
    memcpy(boards[id].bp, pcs, n * sizeof *pcs);
    boards[id].nbp = n;
    return 0;
}
uint32_t d11_bp_pc(int id) { return boards[id].bp_pc; }

/* Word reads of these addresses end in a bus error (68000, supervisor mode). */
int d11_set_read_faults(int id, const uint32_t *addresses, int n)
{
    if (n < 0 || n > MAX_READ_FAULTS || boards[id].cpu_type != M68K_CPU_TYPE_68000) return -1;
    memcpy(boards[id].faults, addresses, n * sizeof *addresses);
    boards[id].nfaults = n;
    return 0;
}

void d11_set_watch(int id, int on, uint32_t lo, uint32_t hi)
{
    boards[id].watch_on = on; boards[id].watch_lo = lo; boards[id].watch_hi = hi;
}
uint32_t d11_watch_addr(int id) { return boards[id].watch_addr; }
uint32_t d11_watch_pc(int id) { return boards[id].watch_pc; }

/* The last n executed PCs, oldest first. */
int d11_history(int id, uint32_t *out, int n)
{
    board_t *b = &boards[id];
    uint32_t have = b->history_pos < HISTORY ? b->history_pos : HISTORY;
    if (n < 0) return 0;
    if ((uint32_t)n > have) n = (int)have;
    for (int i = 0; i < n; i++) out[i] = b->history[(b->history_pos - n + i) & (HISTORY - 1)];
    return n;
}

uint32_t d11_peek(int id, uint32_t a, int size) { select_board(id); return peek(a, size); }
uint32_t d11_read(int id, uint32_t a, int size) { select_board(id); return bus_read(a, size); }
void d11_write(int id, uint32_t a, int size, uint32_t v) { select_board(id); bus_write(a, size, v); }
int d11_disasm(int id, uint32_t pc, char *buf) { select_board(id); return m68k_disassemble(buf, pc, boards[id].cpu_type); }
