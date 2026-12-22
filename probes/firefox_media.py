"""Firefox media test. No user profile, no external page, no audible playback."""
import http.server
import os
from pathlib import Path
import re
import secrets
import signal
import subprocess as sp
import tempfile
import time


PAGE = """<!doctype html><meta charset=utf-8><script>
async function video() {
  const v = document.createElement('video');
  v.muted = true;
  v.src = 'data:video/mp4;base64,VIDEO_DATA';
  const ctx = document.createElement('canvas').getContext('2d');
  let red = false, blue = false;
  const ended = new Promise(resolve => v.onended = resolve);
  v.requestVideoFrameCallback(function frame(now, info) {
    ctx.drawImage(v, 0, 0);
    const [r,g,b] = ctx.getImageData(20,20,1,1).data;
    if (info.mediaTime < 0.5 && r > 200 && b < 50) red = true;
    if (red && info.mediaTime >= 0.5 && b > 200 && r < 50) blue = true;
    if (!blue && !v.ended) v.requestVideoFrameCallback(frame);
  });
  await v.play();
  await ended;
  return v.videoWidth === 160 && blue && v.currentTime >= 0.9;
}
async function audio() {
  const ctx = new OfflineAudioContext(1,44100,44100);
  const bytes = Uint8Array.from(atob('AUDIO_DATA'), c => c.charCodeAt(0));
  const data = await ctx.decodeAudioData(bytes.buffer);
  return data.duration > 0.9 && data.getChannelData(0).some(v => Math.abs(v) > 0.05);
}
function test(fn) {
  return Promise.race([fn().then(v => v ? 'pass' : 'bad').catch(e => e.name),
                       new Promise(r => setTimeout(() => r('timeout'), 12000))]);
}
Promise.all([test(video), test(audio)]).then(pair => fetch(location.pathname+pair.join('/')));
</script>"""


def main(samples):
    if (os.getuid() != 1000 or 'kirin_partition' not in Path('/proc/cmdline').read_text().split()
            or Path('/etc/kirin/partition-v1').read_text().strip() != 'jammy-independent-1'
            or sp.check_output(['findmnt', '-nro', 'SOURCE,FSTYPE', '-T', '/']).strip() != b'/dev/sdd8 ext4'):
        raise SystemExit('wrong target')
    token = '/' + secrets.token_hex(16) + '/'
    page = PAGE.replace('VIDEO_DATA', samples['video']).replace('AUDIO_DATA', samples['audio']).encode()
    results = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def setup(self):
            self.request.settimeout(2)
            super().setup()

        def log_message(self, *args):
            pass

        def do_GET(self):
            match = re.fullmatch(token + r'([A-Za-z]{1,40})/([A-Za-z]{1,40})', self.path)
            if match:
                results.append(match.groups())
            data = page if self.path == token else b''
            self.send_response(200 if data else 204)
            self.send_header('Content-Type', 'text/html')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    with tempfile.TemporaryDirectory(prefix='kirin-media-') as tmp, \
            http.server.HTTPServer(('127.0.0.1', 0), Handler) as server:
        server.timeout = 0.5
        url = 'http://127.0.0.1:%d%s' % (server.server_port, token)
        proc = sp.Popen(['/usr/bin/firefox', '--headless', '--no-remote', '--profile', tmp, url],
                        env=dict(PATH='/usr/bin:/bin', HOME=tmp, LANG='C.UTF-8'),
                        stdin=sp.DEVNULL, stdout=sp.DEVNULL, stderr=sp.DEVNULL, start_new_session=True)
        try:
            end = time.monotonic() + 38
            while not results and time.monotonic() < end and proc.poll() is None:
                server.handle_request()
        finally:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGTERM)
                proc.wait(timeout=8)
    if not results:
        raise SystemExit('no browser result')
    print('H264=%s AAC=%s' % results[0])
    if results[0] != ('pass', 'pass'):
        raise SystemExit(1)
