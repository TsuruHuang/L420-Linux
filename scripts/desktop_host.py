"""Add a sixth, independent entry after the confirmed KMS menu."""
import json
from lab import desktop_check
from lab.build import check
from scripts import panel_host
from scripts.collect import digest
from trial import desktop_build as desk


def extend(old):
    tail = old[old.rindex(b'menuentry '):]
    for before, after in [
            (b'Ubuntu 24.04 Panel KMS', b'Ubuntu 24.04 Desktop RAM'),
            (b"'kirin-panel'", b"'kirin-desktop'"),
            (desk.panel_build.FLAGS.encode(), desk.FLAGS.encode()),
            (b'initrd /kirin-ubuntu-ram.gz /kirin-panel.gz /kirin-panel-kms.gz\n',
             b'initrd /kirin-ubuntu-net.gz /kirin-panel.gz /kirin-panel-kms.gz /kirin-desktop.gz\n')]:
        check(tail.count(before) == 1, 'KMS template changed')
        tail = tail.replace(before, after)
    check(len(old+tail) < 12288 and not any(k in tail for k in
          (b'kirin_home', b'kirin_system', b'kirin_remote', b'kirin_ethernet', b'kirin_qemu', b'resume=')),
          'unsafe desktop flags')
    return old+tail


def prepare(folder):
    spec, _, old = panel_host.prepare_kms(folder)
    verified = json.loads((desk.HERE.parent/'evidence/display.json').read_text())['kms_trial']['operations'][-1]
    check(verified['mode'] == 'verify' and verified['stock_verified'] and
          all(spec[k] == verified[k] for k in ('menu', 'image')), 'KMS baseline')
    bases = desk.bases()
    check(list(map(digest, bases)) == [spec[k]['sha256'] for k in ('network_image', 'panel_image', 'image')],
          'desktop dependencies')
    image = desk.addon(desk.stage.stage())
    check(json.loads(desk.PROOF.read_text()) == desktop_check.report(bases, image), 'run lab.desktop_check')
    menu = extend(old)
    spec['kms_menu'], spec['kms_image'] = spec['menu'], spec['image']
    spec['menu'] = dict(size=len(menu), sha256=digest(menu))
    spec['image'] = dict(size=len(image), sha256=digest(image))
    return spec, image, menu
