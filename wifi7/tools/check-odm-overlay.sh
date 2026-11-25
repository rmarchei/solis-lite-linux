#!/bin/sh
# check-odm-overlay.sh - apply the stock ODM overlay the way LK does (offline,
# with libfdt's fdtoverlay) and check that it leaves the Wi-Fi port's nodes
# alone.
#
# usage: check-odm-overlay.sh DTB DTBO KERNEL_BUILD_DIR [EXTRA_NODE_PATH ...]
#
#   DTB               device tree blob to check (e.g. mt6739-skyroam-solis-lite-wifi.dtb)
#   DTBO              stock ODM overlay (stock_odmdtbo_0.dtbo)
#   KERNEL_BUILD_DIR  kernel O= directory; scripts/dtc/{dtc,fdtoverlay} are used from it
#   EXTRA_NODE_PATH   further node paths to watch, in addition to the built-in list
#
# Exit status: 0 = overlay applies and changes nothing (no property, no child
# node, at any depth) under the watched paths; 1 = the overlay does not apply
# or changes something there; 2 = usage or tool error.
# The merged tree size is reported (LK silently drops the overlay above
# 512 KiB) and is a failure too, since then LK would boot a different tree.
#
# Watched paths: /reserved-memory, the SPM power controller, consys (with its
# conn-power child), wifi, btif, the MT6357 regulators node and the watchdog.
# A watched path missing from both trees is fine (e.g. no regulators node in
# the stage-1/2 trees); one present in only one of them is a change.
set -eu

[ $# -ge 3 ] || { sed -n '2,24p' "$0" >&2; exit 2; }
dtb=$1 dtbo=$2 kout=$3
shift 3
fdtoverlay=$kout/scripts/dtc/fdtoverlay
dtc=$kout/scripts/dtc/dtc
for f in "$dtb" "$dtbo"; do [ -r "$f" ] || { echo "cannot read $f" >&2; exit 2; }; done
for f in "$fdtoverlay" "$dtc"; do [ -x "$f" ] || { echo "missing $f (build the kernel first)" >&2; exit 2; }; done

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT INT TERM

echo "check-odm-overlay: $(basename "$dtb") + $(basename "$dtbo")"
if ! "$fdtoverlay" -i "$dtb" -o "$tmp/merged.dtb" "$dtbo" 2>"$tmp/err"; then
	echo "  FAIL overlay does not apply: $(cat "$tmp/err")"
	exit 1
fi
"$dtc" -I dtb -O dts -q -o /dev/null "$tmp/merged.dtb" || { echo "  FAIL merged tree does not decompile"; exit 1; }

python3 -I - "$dtb" "$tmp/merged.dtb" "$@" <<'EOF'
import struct, sys

WATCH = ["/reserved-memory",
         "/soc/syscon@10006000",
         "/soc/consys@18070000",
         "/soc/wifi@180f0000",
         "/soc/btif@1100c000",
         "/soc/pwrap@1000d000/pmic/regulators",
         "/soc/watchdog@10007000"] + sys.argv[3:]
LK_MAX = 0x80000

def parse(path):
    b = open(path, "rb").read()
    magic, tot, off_struct, off_strings = struct.unpack_from(">IIII", b, 0)
    if magic != 0xD00DFEED:
        sys.exit("  FAIL %s is not a DTB" % path)
    nodes, stack, p = {}, [], off_struct
    while True:
        tok = struct.unpack_from(">I", b, p)[0]; p += 4
        if tok == 1:                                  # FDT_BEGIN_NODE
            e = b.index(b"\0", p); stack.append(b[p:e].decode()); p = (e + 4) & ~3
            nodes["/" + "/".join(stack[1:])] = {}
        elif tok == 2:                                # FDT_END_NODE
            stack.pop()
        elif tok == 3:                                # FDT_PROP
            ln, no = struct.unpack_from(">II", b, p); p += 8
            e = b.index(b"\0", off_strings + no)
            nodes["/" + "/".join(stack[1:])][b[off_strings + no:e].decode()] = b[p:p + ln]
            p = (p + ln + 3) & ~3
        elif tok == 4:                                # FDT_NOP
            continue
        elif tok == 9:                                # FDT_END
            return nodes, len(b)

base, _ = parse(sys.argv[1])
merged, size = parse(sys.argv[2])
bad = 0
for w in WATCH:
    sub = lambda t: {k: v for k, v in t.items() if k == w or k.startswith(w + "/")}
    a, m = sub(base), sub(merged)
    if not a and not m:
        print("  ok   %-40s absent in both" % w)
        continue
    diffs = []
    for path in sorted(set(a) | set(m)):
        if path not in m:
            diffs.append("node removed: " + path)
        elif path not in a:
            diffs.append("node added: " + path)
        else:
            for pn in sorted(set(a[path]) | set(m[path])):
                if a[path].get(pn) != m[path].get(pn):
                    diffs.append("property %s %s: %s:%s" % (
                        "added" if pn not in a[path] else
                        "removed" if pn not in m[path] else "changed", "", path, pn))
    if diffs:
        bad += 1
        print("  FAIL %-40s changed by the overlay:" % w)
        for d in diffs:
            print("         " + d)
    else:
        print("  ok   %-40s unchanged (%d node(s))" % (w, len(a)))
if size > LK_MAX:
    bad += 1
    print("  FAIL merged tree %d bytes > LK limit %d (LK would boot without the overlay)" % (size, LK_MAX))
else:
    print("  ok   merged tree %d bytes <= %d" % (size, LK_MAX))
print("RESULT: %s" % ("FAIL" if bad else "PASS"))
sys.exit(1 if bad else 0)
EOF
