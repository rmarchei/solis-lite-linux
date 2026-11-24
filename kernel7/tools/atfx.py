#!/usr/bin/env python3
"""
Tiny AArch64 helper for the MediaTek ATF BL31 image (tee1 'atf' payload).
The payload has a 0x240-byte "EET KTM " header; code is position independent
(adr/adrp), so we disassemble with VA = file offset - HDR + 0x800 (page phase of the link address).

  atfx.py str <regex>            strings + adr/adrp+add xrefs
  atfx.py dis <va> [len]         annotated disassembly
"""
import re
import struct
import sys
from pathlib import Path

import capstone

HERE = Path(__file__).resolve().parent
D = (HERE / "../phase1/live/tee1_part0_atf.bin").read_bytes()
HDR = struct.unpack_from("<I", D, 8)[0]
# adrp page arithmetic only resolves when VA = payload offset + 0x800 (found by brute force:
# 226 of 767 adrp+add pairs then land exactly on log-string starts)
BIAS = 0x800
C = b"\0" * BIAS + D[HDR:]
md = capstone.Cs(capstone.CS_ARCH_ARM64, capstone.CS_MODE_ARM)
md.detail = True
md.skipdata = True


def cstr(va):
    if not (0 <= va < len(C)):
        return None
    e = C.find(b"\0", va, va + 160)
    if e < 0 or e - va < 3:
        return None
    s = C[va:e]
    if all(32 <= c < 127 or c in (9, 10, 13) for c in s):
        return s.decode().replace("\n", "\\n")
    return None


_X = None


def xrefs():
    """target -> [insn va] for adr, and adrp+add pairs."""
    global _X
    if _X is not None:
        return _X
    _X = {}
    n = len(C) & ~3
    for o in range(0, n, 4):
        w = struct.unpack_from("<I", C, o)[0]
        if (w & 0x9F000000) == 0x10000000:  # adr
            imm = ((w >> 5) & 0x7FFFF) << 2 | ((w >> 29) & 3)
            if imm & (1 << 20):
                imm -= 1 << 21
            _X.setdefault(o + imm, []).append(o)
        elif (w & 0x9F000000) == 0x90000000:  # adrp
            rd = w & 31
            imm = ((w >> 5) & 0x7FFFF) << 2 | ((w >> 29) & 3)
            if imm & (1 << 20):
                imm -= 1 << 21
            page = (o & ~0xFFF) + (imm << 12)
            for q in range(o + 4, min(o + 24, n), 4):
                w2 = struct.unpack_from("<I", C, q)[0]
                if (w2 & 0xFFC00000) == 0x91000000 and ((w2 >> 5) & 31) == rd:  # add xN, xM, #imm12
                    _X.setdefault(page + ((w2 >> 10) & 0xFFF), []).append(q)
                    break
    return _X


def dis(va, ln):
    last_adrp = {}
    for ins in md.disasm(C[va:va + ln], va):
        note = ""
        m = ins.mnemonic
        try:
            ops = ins.operands
        except capstone.CsError:
            ops = []
        if m == "adr" and len(ops) == 2:
            t = ops[1].imm
            s = cstr(t)
            note = f"; {t:#x}" + (f' "{s}"' if s else "")
        elif m == "adrp" and len(ops) == 2:
            last_adrp[ops[0].reg] = ops[1].imm
        elif m == "add" and len(ops) == 3 and ops[2].type == capstone.arm64.ARM64_OP_IMM and ops[1].reg in last_adrp:
            t = last_adrp[ops[1].reg] + ops[2].imm
            s = cstr(t)
            note = f"; => {t:#x}" + (f' "{s}"' if s else "")
        elif m in ("bl", "b") and ops:
            note = f"; -> {ops[0].imm:#x}"
        print(f"  {ins.address:06x}:  {ins.bytes.hex()}  {m:<7} {ins.op_str:<40} {note}")


def main():
    if sys.argv[1] == "str":
        rx = re.compile(sys.argv[2])
        X = xrefs()
        for mt in re.finditer(rb"[\x09\x0a\x0d\x20-\x7e]{4,}\x00", C):
            s = mt.group()[:-1].decode()
            if rx.search(s):
                print(f"{mt.start():#x}  {s[:100]!r}  xrefs: {[hex(x) for x in X.get(mt.start(), [])[:8]]}")
    elif sys.argv[1] == "dis":
        dis(int(sys.argv[2], 0), int(sys.argv[3], 0) if len(sys.argv) > 3 else 0x100)


if __name__ == "__main__":
    main()
