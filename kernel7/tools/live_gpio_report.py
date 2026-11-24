#!/usr/bin/env python3
"""
Decode the stock `mt_gpio` dump saved in phase1/live/gpio_state.txt using the
function names recovered by stock_pinctrl_dump.py, and print one line per pin:

  pin  mode:function  dir  out/in level  pull  ies smt drv

mt_gpio line format (stock mt_gpio_show_pin, "%4d: %x%d%d%d%d%d%d%d%x" [" %d%d"]):
  MODE DIR(1=out) DOUT DIN PULL_EN PULL_SEL(1=up) IES SMT DRIVE(raw) [R1 R0]
The R1/R0 pair is only printed for pins whose pull is of the PUPD/R1/R0 kind;
for those PULL_EN = R1|R0 and PULL_SEL = !PUPD.

Usage: live_gpio_report.py [--all]     (default: hide idle "GPIO input" pins)
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stock_pinctrl_dump as spd  # noqa: E402

STATE = Path(__file__).resolve().parent / "../phase1/live/gpio_state.txt"


def parse_state(path=STATE):
    pins, on = {}, False
    for line in open(path):
        if line.startswith("###"):
            on = line.strip().endswith("/mt_gpio")
            continue
        if not on:
            continue
        m = re.match(r"^\s*(\d+): ([0-9a-f])([01])([01])([01])([01])([01])([01])([01])([0-9a-f]+)(?: ([01])([01]))?\s*$", line)
        if not m:
            continue
        g = m.groups()
        pins[int(g[0])] = dict(mode=int(g[1], 16), dir=int(g[2]), dout=int(g[3]), din=int(g[4]),
                               pullen=int(g[5]), pullsel=int(g[6]), ies=int(g[7]), smt=int(g[8]),
                               drv=int(g[9], 16),
                               r1=None if g[10] is None else int(g[10]),
                               r0=None if g[11] is None else int(g[11]))
    return pins


def pull_str(s):
    if s["r0"] is not None:
        if not s["pullen"]:
            return "none(R1R0=00)"
        return f"{'up' if s['pullsel'] else 'down'}(R1R0={s['r1']}{s['r0']})"
    if not s["pullen"]:
        return "none"
    return "up" if s["pullsel"] else "down"


def main():
    d = spd.load()
    st = parse_state()
    show_all = "--all" in sys.argv
    pupd_pins = {e["pin"] for e in d["tables"]["pupd"]}
    print(f"{'pin':>3}  {'mode:function':30s} {'dir':3s} {'lvl':3s} {'pull':15s} ies smt drv")
    for p in d["pins"]:
        n = p["number"]
        s = st.get(n)
        if s is None:
            continue
        # consistency of the capture with the recovered tables
        assert (s["r0"] is not None) == (n in pupd_pins), n
        fn = dict(p["funcs"]).get(s["mode"], "?? (mode not in function table)")
        idle = s["mode"] == 0 and s["dir"] == 0
        if idle and not show_all:
            continue
        lvl = s["dout"] if s["dir"] else s["din"]
        print(f"{n:3d}  {str(s['mode']) + ':' + fn:30s} {'out' if s['dir'] else 'in':3s} {lvl:3d} "
              f"{pull_str(s):15s} {s['ies']:3d} {s['smt']:3d} {s['drv']:3x}")


if __name__ == "__main__":
    main()
