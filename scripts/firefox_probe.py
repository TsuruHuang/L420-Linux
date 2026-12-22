"""Make two synthetic samples on Windows, stream to a disposable Ubuntu profile."""
import base64
import json
from pathlib import Path
import subprocess as sp
import tempfile


def samples():
    result = {}
    with tempfile.TemporaryDirectory() as work:
        sound = ['-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=44100:duration=1', '-c:a', 'aac']
        video = ['-f', 'lavfi', '-i', 'color=c=red:s=160x90:r=10:d=1', *sound,
                 '-vf', "drawbox=color=blue:t=fill:enable='gte(t,0.5)'", '-c:v', 'libx264']
        for name, arguments in (('video', video), ('audio', sound)):
            dest = Path(work) / (name + '.mp4')
            sp.run(['ffmpeg', '-nostdin', '-v', 'error', *arguments,
                    '-movflags', '+faststart', str(dest)], check=True, timeout=20)
            if not 0 < dest.stat().st_size < 65536:
                raise ValueError('unexpected test file size')
            result[name] = base64.b64encode(dest.read_bytes()).decode('ascii')
    return result


def run(ssh, cwd):
    probe = Path(__file__).resolve().parents[1] / 'probes' / 'firefox_media.py'
    code = probe.read_text('utf8') + '\nmain(' + json.dumps(samples()) + ')\n'
    compile(code, 'firefox_media', 'exec')
    result = sp.run([*ssh, '/usr/bin/python3 -ISBu -'], input=code.encode(), cwd=cwd, timeout=60)
    if result.returncode:
        raise SystemExit('Media check failed, see probe output')
