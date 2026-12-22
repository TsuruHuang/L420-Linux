"""Read only UOS event classifications and arrow capability bits, never keystrokes."""
import getpass
import json
from pathlib import Path
import re
import shlex
import sys

from scripts.inspect_boot import command_runner

PROBE = """export LC_ALL=C
grep -Eiq '^ID="?uos"?$' /etc/os-release || exit 1
test "$(uname -r)" = 5.4.96-arm64-desktop || exit 1
test "$(findmnt -nro SOURCE /)" = /dev/sdd3 || exit 1
for dev in /sys/class/input/event[0-9]*; do
  [ -e "$dev" ] || continue
  data=$(udevadm info -q property -p "$dev") || exit 1
  if echo "$data" | grep -qx ID_INPUT_KEYBOARD=1; then
    bits=$(cat "$dev/device/capabilities/key") || exit 1
    echo "K $bits"
  fi
  if echo "$data" | grep -qx ID_INPUT_MOUSE=1; then
    echo M
    if echo "$data" | grep -qx ID_BUS=usb; then echo USB; fi
    if echo "$data" | grep -qx ID_INPUT_TOUCHPAD=1; then echo ALSO_PAD; fi
  fi
done
echo END
"""


def main():
    if (not sys.stdin.isatty() or len(sys.argv) < 2 or sys.argv[2:] not in ([], ['--display'])
            or not re.fullmatch(r'[\w][\w.-]*@[a-zA-Z0-9][a-zA-Z0-9.-]*', sys.argv[1])):
        raise SystemExit('terminal and known host required')
    run = command_runner(sys.argv[1], getpass.getpass('UOS password (hidden): '))
    if sys.argv[2:]:
        code = (Path(__file__).resolve().parents[1]/'probes/desktop_compare.py').read_text(encoding='utf8')
        print('RESULT', json.dumps(json.loads(run('/usr/bin/python3 -ISB -c '+shlex.quote(code)))))
        return
    rows = run(PROBE).splitlines()
    if not rows or rows[-1] != b'END':
        raise SystemExit('incomplete')
    for line in rows:
        if re.fullmatch(rb'K [0-9a-f ]+', line):
            bits = int(b''.join(w.zfill(16) for w in line.split()[1:]), 16)
            print('Advertised arrows up/left/right/down', [bool(bits & (1 << k)) for k in (103,105,106,108)])
    print('Mouse, USB mouse, mouse also pad:', *(rows.count(k) for k in (b'M',b'USB',b'ALSO_PAD')))


if __name__ == '__main__':
    main()
