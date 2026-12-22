"""Build the offline QEMU payloads on Windows. No Windows mounts or guest execution."""
import gzip
import io
import json
import lzma
from pathlib import Path
import re
import stat
import subprocess
import tarfile
from hashlib import sha256, sha512

from scripts import verify_inputs as inputs

LAB = Path(__file__).resolve().parent
CACHE = inputs.REF / "p2"
DEBS = CACHE / "debs"
QEMU = CACHE / "qemu/qemu-system-aarch64.exe"
KERNELS = {"generic": "6.8.0-155-generic", "aws": "7.0.0-1021-aws"}
ROOT_PACKAGES = """systemd systemd-sysv libsystemd-shared libsystemd0 libudev1
libapparmor1 libkmod2 libcryptsetup12 libfdisk1 libjson-c5 libargon2-1 libdevmapper1.02.1""".split()
QVER = "20261213"
QHASH = ("ab1bfb3038718415ca20fe1243ed5af6cd5aabd9a20884af003a2398361ce57a"
         "238e05377b80a1b0e077886bb26d8dbd162f40b9bd582b0c3b0f2b8cbca73bee")
ZHASH = "9b697f65ecc2d9b0152f5ee96d72dde522a7827690349d9307935dacf40f42ec"


def check(ok, label):
    if not ok:
        raise ValueError(label)


def download(path, url, expected, digest=sha256):
    if not path.is_file():
        part = path.with_suffix(path.suffix + ".part")
        subprocess.run(["curl.exe", "-fsSL", "--proto", "=https", "--proto-redir", "=https",
                        "--retry", "2", "--max-time", "420", "-o", str(part), url], check=True)
        check(digest(part.read_bytes()).hexdigest() == expected, path.name)
        part.replace(path)
    check(digest(path.read_bytes()).hexdigest() == expected, path.name)


def prepare():
    DEBS.mkdir(exist_ok=True, parents=True)
    download(CACHE / "7zip.exe", "https://github.com/ip7z/7zip/releases/download/26.06/7z2606-x64.exe", ZHASH)
    download(CACHE / "qemu.exe", f"https://qemu.weilnetz.de/w64/qemu-w64-setup-{QVER}.exe", QHASH, sha512)
    version = extract_tools()

    # Match both signed indexes and the Ubuntu Base archive against Phase 1 records.
    verified = inputs.audit()
    records = json.loads((LAB.parent / 'evidence/inputs.json').read_text(encoding='utf8'))
    db = {}
    for suite in ("noble", "noble-updates"):
        check(verified[suite]["index_sha256"] == records[suite]["index_sha256"], suite)
        db.update({m["Package"]: m for m in inputs.packages(
            lzma.decompress((inputs.REF / (suite + ".xz")).read_bytes()).decode())})
    check(verified["verified_file"] == records["verified_file"], "base mismatch")
    summary = {"qemu": version, "qemu_installer_sha512": QHASH, "7zip_sha256": ZHASH,
               "base": verified["verified_file"], "packages": {}}
    names = ROOT_PACKAGES + ["busybox-static"]
    for release in KERNELS.values():
        names.extend(["linux-image-" + release, "linux-modules-" + release])
    for name in names:
        m = db[name]
        download(DEBS / (name + ".deb"), "https://ports.ubuntu.com/ubuntu-ports/" + m["Filename"], m["SHA256"])
        summary["packages"][name] = {k: m[k] for k in ("Version", "SHA256", "Filename")}
    return summary


def extract_tools():
    subprocess.run(["tar", "-xf", "7zip.exe", "7z.exe", "7z.dll"], cwd=CACHE, check=True)
    subprocess.run([CACHE / "7z.exe", "x", "qemu.exe", "-oqemu", "-y", QEMU.name, "*.dll"],
                   cwd=CACHE, check=True, stdout=subprocess.DEVNULL)
    version = subprocess.check_output([QEMU, "--version"]).decode().splitlines()[0]
    return version


def deb(name):
    path = DEBS / (name + ".deb")
    entries = subprocess.check_output(["tar", "-tf", path]).decode().splitlines()
    member, = [e for e in entries if e in ("data.tar", "data.tar.zst", "data.tar.xz")]
    raw = subprocess.check_output(["tar", "-xOf", path, member])
    if member.endswith(".zst"):
        from scripts.archive_zstd import decompress
        raw = decompress(raw)
    return tarfile.open(fileobj=io.BytesIO(raw))


def get(archive, suffix):
    found, = [m for m in archive if m.isfile() and ("/" + m.name).endswith("/" + suffix)]
    return archive.extractfile(found).read()


def root_tar(out):
    # Preserve symlinks, modes and ownership inside the tar, never extract a Linux tree onto NTFS.
    with tarfile.open(out, 'w', format=tarfile.GNU_FORMAT) as dest:
        for package in [None, *ROOT_PACKAGES]:
            with deb(package) if package else tarfile.open(inputs.REF / inputs.BASE) as src:
                for m in src:
                    p = m.name.removeprefix("./")
                    if not p or p in ("etc/machine-id", "etc/fstab") or p.startswith(("usr/share/doc/", "usr/share/man/")):
                        continue
                    check(not p.startswith('/') and '..' not in p.split('/'), "unexpected member")
                    if package and p.split('/')[0] in ("bin", "lib", "sbin"):
                        # Older packages can silently replace Ubuntu Base's /lib symlink.
                        m.name = "usr/" + p
                    if package and m.islnk() and m.linkname.removeprefix('./').split('/')[0] in ("bin", "lib", "sbin"):
                        m.linkname = "usr/" + m.linkname.removeprefix('./')
                    if m.isfile() or m.isdir() or m.issym() or m.islnk():
                        dest.addfile(m, src.extractfile(m) if m.isfile() else None)
        for name, data, perm in [
            ("etc/systemd/system/lab.target", b"[Unit]\nDescription=Kirin lab\nDefaultDependencies=no\nRequires=lab.service\nAfter=lab.service\n", 0o644),
            ("etc/systemd/system/lab.service", b"[Unit]\nDescription=Verify guest\nDefaultDependencies=no\n[Service]\nType=oneshot\nExecStart=/bin/sh /lab-check\nStandardOutput=tty\nStandardError=tty\nTTYPath=/dev/console\n", 0o644),
            ("lab-check", (LAB / "check.sh").read_bytes(), 0o755),
            ("etc/machine-id", b"", 0o444), ("etc/fstab", b"# isolated lab\n", 0o644),
            ("etc/hostname", b"kirin-lab\n", 0o644),
        ]:
            item = tarfile.TarInfo(name)
            item.mode, item.size = perm, len(data)
            dest.addfile(item, io.BytesIO(data))


class Cpio:
    def __init__(self):
        self.raw = bytearray()
        self.names = set()

    def add(self, name, body=b'', mode=stat.S_IFREG | 0o755):
        if name in self.names:
            return
        self.names.add(name)
        encoded = name.encode() + b'\0'
        fields = (len(self.names), mode, 0, 0, 1, 0, len(body), 0, 0, 0, 0, len(encoded), 0)
        self.raw.extend(b'070701' + b''.join(b'%08x' % n for n in fields) + encoded)
        self.raw.extend(bytes(-len(self.raw) % 4))
        self.raw.extend(body)
        self.raw.extend(bytes(-len(self.raw) % 4))

    def link(self, name, target):
        self.add(name, target.encode(), stat.S_IFLNK | 0o777)


def initramfs(overlay, autofs, resume_conf=False):
    c = Cpio()
    for d in ('bin sbin lib lib/aarch64-linux-gnu usr usr/bin usr/sbin usr/lib etc dev proc sys '
              'run tmp host lower newroot stage payload').split():
        c.add(d, mode=stat.S_IFDIR | 0o755)
    c.link("usr/lib/aarch64-linux-gnu", "/lib/aarch64-linux-gnu")
    with deb("busybox-static") as b:
        c.add("bin/busybox", get(b, "bin/busybox"))
    for name in ("sh cat ls mkdir echo sleep readlink awk grep cut head tail wc stat sync dd tr "
                 "touch rm sed chmod insmod poweroff reboot uname dirname basename od cp cmp").split():
        c.link("bin/" + name, "busybox")
    tools = "dash mke2fs e2fsck dumpe2fs debugfs losetup blkid blockdev mount umount switch_root findmnt tar sha256sum fallocate".split()
    with tarfile.open(inputs.REF / inputs.BASE) as base:
        for m in base:
            name = m.name.removeprefix("./")
            if name in ("etc/mke2fs.conf", "etc/mtab"):
                pass
            elif re.fullmatch(r'usr/lib/(?:aarch64-linux-gnu/)?(?:ld-linux-aarch64|lib(?:c|blkid|uuid|com_err|e2p|ext2fs|mount|selinux|pcre2-8|ss|smartcols|tinfo|fdisk|cap-ng|cap|acl|attr|zstd|lzma|z|audit|pam|m|crypt|crypto|udev|readline|gcc_s|bsd|md))\.so[.\d]*', name):
                name = name[4:]
            elif name.split('/')[-1] in tools and name.startswith(("usr/bin/", "usr/sbin/")):
                name = name[4:]
            else:
                continue
            if m.issym():
                c.link(name, m.linkname)
            elif m.isfile():
                c.add(name, base.extractfile(m).read())
    if resume_conf:
        c.add("conf", mode=stat.S_IFDIR | 0o755)
        c.add("conf/conf.d", mode=stat.S_IFDIR | 0o755)
        c.add("conf/conf.d/resume", b"RESUME=/dev/vda7\n", mode=stat.S_IFREG | 0o644)
    c.add("overlay.ko", overlay)
    c.add("autofs4.ko", autofs)
    c.add("init", (LAB / "init.sh").read_bytes())
    c.add("TRAILER!!!", mode=0)
    return c.raw


def prepare_locked():
    # Rebuild from the recorded package selection, without the historical research cache.
    evidence = LAB.parent/'evidence'
    raw = (evidence/'phase2-inputs.json').read_bytes()
    check(sha256(raw).hexdigest() == json.loads((evidence/'phase2.json').read_bytes())['inputs_sha256'],
          'phase2 lock')
    meta = json.loads(raw)
    check(sha512((CACHE/'qemu.exe').read_bytes()).hexdigest() == QHASH, 'QEMU installer')
    check(sha256((CACHE/'7zip.exe').read_bytes()).hexdigest() == ZHASH, '7-Zip installer')
    for name, expected in meta['base'].items():
        check(sha256((inputs.REF/name).read_bytes()).hexdigest() == expected, name)
    for name, item in meta['packages'].items():
        check(sha256((DEBS/(name+'.deb')).read_bytes()).hexdigest() == item['SHA256'], name)
    check(extract_tools() == meta['qemu'], 'QEMU version')
    return meta


def build(prepare_inputs=prepare):
    from scripts import archive_zstd as zstd
    summary = prepare_inputs()
    root_tar(CACHE / "root.tar")
    summary["kernels"] = {}
    for kind, release in KERNELS.items():
        with deb("linux-image-" + release) as k:
            kernel = get(k, "boot/vmlinuz-" + release)
            if kernel.startswith(b'\x1f\x8b'):
                kernel = gzip.decompress(kernel)
            check(kernel[56:60] == b'ARM\x64', "expected ARM64 Image")
            (CACHE / (kind + ".kernel")).write_bytes(kernel)
        with deb("linux-modules-" + release) as a:
            config = get(a, "boot/config-" + release).decode()
            overlay = zstd.decompress(get(a, "overlay.ko.zst"))
            autofs = zstd.decompress(get(a, "autofs4.ko.zst"))
            features = {n: re.search(r"^CONFIG_" + n + r"=(\w+)", config, re.M)
                        for n in "HIBERNATION SWAP BLK_DEV_LOOP EXT4_FS VIRTIO_BLK OVERLAY_FS".split()}
            summary['kernels'][kind] = {n: m[1] if m else "not set" for n, m in features.items()}
        (CACHE / (kind + ".cpio")).write_bytes(initramfs(overlay, autofs))
        if kind == "aws":
            (CACHE / "conflict.cpio").write_bytes(initramfs(overlay, autofs, resume_conf=True))
    (CACHE / "inputs.json").write_text(json.dumps(summary, indent=2) + '\n', encoding='utf8', newline='\n')
    print(summary['qemu'], summary['kernels'])


if __name__ == "__main__":
    build()
