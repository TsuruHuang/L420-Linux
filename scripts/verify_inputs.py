"""Offline verification for the Phase 1 reference cache. No target access."""
from hashlib import sha256
import io
import json
import lzma
from pathlib import Path
import shutil
import struct
import subprocess
import tarfile

REF = Path(__file__).resolve().parents[1] / "references"
CD = "843938DF228D22F7B3742BC0D94AA3F0EFE21092"
ARCHIVE = "F6ECB3762474EDA9D21B7022871920D1991BC93C"
BASE = "ubuntu-base-24.04.5-base-arm64.tar.gz"
REPOS = {
    "kegechen/kirin9006c-deepin25": "13c095ae029579667886589b15b499b1f16a857e",
    "liuwang97/l410-mainline": "6d43b38010363dac457ee4fb7eb5824fd4684a61",
    "liuwang97/linux-l410": "a7b37088ae4c02ccd242f8af986905e48cae6e0a",
}
BLOG = "kylin-9006c-deepin25-arm-pitfalls.html"
BLOG_SHA = "c1ae913490a2bda711e89a3ed5c35cf9214ab34a2d74023d266cfaaee1c9c9d0"
PACKAGES = """systemd libc6 wpasupplicant libssl3t64 network-manager gnome-shell
libmutter-14-0 libwayland-client0 libdrm2 libgbm1 initramfs-tools""".split()


def require(ok, label):
    if not ok:
        raise ValueError(label)


def digest(path):
    return sha256((REF / path).read_bytes()).hexdigest()


def check_signature(signing_key, keyring, *files):
    gpgv = shutil.which("gpgv") or Path(shutil.which("git")).parent.parent / "usr/bin/gpgv.exe"
    output = subprocess.check_output([gpgv, "--homedir", "verifyhome", "--keyring", keyring,
                                      "--status-fd", "1", *files], cwd=REF)
    require(b"[GNUPG:] VALIDSIG " + signing_key.encode() + b" " in output, str(files))


def packages(text):
    for stanza in text.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in stanza.splitlines()
                      if not line.startswith(" ") and ": " in line)
        if "Package" in fields:
            yield fields


def archive_member(archive, suffix):
    item, = [m for m in archive if m.isfile() and ("/" + m.name).endswith(suffix)]
    return archive.extractfile(item).read()


def exports(elf):
    """Read an AArch64 ELF64 dynamic symbol table without loading the library."""
    require(elf[:6] == b"\x7fELF\x02\x01" and elf[18:20] == b"\xb7\x00", "expected little-endian ARM64 ELF")
    offset, = struct.unpack_from("<Q", elf, 40)
    size, count = struct.unpack_from("<HH", elf, 58)
    sections = [struct.unpack_from("<IIQQQQIIQQ", elf, offset + size * i) for i in range(count)]
    symbols, = [s for s in sections if s[1] == 11]  # SHT_DYNSYM
    strings = sections[symbols[6]]
    names = elf[strings[4]:strings[4] + strings[5]]
    exported = set()
    for pos in range(symbols[4], symbols[4] + symbols[5], symbols[9]):
        start, info, other, index = struct.unpack_from("<IBBH", elf, pos)
        if index != 0 and (info >> 4) in (1, 2) and (other & 3) in (0, 3):
            exported.add(names[start:names.index(b"\0", start)].decode("ascii"))
    return exported


def audit():
    for repo, revision in REPOS.items():
        directory = REF / repo.split("/")[1]
        head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=directory).decode().strip()
        require(revision == head, repo)
        require(not subprocess.check_output(["git", "status", "--porcelain"], cwd=directory), repo + " changed")
    require(digest(BLOG) == BLOG_SHA, BLOG)
    out = {"commits": REPOS, "blog_sha256": BLOG_SHA, "image_signer": CD, "archive_signer": ARCHIVE}
    for family in ("ubuntu", "base"):
        name = family + "-SHA256SUMS"
        check_signature(CD, "cdimage.gpg", name + ".gpg", name)
        sums = {p.lstrip("*"): h for h, p in (row.split() for row in (REF / name).read_text().splitlines())}
        if family == "base":
            require(sums[BASE] == digest(BASE), BASE)
            out["verified_file"] = {BASE: sums[BASE]}
        else:
            out["signed_list_only"] = {iso: sums[iso] for iso in
                                       ("ubuntu-24.04.5-desktop-arm64.iso", "ubuntu-24.04.5-live-server-arm64.iso")}
    with tarfile.open(REF / BASE) as tar:
        status = archive_member(tar, "/var/lib/dpkg/status").decode()
        db = {m["Package"]: m["Version"] for m in packages(status)}
        out["base_packages"] = {key: db.get(key) for key in
                                ["apt", "libc6", "libsystemd0", "systemd", "systemd-sysv", "udev", "openssh-server", "libssl3t64"]}
        ring = archive_member(tar, "/ubuntu-archive-keyring.gpg")
        require(ring == (REF / "verifyhome/ubuntu-archive-keyring.gpg").read_bytes(), "archive keyring")
    for suite in ("noble", "noble-updates"):
        check_signature(ARCHIVE, "ubuntu-archive-keyring.gpg", suite + ".release")
        release = (REF / (suite + ".release")).read_text(encoding="utf-8")
        index = (REF / (suite + ".xz")).read_bytes()
        sha = sha256(index).hexdigest()
        require("Suite: " + suite in release.splitlines(), suite)
        require(any(ln.split() == [sha, str(len(index)), "main/binary-arm64/Packages.xz"]
                    for ln in release.splitlines()), suite + " index")
        db = {m["Package"]: m for m in packages(lzma.decompress(index).decode()) if m["Package"] in PACKAGES}
        out[suite] = {"index_sha256": sha, "packages": {k: v["Version"] for k, v in db.items()}}
        if suite == "noble":
            wayland = db["libwayland-client0"]
            require(digest("noble-wayland.deb") == wayland["SHA256"], "wayland")
            out["wayland"] = {k: wayland[k] for k in ("Filename", "SHA256")}
    data = subprocess.check_output(["tar", "-xOf", "noble-wayland.deb", "data.tar.zst"], cwd=REF)
    from scripts.archive_zstd import decompress
    data = decompress(data)
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:*") as tar:
        lib, = [m for m in tar if m.isfile() and "/libwayland-client.so.0." in m.name]
        elf = tar.extractfile(lib).read()
    symbols = exports(elf)
    names = ("wl_proxy_destroy", "wl_proxy_ref", "wl_proxy_unref", "wl_proxy_get_refcount")
    out["wayland"]["exports"] = {n: n in symbols for n in names}
    require("wl_proxy_destroy" in symbols, "control symbol")
    return out


if __name__ == "__main__":
    print(json.dumps(audit(), indent=2))
