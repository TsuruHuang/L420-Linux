"""Fixed operations sent over SSH. Only add new files, never rewrite existing stock files."""
import hashlib
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

IMAGE = Path("/boot/kirin-ubuntu-ram.gz")
NETWORK = Path("/boot/kirin-ubuntu-net.gz")
LAN = Path("/boot/kirin-ubuntu-lan.gz")
MENU = Path("/boot/grub/custom.cfg")


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(path):
    attrs = path.lstat()
    require(stat.S_ISREG(attrs.st_mode) and attrs.st_size < 250000000, "type")
    h = hashlib.sha256()
    with path.open("rb") as f:
        for b in iter(lambda: f.read(1024 * 1024), b""):
            h.update(b)
    return h.hexdigest()


def sync_directory(path):
    fd = os.open(str(path), os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def check_menu(path):
    p = subprocess.run(["/usr/bin/grub-script-check", str(path)], stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, timeout=10)
    require(p.returncode == 0, "syntax")


def checked_stock(spec):
    require(os.getuid() == 0 and os.uname().release == "5.4.96-arm64-desktop", "release")
    require(os.path.ismount("/boot") and os.path.ismount("/boot/efi"), "mount")
    require(Path("/boot/grub").resolve() == Path("/boot/grub"), "grub directory")
    require(os.stat("/boot").st_dev == os.stat("/boot/grub").st_dev, "unexpected boot volume")
    for path in [Path("/boot"), Path("/boot/grub")]:
        attr = path.stat()
        require(attr.st_uid == 0 and not attr.st_mode & 0o022, "directory permissions")
    for path, record in spec["stock"].items():
        require(path.startswith("/boot/") and ".." not in path and digest(Path(path)) == record["sha256"],
                "stock changed")


def add_file(path, size, expected, stream):
    """Create anonymously named temporary data, fsync, then hard link with no replacement."""
    import tempfile
    fd, tmp = tempfile.mkstemp(prefix=".kirin-stage-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as dest:
            while size:
                b = stream.read(min(1024*1024, size))
                require(b, "short input")
                dest.write(b)
                size -= len(b)
            dest.flush()
            os.fsync(dest.fileno())
        require(digest(Path(tmp)) == expected, "bad staged bytes")
        if path == MENU:
            check_menu(tmp)
        os.link(tmp, str(path))
    finally:
        os.unlink(tmp)
        sync_directory(path.parent)


def remove_exact(path, expected):
    require(digest(path) == expected, "refuse to remove changed file")
    path.unlink()
    sync_directory(path.parent)


def swap_menu(old, new):
    import tempfile
    require(100 < len(new) < 8192, "menu size")
    fd, tmp = tempfile.mkstemp(prefix=".kirin-menu-", dir=str(MENU.parent))
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(new)
            out.flush()
            os.fsync(out.fileno())
        require(digest(Path(tmp)) == hashlib.sha256(new).hexdigest(), "menu staging")
        check_menu(tmp)
        require(digest(MENU) == old, "existing menu changed")
        os.replace(tmp, str(MENU))
        sync_directory(MENU.parent)
    finally:
        if os.path.lexists(tmp):
            os.unlink(tmp)


def wired(mode, spec, stream):
    upgrade="previous_lan" in spec
    image_path=NETWORK if upgrade else LAN
    if upgrade:
        require(digest(LAN)==spec["previous_lan"],"old LAN changed")
    original = spec["offline"]
    image, menu = spec["image"], spec["menu"]
    require(digest(IMAGE) == original["image"]["sha256"], "original trial changed")
    old = original["menu"]["sha256"]
    def old_menu(data):
        if not upgrade:
            return data[:original["menu"]["size"]]
        return data.replace(b"Ubuntu 24.04 Network", b"Ubuntu 24.04 Ethernet").replace(
            b" kirin_remote rdinit=/network-init", b"").replace(b"/kirin-ubuntu-net.gz",b"/kirin-ubuntu-lan.gz")
    if mode == "install":
        require(digest(MENU) == old and not os.path.lexists(str(image_path)), "unexpected trial version")
        fs = os.statvfs("/boot")
        require(10000000 < image["size"] < 220000000 and 100 < menu["size"] < 8192 and
                fs.f_bavail*fs.f_frsize > image["size"] + 512*1024*1024, "size or free space")
        add_file(image_path, image["size"], image["sha256"], stream)
        try:
            extra = stream.read(menu["size"])
            require(old_menu(extra) == MENU.read_bytes() and not stream.read(1) and
                    hashlib.sha256(extra).hexdigest() == menu["sha256"], "invalid extension")
            checked_stock(spec)
            swap_menu(old, extra)
        except Exception:
            if digest(MENU) == old:
                remove_exact(image_path, image["sha256"])
            raise
    require(digest(MENU) == menu["sha256"] and digest(image_path) == image["sha256"], "LAN changed")
    check_menu(MENU)
    if mode == "remove":
        prior = old_menu(MENU.read_bytes())
        require(hashlib.sha256(prior).hexdigest() == old, "prior menu changed")
        swap_menu(menu["sha256"], prior)
        remove_exact(image_path, image["sha256"])
    checked_stock(spec)


def refresh(mode, spec, stream):
    """Only exchange the previously verified Network archive. No menu change."""
    require(mode in ("install", "verify", "remove"), "mode")
    before, after = spec["previous_net"], spec["image"]
    if mode == "remove":
        before, after = after, before

    def check(expected):
        checked_stock(spec)
        require(digest(LAN) == spec["previous_lan"] and
                digest(IMAGE) == spec["offline"]["image"]["sha256"] and
                digest(MENU) == spec["menu"]["sha256"] and digest(NETWORK) == expected["sha256"],
                "trial changed")
        check_menu(MENU)

    if mode != "verify":
        check(before)
        fs = os.statvfs("/boot")
        size = after["size"]
        require(10000000 < size < 220000000 and
                fs.f_bavail * fs.f_frsize > size + 512*1024*1024, "space")
        stage = NETWORK.with_name(".kirin-renew.tmp")
        add_file(stage, size, after["sha256"], stream)
        try:
            require(not stream.read(1), "trailing bytes")
            check(before)
            os.replace(str(stage), str(NETWORK))
            sync_directory(NETWORK.parent)
        finally:
            if os.path.lexists(str(stage)):
                remove_exact(stage, after["sha256"])
    check(after)
    print("KIRIN-TRIAL-OK " + mode, flush=True)


def apply(mode, spec, stream):
    if "previous_net" in spec:
        return refresh(mode, spec, stream)
    checked_stock(spec)
    if "offline" in spec:
        require(mode in ("install","verify","remove"), "operation")
        wired(mode, spec, stream)
        print("KIRIN-TRIAL-OK " + mode, flush=True)
        return
    desired = [(IMAGE, spec["image"]), (MENU, spec["menu"])]
    if mode == "install":
        require(not any(os.path.lexists(str(p)) for p, _ in desired), "existing trial file")
        require(10000000 < spec["image"]["size"] < 220000000 and 100 < spec["menu"]["size"] < 8192, "sizes")
        fs = os.statvfs("/boot")
        require(fs.f_bavail*fs.f_frsize > spec["image"]["size"] + 512*1024*1024, "boot space")
        created = []
        try:
            for p, r in desired:
                add_file(p, r["size"], r["sha256"], stream)
                created.append((p, r))
            require(not stream.read(1), "trailing bytes")
            checked_stock(spec)
            for p, r in desired:
                require(digest(p) == r["sha256"], "post-check")
            check_menu(MENU)
        except Exception:
            for p, r in reversed(created):
                remove_exact(p, r["sha256"])
            raise
    elif mode in ("verify", "remove"):
        for p, r in desired:
            require(digest(p) == r["sha256"], "trial changed")
        check_menu(MENU)
        if mode == "remove":
            for p, r in reversed(desired):
                remove_exact(p, r["sha256"])
    else:
        raise ValueError("mode")
    checked_stock(spec)
    print("KIRIN-TRIAL-OK " + mode, flush=True)


if __name__ == "__main__":
    try:
        data = sys.stdin.buffer
        require(data.readline(64) == b"KIRIN-TRIAL-FRAME\n", "framing")
        spec = json.loads(data.readline(8192))
        apply(sys.argv[1], spec, data)
    except Exception as error:
        reason = str(error) if isinstance(error, ValueError) else type(error).__name__
        print("KIRIN-TRIAL-FAIL " + reason[:50], flush=True)
        sys.exit(1)
