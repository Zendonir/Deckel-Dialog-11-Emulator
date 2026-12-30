/*
 * bridge.cpp - C interface to the Z8002 core for the NPC board (PLC processor).
 *
 * Bus spaces: 0 program, 1 data, 2 stack, 3 I/O, 4 special I/O,
 * 5 program references in normal mode (after npc_split_normal_program).
 * Callbacks are synchronous and must not call back into the CPU. A negative
 * read or a non-zero write result is a bus fault: the CPU then needs a reset.
 */
#include <stdint.h>
#include <z8000/z8000.h>
#include <z8000/z8000dasm.h>
#include <cstring>
#include <sstream>
#include <algorithm>

typedef int32_t (*npc_read_fn)(void *, int, uint32_t, int);
typedef int (*npc_write_fn)(void *, int, uint32_t, int, uint16_t, uint16_t);
typedef int32_t (*npc_ack_fn)(void *, int);
typedef struct npc_state {
    uint32_t pc;
    uint16_t fcw, reg[16];
    uint64_t cycles;
    int halted, fault;
} npc_state;

namespace {
constexpr int NORMAL_PROGRAM = 5;
struct BusFault {};
struct Callbacks {
    void *ctx;
    npc_read_fn read;
    npc_write_fn write;
    /* Optional host-mapped pages (256 bytes) for program/data/stack and
       the optional normal-mode program space 5 (table index 3); unmapped
       pages and all I/O go to the callbacks. */
    uint8_t *page[4][256] = {};
    bool page_w[4][256] = {};
    static int table(int space) { return space < 3 ? space : space == NORMAL_PROGRAM ? 3 : -1; }
    uint16_t get(int space, uint32_t address, int width) {
        if (table(space) >= 0) {
            const uint32_t a = address & 0xffffu;
            if (uint8_t *p = page[table(space)][a >> 8]) {
                if (width == 1) return p[a & 0xff];
                if ((a & 0xff) != 0xff) return static_cast<uint16_t>((p[a & 0xff] << 8) | p[(a & 0xff) + 1]);
            }
        }
        const auto v = read(ctx, space, address & 0xffffu, width);
        if (v < 0 || v > (width == 1 ? 255 : 65535)) throw BusFault{};
        return static_cast<uint16_t>(v);
    }
    void put(int space, uint32_t address, int width, uint16_t value, uint16_t mask) {
        if (table(space) >= 0) {
            const uint32_t a = address & 0xffffu;
            uint8_t *p = page[table(space)][a >> 8];
            if (p && page_w[table(space)][a >> 8] && (width == 1 || (a & 0xff) != 0xff)) {
                if (width == 1) { p[a & 0xff] = static_cast<uint8_t>((p[a & 0xff] & ~mask) | (value & mask)); return; }
                const uint16_t old = static_cast<uint16_t>((p[a & 0xff] << 8) | p[(a & 0xff) + 1]);
                const uint16_t v = static_cast<uint16_t>((old & ~mask) | (value & mask));
                p[a & 0xff] = static_cast<uint8_t>(v >> 8); p[(a & 0xff) + 1] = static_cast<uint8_t>(v);
                return;
            }
        }
        if (write(ctx, space, address & 0xffffu, width, value, mask))
            throw BusFault{};
    }
};
class Memory final : public z8000_memory_bus {
    Callbacks &cb;
    int space;
public:
    /* Program bus only: when set, references made while FCW S/N is clear
       (normal mode) use space 5 instead of 0 (N/S pin decode, optional). */
    const uint16_t *normal_fcw = nullptr;
    /* The reset sequence reads FCW/PC while FCW is still 0; the N/S pin
       is only trusted once the CPU has run in system mode since reset. */
    bool seen_system = false;
    Memory(Callbacks &c, int s) : cb(c), space(s) {}
    int now() {
        if (!normal_fcw) return space;
        if (*normal_fcw & 0x4000) { seen_system = true; return space; }
        return seen_system ? NORMAL_PROGRAM : space;
    }
    uint8_t read_byte(uint32_t a) override { return cb.get(now(), a, 1); }
    uint16_t read_word(uint32_t a) override { return cb.get(now(), a, 2); }
    void write_byte(uint32_t a, uint8_t v) override { cb.put(now(),a,1,v,0xff); }
    void write_word(uint32_t a, uint16_t v) override { cb.put(now(),a,2,v,0xffff); }
    void write_word(uint32_t a, uint16_t v, uint16_t mask) override {
        cb.put(now(),a,2,v,mask);
    }
};
class IO final : public z8000_io_bus {
    Callbacks &cb;
    static int space(int mode) {
        if (mode != 0 && mode != 1) throw BusFault{};
        return 3 + mode;
    }
public:
    explicit IO(Callbacks &c) : cb(c) {}
    uint8_t read_byte(uint16_t a,int m) override { return cb.get(space(m),a,1); }
    uint16_t read_word(uint16_t a,int m) override { return cb.get(space(m),a,2); }
    void write_byte(uint16_t a,uint8_t v,int m) override { cb.put(space(m),a,1,v,0xff); }
    void write_word(uint16_t a,uint16_t v,int m) override { cb.put(space(m),a,2,v,0xffff); }
};
struct Handle {
    Callbacks cb;
    Memory program, data, stack;
    IO io;
    z8002_device cpu;
    bool fault = false;
    npc_ack_fn ack = nullptr;
    int step() { return cpu.step(); }
    static uint16_t acknowledge(void *ctx,int line) {
        auto &h=*static_cast<Handle *>(ctx);
        if (!h.ack) throw BusFault{};
        const int32_t v=h.ack(h.cb.ctx,line);
        if (v<0 || v>65535) throw BusFault{};
        return static_cast<uint16_t>(v);
    }
    Handle(void *ctx,npc_read_fn read,npc_write_fn write)
        : cb{ctx,read,write}, program(cb,0), data(cb,1), stack(cb,2), io(cb) {
        cpu.set_program_memory(&program);
        cpu.set_data_memory(&data);
        cpu.set_stack_memory(&stack);
        cpu.set_io(&io);
        cpu.reset();
    }
};
}
#ifdef _WIN32
#define API __declspec(dllexport)
#else
#define API
#endif
extern "C" {
API void *npc_create(void *ctx,npc_read_fn read,npc_write_fn write) {
    if (!read || !write) return nullptr;
    try { return new Handle(ctx,read,write); } catch (...) { return nullptr; }
}
API void npc_destroy(void *handle) { delete static_cast<Handle *>(handle); }
API int npc_reset(void *handle) {
    if (!handle) return -1;
    auto &h=*static_cast<Handle *>(handle);
    try { h.cpu.reset(); h.program.seen_system=false; h.fault=false;
        return 0; }
    catch (...) { h.fault=true; return -1; }
}
API int npc_step(void *handle) {
    if (!handle) return -1;
    auto &h=*static_cast<Handle *>(handle);
    if (h.fault) return -1;
    try {
        const int n=h.step();
        if (n<0) h.fault=true;
        return n;
    } catch (...) { h.fault=true; return -1; }
}
API int npc_run(void *handle,int cycles) {
    if (!handle) return -1;
    auto &h=*static_cast<Handle *>(handle);
    if (h.fault) return -1;
    int done=0;
    try {
        while (done<cycles) {
            const int n=h.step();
            if (n<0) { h.fault=true; return -1; }
            if (n==0) break;
            done+=n;
        }
    } catch (...) { h.fault=true; return -1; }
    return done;
}
API int npc_get_state(void *handle,npc_state *out) {
    if (!handle || !out) return -1;
    auto &h=*static_cast<Handle *>(handle);
    out->pc=h.cpu.get_pc();
    out->fcw=h.cpu.get_fcw();
    for (int i=0;i<16;++i) out->reg[i]=h.cpu.get_reg(i);
    out->cycles=h.cpu.get_cycles();
    out->halted=h.cpu.is_halted();
    out->fault=h.fault;
    return 0;
}
API int npc_map(void *handle,int space,uint32_t start,uint32_t size,uint8_t *ptr,int writable) {
    const int t=Callbacks::table(space);
    if (!handle || t<0 || (start|size)&0xff || start+size>0x10000) return -1;
    auto &h=*static_cast<Handle *>(handle);
    for (uint32_t o=0;o<size;o+=256) {
        h.cb.page[t][(start+o)>>8]=ptr?ptr+o:nullptr;
        h.cb.page_w[t][(start+o)>>8]=ptr && writable;
    }
    return 0;
}
API int npc_split_normal_program(void *handle,int enable) {
    if (!handle || (enable!=0 && enable!=1)) return -1;
    auto &h=*static_cast<Handle *>(handle);
    h.program.normal_fcw=enable ? h.cpu.get_fcw_ptr() : nullptr;
    h.program.seen_system=false;
    return 0;
}
API int npc_set_irq_ack(void *handle,npc_ack_fn ack) {
    if (!handle) return -1;
    auto &h=*static_cast<Handle *>(handle);
    if (h.fault) return -1;
    h.ack=ack;
    h.cpu.set_irq_ack(ack ? &Handle::acknowledge : nullptr, &h);
    return 0;
}
API int npc_irq(void *handle,int line,int active,uint16_t vector) {
    if (!handle || line<0 || line>2 || (active!=0 && active!=1)) return -1;
    auto &h=*static_cast<Handle *>(handle);
    if (h.fault) return -1;
    const int lines[]={z8000_device::NVI_LINE,z8000_device::VI_LINE,z8000_device::NMI_LINE};
    try {
        if ((line==0 || line==1) && active)
            h.cpu.set_input_line_and_vector(lines[line],active,vector);
        else
            h.cpu.set_input_line(lines[line],active);
        return 0;
    } catch (...) { h.fault=true; return -1; }
}
struct DasmConfig : z8000_disassembler::config {
    bool get_segmented_mode() const override { return false; }
};
API int npc_disasm(const uint8_t *image,uint32_t size,uint32_t pc,char *out,uint32_t outlen) {
    if (!image || !out || !outlen || pc>=size || (pc&1)) return -1;
    try {
        DasmConfig config;
        z8000_disassembler dis(&config);
        data_buffer buffer(image,size);
        std::ostringstream text;
        const unsigned length=dis.disassemble(text,pc,buffer,buffer)&0xffffu;
        const std::string s=text.str();
        const size_t n=std::min<size_t>(s.size(),outlen-1);
        std::memcpy(out,s.data(),n);
        out[n]=0;
        return length ? static_cast<int>(length) : 2;
    } catch (...) { return -1; }
}
}
