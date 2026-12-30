/*
 * m6809.c - compact MC6809 interpreter for the Dialog 11 NBP (operator panel).
 * Written for this project. Memory: 256-byte page table, unmapped pages go to
 * a host callback (peripherals). Cycle counts are approximate.
 */
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

typedef uint8_t (*r6809_fn)(int id, uint16_t a);
typedef void (*w6809_fn)(int id, uint16_t a, uint8_t v);

#define CC_C 0x01
#define CC_V 0x02
#define CC_Z 0x04
#define CC_N 0x08
#define CC_I 0x10
#define CC_H 0x20
#define CC_F 0x40
#define CC_E 0x80

typedef struct {
    uint8_t a, b, dp, cc;
    uint16_t x, y, u, s, pc;
    uint8_t *rd[256], *wr[256];
    r6809_fn rf; w6809_fn wf;
    int id;
    int irq, firq, nmi, nmi_armed, nmi_prev;
    int waiting;      /* CWAI */
    int syncing;      /* SYNC */
    uint64_t cycles, instructions;
    int illegal; uint16_t illegal_pc;
    uint16_t ring[1024]; uint32_t ring_pos;
} cpu6809;

#define MAXC 4
static cpu6809 cpus[MAXC];
static cpu6809 *C;

static inline uint8_t RB(uint16_t a) { uint8_t *p = C->rd[a >> 8]; return p ? p[a & 255] : C->rf(C->id, a); }
static inline void WB(uint16_t a, uint8_t v) { uint8_t *p = C->wr[a >> 8]; if (p) p[a & 255] = v; else if (!C->rd[a >> 8]) C->wf(C->id, a, v); }
static inline uint16_t RW(uint16_t a) { return (RB(a) << 8) | RB(a + 1); }
static inline void WW(uint16_t a, uint16_t v) { WB(a, v >> 8); WB(a + 1, v); }
static inline uint8_t F8(void) { return RB(C->pc++); }
static inline uint16_t F16(void) { uint16_t v = RW(C->pc); C->pc += 2; return v; }
#define D ((uint16_t)((C->a << 8) | C->b))
static inline void setD(uint16_t v) { C->a = v >> 8; C->b = v; }

static inline void push8s(uint8_t v) { WB(--C->s, v); }
static inline void push16s(uint16_t v) { WB(--C->s, v); WB(--C->s, v >> 8); }
static inline uint8_t pull8s(void) { return RB(C->s++); }
static inline uint16_t pull16s(void) { uint16_t v = RB(C->s++) << 8; return v | RB(C->s++); }
static inline void push8u(uint8_t v) { WB(--C->u, v); }
static inline void push16u(uint16_t v) { WB(--C->u, v); WB(--C->u, v >> 8); }
static inline uint8_t pull8u(void) { return RB(C->u++); }
static inline uint16_t pull16u(void) { uint16_t v = RB(C->u++) << 8; return v | RB(C->u++); }

static inline void nz8(uint8_t v) { C->cc &= ~(CC_N | CC_Z | CC_V); if (!v) C->cc |= CC_Z; if (v & 0x80) C->cc |= CC_N; }
static inline void nz16(uint16_t v) { C->cc &= ~(CC_N | CC_Z | CC_V); if (!v) C->cc |= CC_Z; if (v & 0x8000) C->cc |= CC_N; }

static uint8_t add8(uint8_t a, uint8_t b, int carry)
{
    unsigned r = a + b + carry;
    C->cc &= ~(CC_H | CC_N | CC_Z | CC_V | CC_C);
    if (((a & 15) + (b & 15) + carry) & 0x10) C->cc |= CC_H;
    if (r & 0x100) C->cc |= CC_C;
    if (~(a ^ b) & (a ^ r) & 0x80) C->cc |= CC_V;
    if (!(r & 0xff)) C->cc |= CC_Z;
    if (r & 0x80) C->cc |= CC_N;
    return r;
}
static uint8_t sub8(uint8_t a, uint8_t b, int borrow)
{
    unsigned r = a - b - borrow;
    C->cc &= ~(CC_N | CC_Z | CC_V | CC_C);
    if (r & 0x100) C->cc |= CC_C;
    if ((a ^ b) & (a ^ r) & 0x80) C->cc |= CC_V;
    if (!(r & 0xff)) C->cc |= CC_Z;
    if (r & 0x80) C->cc |= CC_N;
    return r;
}
static uint16_t add16(uint16_t a, uint16_t b)
{
    uint32_t r = a + b;
    C->cc &= ~(CC_N | CC_Z | CC_V | CC_C);
    if (r & 0x10000) C->cc |= CC_C;
    if (~(a ^ b) & (a ^ r) & 0x8000) C->cc |= CC_V;
    if (!(r & 0xffff)) C->cc |= CC_Z;
    if (r & 0x8000) C->cc |= CC_N;
    return r;
}
static uint16_t sub16(uint16_t a, uint16_t b)
{
    uint32_t r = a - b;
    C->cc &= ~(CC_N | CC_Z | CC_V | CC_C);
    if (r & 0x10000) C->cc |= CC_C;
    if ((a ^ b) & (a ^ r) & 0x8000) C->cc |= CC_V;
    if (!(r & 0xffff)) C->cc |= CC_Z;
    if (r & 0x8000) C->cc |= CC_N;
    return r;
}

/* read-modify-write unary ops; op = low nibble of opcode */
static int rmw(int op, uint8_t *v)
{
    uint8_t x = *v, r;
    switch (op) {
    case 0x0: r = sub8(0, x, 0); break;                                         /* NEG */
    case 0x3: r = ~x; nz8(r); C->cc |= CC_C; break;                              /* COM */
    case 0x4: r = x >> 1; C->cc = (C->cc & ~(CC_N | CC_Z | CC_C)) | (x & 1) | (r ? 0 : CC_Z); break; /* LSR */
    case 0x6: r = (x >> 1) | ((C->cc & CC_C) << 7);                              /* ROR */
        C->cc = (C->cc & ~(CC_N | CC_Z | CC_C)) | (x & 1); if (!r) C->cc |= CC_Z; if (r & 0x80) C->cc |= CC_N; break;
    case 0x7: r = (x >> 1) | (x & 0x80);                                         /* ASR */
        C->cc = (C->cc & ~(CC_N | CC_Z | CC_C)) | (x & 1); if (!r) C->cc |= CC_Z; if (r & 0x80) C->cc |= CC_N; break;
    case 0x8: r = x << 1;                                                         /* ASL */
        C->cc &= ~(CC_N | CC_Z | CC_V | CC_C); if (x & 0x80) C->cc |= CC_C; if ((x ^ r) & 0x80) C->cc |= CC_V;
        if (!r) C->cc |= CC_Z; if (r & 0x80) C->cc |= CC_N; break;
    case 0x9: r = (x << 1) | (C->cc & CC_C);                                     /* ROL */
        C->cc &= ~(CC_N | CC_Z | CC_V | CC_C); if (x & 0x80) C->cc |= CC_C; if ((x ^ r) & 0x80) C->cc |= CC_V;
        if (!r) C->cc |= CC_Z; if (r & 0x80) C->cc |= CC_N; break;
    case 0xA: r = x - 1; C->cc &= ~(CC_N | CC_Z | CC_V); if (x == 0x80) C->cc |= CC_V; if (!r) C->cc |= CC_Z; if (r & 0x80) C->cc |= CC_N; break; /* DEC */
    case 0xC: r = x + 1; C->cc &= ~(CC_N | CC_Z | CC_V); if (x == 0x7f) C->cc |= CC_V; if (!r) C->cc |= CC_Z; if (r & 0x80) C->cc |= CC_N; break; /* INC */
    case 0xD: nz8(x); return 0;                                                   /* TST */
    case 0xF: r = 0; C->cc = (C->cc & ~(CC_N | CC_V | CC_C)) | CC_Z; break;       /* CLR */
    default: return -1;
    }
    *v = r;
    return 1;
}

static uint16_t *idxreg(int rr)
{
    switch (rr & 3) { case 0: return &C->x; case 1: return &C->y; case 2: return &C->u; default: return &C->s; }
}

static uint16_t ea_indexed(void)
{
    uint8_t pb = F8();
    uint16_t *r = idxreg(pb >> 5);
    uint16_t ea;
    if (!(pb & 0x80)) {
        int8_t off = pb & 0x10 ? (int8_t)(pb | 0xe0) : (pb & 0x1f);
        return *r + off;
    }
    switch (pb & 0x0f) {
    case 0x0: ea = *r; *r += 1; break;
    case 0x1: ea = *r; *r += 2; break;
    case 0x2: *r -= 1; ea = *r; break;
    case 0x3: *r -= 2; ea = *r; break;
    case 0x4: ea = *r; break;
    case 0x5: ea = *r + (int8_t)C->b; break;
    case 0x6: ea = *r + (int8_t)C->a; break;
    case 0x8: { int8_t o = F8(); ea = *r + o; break; }
    case 0x9: { uint16_t o = F16(); ea = *r + o; break; }
    case 0xB: ea = *r + D; break;
    case 0xC: { int8_t o = F8(); ea = C->pc + o; break; }
    case 0xD: { uint16_t o = F16(); ea = C->pc + o; break; }
    case 0xF: ea = F16(); break;
    default: C->illegal = 1; ea = 0; break;
    }
    if (pb & 0x10) ea = RW(ea);
    return ea;
}

static uint16_t ea_mode(int mode)
{
    switch (mode) {
    case 1: return (C->dp << 8) | F8();      /* direct */
    case 2: return ea_indexed();
    case 3: return F16();                    /* extended */
    }
    return 0;
}

static uint16_t *reg16(int n)
{
    switch (n) { case 1: return &C->x; case 2: return &C->y; case 3: return &C->u; case 4: return &C->s; case 5: return &C->pc; }
    return NULL;
}
static uint16_t get_r(int n)
{
    switch (n) {
    case 0: return D; case 1: return C->x; case 2: return C->y; case 3: return C->u; case 4: return C->s; case 5: return C->pc;
    case 8: return 0xff00 | C->a; case 9: return 0xff00 | C->b; case 10: return 0xff00 | C->cc; case 11: return 0xff00 | C->dp;
    }
    return 0xffff;
}
static void set_r(int n, uint16_t v)
{
    switch (n) {
    case 0: setD(v); break; case 1: C->x = v; break; case 2: C->y = v; break; case 3: C->u = v; break;
    case 4: C->s = v; break; case 5: C->pc = v; break;
    case 8: C->a = v; break; case 9: C->b = v; break; case 10: C->cc = v; break; case 11: C->dp = v; break;
    }
}

static int cond(int c)
{
    int cc = C->cc, n = !!(cc & CC_N), z = !!(cc & CC_Z), v = !!(cc & CC_V), cy = !!(cc & CC_C);
    switch (c & 15) {
    case 0: return 1; case 1: return 0;
    case 2: return !(cy || z); case 3: return cy || z;
    case 4: return !cy; case 5: return cy;
    case 6: return !z; case 7: return z;
    case 8: return !v; case 9: return v;
    case 10: return !n; case 11: return n;
    case 12: return n == v; case 13: return n != v;
    case 14: return !z && n == v; default: return z || n != v;
    }
}

static void push_all(void)
{
    push16s(C->pc); push16s(C->u); push16s(C->y); push16s(C->x);
    push8s(C->dp); push8s(C->b); push8s(C->a); push8s(C->cc);
}

static void psh(int user, uint8_t m)
{
    void (*p8)(uint8_t) = user ? push8u : push8s;
    void (*p16)(uint16_t) = user ? push16u : push16s;
    if (m & 0x80) p16(C->pc);
    if (m & 0x40) p16(user ? C->s : C->u);
    if (m & 0x20) p16(C->y);
    if (m & 0x10) p16(C->x);
    if (m & 0x08) p8(C->dp);
    if (m & 0x04) p8(C->b);
    if (m & 0x02) p8(C->a);
    if (m & 0x01) p8(C->cc);
}
static void pul(int user, uint8_t m)
{
    uint8_t (*q8)(void) = user ? pull8u : pull8s;
    uint16_t (*q16)(void) = user ? pull16u : pull16s;
    if (m & 0x01) C->cc = q8();
    if (m & 0x02) C->a = q8();
    if (m & 0x04) C->b = q8();
    if (m & 0x08) C->dp = q8();
    if (m & 0x10) C->x = q16();
    if (m & 0x20) C->y = q16();
    if (m & 0x40) { if (user) C->s = q16(); else C->u = q16(); }
    if (m & 0x80) C->pc = q16();
}

static int interrupts(void)
{
    if (C->nmi && C->nmi_armed) {
        C->nmi = 0;
        C->waiting = C->syncing = 0;
        C->cc |= CC_E; push_all(); C->cc |= CC_I | CC_F; C->pc = RW(0xfffc); return 19;
    }
    if (C->firq && !(C->cc & CC_F)) {
        C->syncing = 0;
        if (C->waiting) { C->waiting = 0; } else { C->cc &= ~CC_E; push16s(C->pc); push8s(C->cc); }
        C->cc |= CC_I | CC_F; C->pc = RW(0xfff6); return 10;
    }
    if (C->irq && !(C->cc & CC_I)) {
        C->syncing = 0;
        if (C->waiting) { C->waiting = 0; } else { C->cc |= CC_E; push_all(); }
        C->cc |= CC_I; C->pc = RW(0xfff8); return 19;
    }
    if (C->syncing && (C->irq || C->firq || C->nmi)) C->syncing = 0;
    return 0;
}

/* Execute one instruction. Returns cycles. */
static int step(void)
{
    int cyc = interrupts();
    if (cyc) return cyc;
    if (C->waiting || C->syncing) return 4;
    C->ring[C->ring_pos++ & 1023] = C->pc;
    C->instructions++;
    uint16_t opc = C->pc;
    uint8_t op = F8();
    int page = 0;
    if (op == 0x10 || op == 0x11) { page = op == 0x10 ? 2 : 3; op = F8(); }

    if (page) {
        if (page == 2 && op >= 0x21 && op <= 0x2f) { uint16_t o = F16(); if (cond(op)) { C->pc += o; return 6; } return 5; }
        if (op == 0x3f) { C->cc |= CC_E; push_all(); C->pc = RW(page == 2 ? 0xfff4 : 0xfff2); return 20; }
        int hi = op & 0xf0, lo = op & 0x0f;
        int mode = hi == 0x80 || hi == 0xc0 ? 0 : hi == 0x90 || hi == 0xd0 ? 1 : hi == 0xa0 || hi == 0xe0 ? 2 : hi == 0xb0 || hi == 0xf0 ? 3 : -1;
        if (mode < 0) goto illegal;
        uint16_t val = 0, ea = 0;
        int store = (lo == 0xf) || (lo == 0xd);
        if (mode == 0) { if (store) goto illegal; val = F16(); }
        else { ea = ea_mode(mode); if (!store) val = RW(ea); }
        if (page == 2) {
            if (hi < 0xc0) {
                switch (lo) {
                case 0x3: sub16(D, val); return 5;            /* CMPD */
                case 0xc: sub16(C->y, val); return 5;         /* CMPY */
                case 0xe: C->y = val; nz16(val); return 4;    /* LDY */
                case 0xf: WW(ea, C->y); nz16(C->y); return 5; /* STY */
                }
            } else {
                switch (lo) {
                case 0xe: C->s = val; nz16(val); C->nmi_armed = 1; return 4;   /* LDS */
                case 0xf: WW(ea, C->s); nz16(C->s); return 5;                  /* STS */
                }
            }
        } else if (hi < 0xc0) {
            switch (lo) {
            case 0x3: sub16(C->u, val); return 5;     /* CMPU */
            case 0xc: sub16(C->s, val); return 5;     /* CMPS */
            }
        }
        goto illegal;
    }

    if (op < 0x10 || (op >= 0x40 && op < 0x80)) {
        int lo = op & 15, hi = op >> 4;
        if (hi == 4 || hi == 5) {
            uint8_t *r = hi == 4 ? &C->a : &C->b;
            if (rmw(lo, r) < 0) goto illegal;
            return 2;
        }
        int mode = hi == 0 ? 1 : hi == 6 ? 2 : 3;
        uint16_t ea = ea_mode(mode);
        if (lo == 0xe) { C->pc = ea; return 3; }                     /* JMP */
        if (lo == 0xf) { uint8_t v = 0; rmw(0xf, &v); WB(ea, 0); return 6; }
        uint8_t v = RB(ea);
        int r = rmw(lo, &v);
        if (r < 0) goto illegal;
        if (r > 0) WB(ea, v);
        return 6;
    }

    if (op >= 0x20 && op < 0x30) { int8_t o = F8(); if (cond(op)) C->pc += o; return 3; }

    switch (op) {
    case 0x12: return 2;                                              /* NOP */
    case 0x13: C->syncing = 1; return 4;                              /* SYNC */
    case 0x16: { uint16_t o = F16(); C->pc += o; return 5; }          /* LBRA */
    case 0x17: { uint16_t o = F16(); push16s(C->pc); C->pc += o; return 9; } /* LBSR */
    case 0x19: {                                                       /* DAA */
        uint8_t a = C->a, cf = 0, lsn = a & 15, msn = a >> 4;
        if ((C->cc & CC_H) || lsn > 9) cf |= 0x06;
        if ((C->cc & CC_C) || msn > 9 || (msn > 8 && lsn > 9)) cf |= 0x60;
        unsigned r = a + cf;
        C->a = r; C->cc &= ~(CC_N | CC_Z | CC_V); if (r & 0x100) C->cc |= CC_C;
        if (!C->a) C->cc |= CC_Z; if (C->a & 0x80) C->cc |= CC_N; return 2; }
    case 0x1a: C->cc |= F8(); return 3;                               /* ORCC */
    case 0x1c: C->cc &= F8(); return 3;                               /* ANDCC */
    case 0x1d: C->a = (C->b & 0x80) ? 0xff : 0; nz16(D); return 2;    /* SEX */
    case 0x1e: { uint8_t pb = F8(); uint16_t t1 = get_r(pb >> 4), t2 = get_r(pb & 15); set_r(pb >> 4, t2); set_r(pb & 15, t1); return 8; }
    case 0x1f: { uint8_t pb = F8(); set_r(pb & 15, get_r(pb >> 4)); if ((pb & 15) == 4) C->nmi_armed = 1; return 6; }
    case 0x30: C->x = ea_indexed(); C->cc = (C->cc & ~CC_Z) | (C->x ? 0 : CC_Z); return 4;
    case 0x31: C->y = ea_indexed(); C->cc = (C->cc & ~CC_Z) | (C->y ? 0 : CC_Z); return 4;
    case 0x32: C->s = ea_indexed(); C->nmi_armed = 1; return 4;
    case 0x33: C->u = ea_indexed(); return 4;
    case 0x34: psh(0, F8()); return 5;
    case 0x35: pul(0, F8()); return 5;
    case 0x36: psh(1, F8()); return 5;
    case 0x37: pul(1, F8()); return 5;
    case 0x39: C->pc = pull16s(); return 5;                           /* RTS */
    case 0x3a: C->x += C->b; return 3;                                /* ABX */
    case 0x3b:                                                         /* RTI */
        C->cc = pull8s();
        if (C->cc & CC_E) { C->a = pull8s(); C->b = pull8s(); C->dp = pull8s(); C->x = pull16s(); C->y = pull16s(); C->u = pull16s(); }
        C->pc = pull16s(); return 6;
    case 0x3c: C->cc &= F8(); C->cc |= CC_E; push_all(); C->waiting = 1; return 20; /* CWAI */
    case 0x3d: { uint16_t r = C->a * C->b; setD(r); C->cc &= ~(CC_Z | CC_C); if (!r) C->cc |= CC_Z; if (r & 0x80) C->cc |= CC_C; return 11; }
    case 0x3f: C->cc |= CC_E; push_all(); C->cc |= CC_I | CC_F; C->pc = RW(0xfffa); return 19; /* SWI */
    case 0x8d: { int8_t o = F8(); push16s(C->pc); C->pc += o; return 7; }  /* BSR */
    }

    if (op >= 0x80) {
        int hi = op >> 4, lo = op & 15;
        int isb = hi >= 0xc;
        int mode = (hi & 3);              /* 0 imm, 1 dir, 2 idx, 3 ext */
        uint8_t *r = isb ? &C->b : &C->a;
        int wide = (lo == 3 || lo == 0xc || lo == 0xe);
        /* stores */
        if (lo == 0x7) { if (mode == 0) goto illegal; uint16_t ea = ea_mode(mode); WB(ea, *r); nz8(*r); return 4; }
        if (lo == 0xd && isb) { if (mode == 0) goto illegal; uint16_t ea = ea_mode(mode); WW(ea, D); nz16(D); return 5; }
        if (lo == 0xf) {
            if (mode == 0) goto illegal;
            uint16_t ea = ea_mode(mode), v = isb ? C->u : C->x; WW(ea, v); nz16(v); return 5;
        }
        if (lo == 0xd && !isb) {                                          /* JSR */
            if (mode == 0) goto illegal;
            uint16_t ea = ea_mode(mode); push16s(C->pc); C->pc = ea; return 7;
        }
        uint16_t val;
        if (mode == 0) val = wide ? F16() : F8();
        else { uint16_t ea = ea_mode(mode); val = wide ? RW(ea) : RB(ea); }
        switch (lo) {
        case 0x0: *r = sub8(*r, val, 0); break;
        case 0x1: sub8(*r, val, 0); break;
        case 0x2: *r = sub8(*r, val, C->cc & CC_C); break;
        case 0x3: if (isb) setD(add16(D, val)); else setD(sub16(D, val)); break;  /* ADDD / SUBD */
        case 0x4: *r &= val; nz8(*r); break;
        case 0x5: nz8(*r & val); break;
        case 0x6: *r = val; nz8(*r); break;
        case 0x8: *r ^= val; nz8(*r); break;
        case 0x9: *r = add8(*r, val, C->cc & CC_C); break;
        case 0xa: *r |= val; nz8(*r); break;
        case 0xb: *r = add8(*r, val, 0); break;
        case 0xc: if (isb) { setD(val); nz16(val); } else sub16(C->x, val); break; /* LDD / CMPX */
        case 0xe: if (isb) C->u = val; else C->x = val; nz16(val); break;           /* LDU / LDX */
        default: goto illegal;
        }
        return mode == 0 ? 2 : 4;
    }

illegal:
    C->illegal = 1; C->illegal_pc = opc;
    return 2;
}

/* ------------------------------------------------------------------ */
int m6809_new(r6809_fn rf, w6809_fn wf)
{
    for (int i = 0; i < MAXC; i++) {
        if (cpus[i].rf) continue;
        memset(&cpus[i], 0, sizeof cpus[i]);
        cpus[i].rf = rf; cpus[i].wf = wf; cpus[i].id = i;
        return i;
    }
    return -1;
}
void m6809_free(int id) { if (id >= 0 && id < MAXC) cpus[id].rf = NULL; }
int m6809_map(int id, uint16_t start, uint32_t size, uint8_t *ptr, int writable)
{
    cpu6809 *c = &cpus[id];
    if ((start | size) & 255) return -1;
    for (uint32_t o = 0; o < size; o += 256) {
        c->rd[(start + o) >> 8] = ptr ? ptr + o : NULL;
        c->wr[(start + o) >> 8] = (ptr && writable) ? ptr + o : NULL;
    }
    return 0;
}
void m6809_reset(int id)
{
    C = &cpus[id];
    C->cc = CC_I | CC_F; C->dp = 0; C->nmi_armed = 0; C->waiting = C->syncing = 0; C->illegal = 0;
    C->pc = RW(0xfffe);
}
/* Run for at least `cycles`. Returns 0 normally, 1 on illegal opcode. */
int m6809_run(int id, int cycles)
{
    C = &cpus[id];
    int done = 0;
    while (done < cycles) {
        done += step();
        if (C->illegal) break;
    }
    C->cycles += done;
    return C->illegal ? 1 : 0;
}
void m6809_set_irq(int id, int line, int state)
{
    cpu6809 *c = &cpus[id];
    if (line == 0) c->irq = state;
    else if (line == 1) c->firq = state;
    else if (state && !c->nmi_prev) { c->nmi = 1; }
    if (line == 2) c->nmi_prev = state;
}
/* regs: a b dp cc x y u s pc */
int m6809_get_regs(int id, uint32_t *out)
{
    cpu6809 *c = &cpus[id];
    out[0] = c->a; out[1] = c->b; out[2] = c->dp; out[3] = c->cc;
    out[4] = c->x; out[5] = c->y; out[6] = c->u; out[7] = c->s; out[8] = c->pc;
    out[9] = c->illegal_pc;
    return 10;
}
uint64_t m6809_instructions(int id) { return cpus[id].instructions; }
int m6809_history(int id, uint32_t *out, int n)
{
    cpu6809 *c = &cpus[id];
    if (n > 1024) n = 1024;
    uint32_t have = c->ring_pos < 1024 ? c->ring_pos : 1024;
    if ((uint32_t)n > have) n = have;
    for (int i = 0; i < n; i++) out[i] = c->ring[(c->ring_pos - n + i) & 1023];
    return n;
}
