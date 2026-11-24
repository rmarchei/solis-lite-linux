#!/usr/bin/env python3
"""
Tiny annotated ARM/Thumb disassembler for raw images (stock kernel Image, lk.bin).

  kdis.py --img phase1/stock_Image --base 0xc0008000 --syms phase1/stock_kallsyms.txt  et6034a_probe
  kdis.py --img phase1/lk.bin --base 0x46000000 --thumb 0x46001234 --len 0x80

Annotations: branch targets -> symbol names, PC-relative literal loads -> value,
and if the value points into the image, the symbol or C string found there.
"""
import argparse
import bisect
import struct

import capstone


def load_syms(path):
    syms = []
    if path:
        for ln in open(path):
            a, t, n = ln.split(None, 2)
            syms.append((int(a, 16), t, n.strip()))
    syms.sort()
    return syms


class Img:
    def __init__(self, path, base, syms):
        self.d = open(path, "rb").read()
        self.base = base
        self.syms = syms
        self.addrs = [s[0] for s in syms]
        self.byname = {}
        for a, t, n in syms:
            self.byname.setdefault(n, a)

    def has(self, va, n=1):
        return self.base <= va and va + n <= self.base + len(self.d)

    def u32(self, va):
        return struct.unpack_from("<I", self.d, va - self.base)[0]

    def cstr(self, va, maxlen=96):
        if not self.has(va):
            return None
        o = va - self.base
        e = self.d.find(b"\0", o, o + maxlen)
        if e < 0 or e - o < 3:
            return None
        s = self.d[o:e]
        if all(32 <= c < 127 or c in (9, 10, 13) for c in s):
            return s.decode()
        return None

    def sym(self, va, exact=False):
        i = bisect.bisect_right(self.addrs, va) - 1
        if i < 0:
            return None
        a, t, n = self.syms[i]
        if a == va:
            return n
        if exact or va - a > 0x4000:
            return None
        return f"{n}+{va - a:#x}"

    def func_range(self, name):
        a = self.byname[name]
        i = bisect.bisect_right(self.addrs, a)
        while i < len(self.addrs) and self.addrs[i] == a:
            i += 1
        e = self.addrs[i] if i < len(self.addrs) else a + 0x400
        return a, e

    def describe(self, v):
        if not self.has(v):
            return f"{v:#x}"
        s = self.sym(v, exact=True)
        c = self.cstr(v)
        if s and c:
            return f"{v:#x} <{s}> \"{c}\""
        if c:
            return f"{v:#x} \"{c}\""
        s = self.sym(v)
        return f"{v:#x} <{s}>" if s else f"{v:#x}"


def disasm(img, start, end, thumb=False, out=print):
    md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB if thumb else capstone.CS_MODE_ARM)
    md.detail = True
    md.skipdata = True
    code = img.d[start - img.base:end - img.base]
    lits = set()
    for ins in md.disasm(code, start):
        if ins.address in lits:
            continue
        note = ""
        try:
            ops = ins.operands
        except capstone.CsError:
            ops = []
        m = ins.mnemonic
        if m.startswith(("bl", "b")) and ops and ops[-1].type == capstone.arm.ARM_OP_IMM and not m.startswith("bic"):
            t = ops[-1].imm & 0xFFFFFFFF
            s = img.sym(t)
            if s:
                note = f"; {s}"
        elif ops:
            for op in ops:
                if op.type == capstone.arm.ARM_OP_MEM and op.mem.base == capstone.arm.ARM_REG_PC and op.mem.index == 0:
                    pc = (ins.address + (4 if thumb else 8))
                    if thumb:
                        pc &= ~3
                    la = pc + op.mem.disp
                    if img.has(la, 4):
                        v = img.u32(la)
                        lits.add(la)
                        note = f"; [{la:#x}] = {img.describe(v)}"
            if not note and m in ("movw", "mov", "movt") and len(ops) == 2 and ops[1].type == capstone.arm.ARM_OP_IMM:
                v = ops[1].imm & 0xFFFFFFFF
                if v > 0xFF:
                    note = f"; {v:#x}"
        s = img.sym(ins.address, exact=True)
        if s:
            out(f"\n<{s}>:")
        out(f"  {ins.address:08x}:  {ins.bytes.hex():<10} {m:<8} {ins.op_str:<38} {note}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--img", required=True)
    ap.add_argument("--base", type=lambda x: int(x, 0), required=True)
    ap.add_argument("--syms")
    ap.add_argument("--thumb", action="store_true")
    ap.add_argument("--len", type=lambda x: int(x, 0))
    ap.add_argument("what", nargs="+", help="symbol names or hex addresses")
    a = ap.parse_args()
    img = Img(a.img, a.base, load_syms(a.syms))
    for w in a.what:
        if w in img.byname:
            s, e = img.func_range(w)
            if a.len:
                e = s + a.len
        else:
            s = int(w, 0)
            e = s + (a.len or 0x100)
        disasm(img, s, e, a.thumb)


if __name__ == "__main__":
    main()
