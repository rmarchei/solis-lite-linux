#!/usr/bin/env python3
"""
LK reverse-engineering helper (lk.bin payload, linked at 0x46000000).

  lkx.py str  <regex>            list matching strings with address + literal-pool xrefs
  lkx.py dis  <addr> [len] [arm|thumb]   annotated disassembly
  lkx.py xref <addr>             find literal-pool words equal to addr, and BL/B callers (thumb+arm)
  lkx.py func <addr>             guess function start (scan back for push {..., lr}) and disassemble
"""
import re
import struct
import sys
from pathlib import Path

import capstone

HERE = Path(__file__).resolve().parent
BASE = 0x46000000
D = (HERE / "../phase1/lk.bin").read_bytes()


def strings():
    for m in re.finditer(rb"[\x09\x0a\x0d\x20-\x7e]{4,}\x00", D):
        yield BASE + m.start(), m.group()[:-1].decode()


_MOVX = None


def movw_movt_map():
    """Map value -> [code addr] for Thumb-2 MOVW/MOVT pairs (how this LK references strings/globals)."""
    global _MOVX
    if _MOVX is not None:
        return _MOVX
    _MOVX = {}
    n = len(D)
    for o in range(0, n - 4, 2):
        h1, h2 = struct.unpack_from("<HH", D, o)
        if (h1 & 0xFBF0) != 0xF240 or (h2 & 0x8000):
            continue
        rd = (h2 >> 8) & 0xF
        lo = ((h1 & 0xF) << 12) | (((h1 >> 10) & 1) << 11) | (((h2 >> 12) & 7) << 8) | (h2 & 0xFF)
        # look ahead up to 24 bytes for the matching MOVT
        for q in range(o + 4, min(o + 28, n - 4), 2):
            g1, g2 = struct.unpack_from("<HH", D, q)
            if (g1 & 0xFBF0) == 0xF2C0 and not (g2 & 0x8000) and ((g2 >> 8) & 0xF) == rd:
                hi = ((g1 & 0xF) << 12) | (((g1 >> 10) & 1) << 11) | (((g2 >> 12) & 7) << 8) | (g2 & 0xFF)
                _MOVX.setdefault((hi << 16) | lo, []).append(BASE + o)
                break
    return _MOVX


_PIC = None


def pic_map():
    """This LK is position independent: `ldr rX, [pc, #lit]` loads an offset and a
    following `add rX, pc` forms the address.  Map target -> [addr of the add]."""
    global _PIC
    if _PIC is not None:
        return _PIC
    _PIC = {}
    n = len(D)
    for o in range(0, n - 2, 2):
        h = struct.unpack_from("<H", D, o)[0]
        if (h & 0xFF78) != 0x4478:
            continue
        rd = (h & 7) | ((h >> 4) & 8)
        for back in range(2, 64, 2):
            q = o - back
            if q < 0:
                break
            g = struct.unpack_from("<H", D, q)[0]
            lit = None
            if rd < 8 and (g & 0xF800) == 0x4800 and ((g >> 8) & 7) == rd:
                lit = ((q + 4) & ~3) + (g & 0xFF) * 4
            elif g == 0xF8DF and q + 2 < n:
                g2 = struct.unpack_from("<H", D, q + 2)[0]
                if (g2 >> 12) == rd:
                    lit = ((q + 4) & ~3) + (g2 & 0xFFF)
            if lit is not None and lit + 4 <= n:
                v = struct.unpack_from("<I", D, lit)[0]
                t = (v + BASE + o + 4) & 0xFFFFFFFF
                _PIC.setdefault(t, []).append(BASE + o)
                break
    return _PIC


def lit_xrefs(addr):
    w = struct.pack("<I", addr)
    out = []
    i = D.find(w)
    while i >= 0:
        if i % 2 == 0:
            out.append(BASE + i)
        i = D.find(w, i + 1)
    return out + movw_movt_map().get(addr, []) + pic_map().get(addr, [])


def cstr(va):
    if not (BASE <= va < BASE + len(D)):
        return None
    o = va - BASE
    e = D.find(b"\0", o, o + 120)
    if e < 0 or e - o < 3:
        return None
    s = D[o:e]
    if all(32 <= c < 127 or c in (9, 10, 13) for c in s):
        return s.decode().replace("\n", "\\n")
    return None


def dis(start, length, thumb=True):
    md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB if thumb else capstone.CS_MODE_ARM)
    md.detail = True
    md.skipdata = True
    code = D[start - BASE:start - BASE + length]
    lits = set()
    lastw = {}
    lastlit = {}
    for ins in md.disasm(code, start):
        if ins.address in lits or (ins.address & ~3) in lits and ins.address + 2 - (ins.address & ~3) <= 4 and False:
            continue
        note = ""
        try:
            ops = ins.operands
        except capstone.CsError:
            ops = []
        m = ins.mnemonic
        if m == "add" and len(ops) == 2 and ops[1].type == capstone.arm.ARM_OP_REG and ops[1].reg == capstone.arm.ARM_REG_PC and ops[0].reg in lastlit:
            v = (lastlit[ops[0].reg] + ins.address + 4) & 0xFFFFFFFF
            sx = cstr(v)
            note = f"; => {v:#x}" + (f' "{sx}"' if sx else "")
        elif (m.startswith("b") and not m.startswith("bic")) or m.startswith("cb"):
            if ops and ops[-1].type == capstone.arm.ARM_OP_IMM:
                note = f"; -> {ops[-1].imm & 0xFFFFFFFF:#x}"
        else:
            for op in ops:
                if op.type == capstone.arm.ARM_OP_MEM and op.mem.base == capstone.arm.ARM_REG_PC and op.mem.index == 0:
                    pc = ins.address + (4 if thumb else 8)
                    if thumb:
                        pc &= ~3
                    la = pc + op.mem.disp
                    if BASE <= la < BASE + len(D) - 4:
                        v = struct.unpack_from("<I", D, la - BASE)[0]
                        lits.add(la)
                        if ops and ops[0].type == capstone.arm.ARM_OP_REG:
                            lastlit[ops[0].reg] = v
                        s = cstr(v)
                        note = f"; [{la:#x}] = {v:#x}" + (f' "{s}"' if s else "")
            if not note and m in ("movw", "movt", "mov", "movs") and len(ops) == 2 and ops[1].type == capstone.arm.ARM_OP_IMM:
                v = ops[1].imm & 0xFFFFFFFF
                if m == "movw":
                    lastw[ops[0].reg] = v
                if m == "movt" and ops[0].reg in lastw:
                    v = (v << 16) | lastw.pop(ops[0].reg)
                    sx = cstr(v)
                    note = f"; = {v:#x}" + (f' "{sx}"' if sx else "")
                elif v > 0xFF:
                    note = f"; {v:#x}"
        print(f"  {ins.address:08x}:  {ins.bytes.hex():<9} {m:<8} {ins.op_str:<36} {note}")


def callers(addr):
    """Find Thumb BL/BLX and ARM BL instructions that target addr."""
    out = []
    tgt = addr & ~1
    # Thumb-2 BL: 2 halfwords
    for o in range(0, len(D) - 4, 2):
        h1, h2 = struct.unpack_from("<HH", D, o)
        if (h1 & 0xF800) == 0xF000 and (h2 & 0xC000) == 0xC000:
            s = (h1 >> 10) & 1
            j1 = (h2 >> 13) & 1
            j2 = (h2 >> 11) & 1
            i1 = 1 - (j1 ^ s)
            i2 = 1 - (j2 ^ s)
            imm = (s << 24) | (i1 << 23) | (i2 << 22) | ((h1 & 0x3FF) << 12) | ((h2 & 0x7FF) << 1)
            if s:
                imm -= 1 << 25
            pc = BASE + o + 4
            t = pc + imm
            if not (h2 & 0x1000):  # BLX -> ARM, align
                t = (pc & ~3) + imm
            if (t & ~1) == tgt:
                out.append((BASE + o, "T"))
    for o in range(0, len(D) - 4, 4):
        w = struct.unpack_from("<I", D, o)[0]
        if (w & 0x0F000000) == 0x0B000000 or (w & 0xFE000000) == 0xFA000000:
            imm = w & 0xFFFFFF
            if imm & 0x800000:
                imm -= 1 << 24
            t = BASE + o + 8 + (imm << 2)
            if (w & 0xFE000000) == 0xFA000000:
                t += ((w >> 24) & 1) << 1
            if (t & ~1) == tgt:
                out.append((BASE + o, "A"))
    return out


def func_start(addr, thumb=True):
    o = (addr - BASE) & ~1
    for back in range(0, 0x1800, 2):
        p = o - back
        if p < 0:
            break
        if thumb:
            h = struct.unpack_from("<H", D, p)[0]
            if (h & 0xFF00) == 0xB500:  # push {..., lr}
                return BASE + p
            if h == 0xE92D and (struct.unpack_from("<H", D, p + 2)[0] & 0x4000):  # push.w {..., lr}
                return BASE + p
        else:
            if p % 4 == 0:
                w = struct.unpack_from("<I", D, p)[0]
                if (w & 0xFFFF4000) == 0xE92D4000:
                    return BASE + p
    return addr


def main():
    cmd = sys.argv[1]
    if cmd == "str":
        rx = re.compile(sys.argv[2])
        for a, s in strings():
            if rx.search(s):
                xr = lit_xrefs(a)
                print(f"{a:#x}  {s[:110]!r}  xrefs: {[hex(x) for x in xr[:8]]}")
    elif cmd == "dis":
        a = int(sys.argv[2], 0)
        ln = int(sys.argv[3], 0) if len(sys.argv) > 3 else 0x80
        thumb = not (len(sys.argv) > 4 and sys.argv[4] == "arm")
        dis(a, ln, thumb)
    elif cmd == "xref":
        a = int(sys.argv[2], 0)
        print("literals:", [hex(x) for x in lit_xrefs(a)], [hex(x) for x in lit_xrefs(a | 1)])
        print("callers :", [(hex(x), m) for x, m in callers(a)])
    elif cmd == "func":
        a = int(sys.argv[2], 0)
        thumb = not (len(sys.argv) > 4 and sys.argv[4] == "arm")
        s = func_start(a, thumb)
        ln = int(sys.argv[3], 0) if len(sys.argv) > 3 else (a - s + 0x100)
        print(f"function start guess: {s:#x}")
        dis(s, ln, thumb)


if __name__ == "__main__":
    main()
