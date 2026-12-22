#!/usr/bin/python3 -ISB
"""Bounded offline smoke test. Only report a version, a result or a wait category."""
import os
from pathlib import Path
import signal
import subprocess
import sys
import time


def probe(label, args, expected):
    # Start via a shell so a blocked exec of the large executable cannot
    # stall the monitor's own Popen call. Never run this test as root.
    cmd = ['/bin/sh','-c','exec "$@"','probe','/home/ubuntu/bin/codex',*args]
    with open(os.devnull,'rb') as empty:
        proc = subprocess.Popen(cmd, stdin=empty, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                start_new_session=True)
    try:
        out, _ = proc.communicate(timeout=25)
    except subprocess.TimeoutExpired:
        task = Path('/proc')/str(proc.pid)
        try:
            kind = (task/'stat').read_text().rsplit(')',1)[1].split()[0]
            wait = (task/'wchan').read_text().strip()
            if wait not in ('access_verify','do_wait','futex_wait_queue_me','wait_for_completion','0'):
                wait = 'other'
        except (OSError,IndexError):
            kind,wait = '?','unknown'
        print(label,'TIMEOUT',kind,wait,flush=True)
        for sig in (signal.SIGINT,signal.SIGKILL):
            try:
                os.killpg(proc.pid,sig)
            except ProcessLookupError:
                break
            time.sleep(1)
        if proc.poll() is None:
            print('Still waiting. Do not retry.',flush=True)
        return False
    if proc.returncode or expected not in out:
        print(label,'FAIL',proc.returncode)
        return False
    print(label,'PASS',expected.decode(),flush=True)
    return True


if __name__=='__main__':
    if (os.getuid()!=1000 or os.geteuid()!=1000 or Path.home()!=Path('/home/ubuntu') or
            'kirin_daily' not in Path('/proc/cmdline').read_text().split()):
        sys.exit(1)
    os.chdir(Path.home())
    if not probe('CLI',['--version'],b'0.178.0'):
        sys.exit(1)
    if not probe('Sandbox',['sandbox','--','python3','-c','print(6*7)'],b'42'):
        sys.exit(1)
