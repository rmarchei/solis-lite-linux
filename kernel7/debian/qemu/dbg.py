#!/usr/bin/env python3
"""dbg.py <variant> <command>...: boot Debian in the emulator, run the given
shell commands in the console root shell one after the other, print their
output, then pull the plug.  A debugging aid for test.py.  A command that
starts with "@" names a local file to run as a bash script in the guest."""
import sys
sys.path.insert(0, __file__.rsplit("/", 1)[0])
import test as T

img = T.work_copy(sys.argv[1], "dbg")
m, ok = T.boot_debian(img, "dbg")
try:
    if ok:
        for cmd in sys.argv[2:]:
            if cmd.startswith("@"):
                rc, o = m.script(open(cmd[1:]).read(), 240)
            else:
                rc, o = m.sh(cmd, 180)
            print(f"### {cmd}\n{o}\n### exit {rc}", flush=True)
finally:
    m.kill()
