"""Disposable keyring check. Only the guest's fake socket can receive this record."""
import os
from pathlib import Path
import runpy
import time

args=Path('/proc/cmdline').read_text().split()
if ('kirin_noble' not in args or os.getuid()!=1000 or
        b'linux,dummy-virt' not in Path('/proc/device-tree/compatible').read_bytes() or
        sorted(os.listdir('/sys/class/net'))!=['lo']):
    raise SystemExit('lab isolation')
wifi=runpy.run_path('/usr/local/bin/wifi')
Secret=wifi['Secret']
record='6c6162 '+'a'*64
schema=wifi['schema']
attrs=wifi['attrs']
if 'first_boot' in args:
    if not Secret.password_store_sync(schema,attrs,Secret.COLLECTION_DEFAULT,'QEMU',record,None):
        raise SystemExit('cannot store')
if record!=Secret.password_lookup_sync(schema,attrs,None):
    raise SystemExit('keyring mismatch')
print('L420-KEYRING',flush=True)
if 'readback' in args:
    for _ in range(60):
        if Path('/run/initramfs').stat().st_uid!=0:
            raise SystemExit('ram owner')
        # The fake radio exposes a marker through the shared /dev tmpfs.
        if Path('/dev/mock-reconnected').exists():
            print('L420-AUTOCONNECT',flush=True)
            break
        time.sleep(2)
    else:
        raise SystemExit('autoconnect failed')
