"""Additional RAM-only KMS configuration. Keep the original Panel archive byte-for-byte."""
import gzip
import stat

from lab.build import Cpio, check
from trial import panel_build as panel

PROOF = panel.stage.CACHE / 'kms-tested.json'


def addon():
    c = Cpio()
    c.add('panel.conf', (panel.HERE/'panel_kms.conf').read_bytes(), stat.S_IFREG | 0o644)
    source = (panel.HERE/'panel.py').read_bytes()
    anchor = b"if '(EE)' in s and 'error,' not in s][:4]"
    check(source.count(anchor) == 1, 'KMS diagnostic hook')
    source = source.replace(anchor, b"if ('(EE)' in s or 'modeset(0)' in s) and 'error,' not in s][-10:]")
    source = source.replace(b'KIRIN PANEL - RAM only.', b'KIRIN PANEL KMS - RAM only.')
    c.add('panel.py', source, stat.S_IFREG | 0o644)
    c.add('TRAILER!!!', mode=0)
    return gzip.compress(c.raw, mtime=0)
