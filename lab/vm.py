"""Construct a small GPT fixture and run only file-backed, headless ARM64 VMs."""
import hashlib
import re
import shutil
import struct
import subprocess
import uuid
from zlib import crc32

from .build import CACHE, QEMU, KERNELS, check

MIB = 1024**2
SECTOR = 512
SIZE = 408 * MIB
DATA_START = 9 * MIB
SWAP_START = 395 * MIB
UBUNTU_START = 407 * MIB
UBUNTU_SIZE = 288 * MIB
TAG = b'KIRIN-LAB-GPT-01'
PARTS = (("EFI", 1, 2), ("Boot", 3, 2), ("Roota", 5, 2), ("Rootb", 7, 2),
         ("_dde_data", 9, 384), ("Backup", 393, 2), ("SWAP", 395, 12))
TYPES = {"EFI": "C12A7328-F81F-11D2-BA4B-00A0C93EC93B",
         "SWAP": "0657FD6D-A4AB-43C4-84E5-0933C84B4F4F",
         "data": "0FC63DAF-8483-4772-8E79-3D69D8477DE4"}
ACTIONS = {"seed", "observe", "reference", "missing", "corrupt", "unclean", "full",
           "duplicate", "boot", "badflags", "unguarded", "badconfig", "repair", "dedicated"}
MUTATE = {"seed", "corrupt", "full", "unclean", "reference", "dedicated"}


def guid(text):
    return uuid.uuid5(uuid.NAMESPACE_DNS, "kirin-lab.invalid/" + text).bytes_le


def create_disk(path, dedicated=False, *, extra_data_mib=0):
    """Create a brand new simulation file, with synthetic GUIDs. Never opens an existing disk."""
    check(path.suffix == ".raw" and not path.is_symlink(), "invalid fixture")
    entries = bytearray(128 * 128)
    check(extra_data_mib in (0, 1024, 3072, 12288) and not (dedicated and extra_data_mib), "fixture size")
    size = SIZE + (UBUNTU_SIZE if dedicated else extra_data_mib*MIB)
    last = size // SECTOR - 1
    parts = tuple((name, start + (extra_data_mib if start > 9 else 0),
                   length + (extra_data_mib if name == "_dde_data" else 0))
                  for name, start, length in PARTS)
    if dedicated:
        parts += (("Ubuntu", UBUNTU_START // MIB, UBUNTU_SIZE // MIB),)
    for i, (name, start, length) in enumerate(parts):
        kind = uuid.UUID(TYPES.get(name, TYPES["data"])).bytes_le
        struct.pack_into("<16s16sQQQ72s", entries, i*128, kind, guid(name), start*2048,
                         (start + length)*2048-1, 0, name.encode('utf-16-le'))

    def header(here, other, table):
        h = bytearray(struct.pack("<8sIIIIQQQQ16sQIII", b"EFI PART", 65536, 92, 0, 0,
                                  here, other, 34, last-33, guid("disk"), table, 128, 128, crc32(entries)))
        struct.pack_into("<I", h, 16, crc32(h))
        return h

    with path.open("xb") as f:
        f.truncate(size)
        def put(pos, data):
            f.seek(pos)
            f.write(data)
        put(446, struct.pack("<B3sB3sII", 0, b'\0\2\0', 238, b'\xff'*3, 1, last))
        put(510, b'\x55\xaa')
        put(512, header(1, last, 2))
        put(1024, entries)
        put((last-32)*512, entries)
        put(last*512, header(last, 1, last-32))
        put(64*512, TAG)
        for name, start, _ in parts[:len(PARTS)]:
            if name != "_dde_data":
                put(start*MIB, b'SYNTHETIC-' + name.encode())
        # A marker only. There are no restorable memory pages.
        put(SWAP_START + extra_data_mib*MIB + 4096-10, b'S1SUSPEND\0')
    return parts


def fixture(path, folder, *, extra_data_mib=0):
    check(path.parent.resolve() == folder.resolve() and folder.resolve().is_relative_to(CACHE.resolve()),
          "outside lab workspace")
    check(path.is_file() and not path.is_symlink() and path.stat().st_nlink == 1 and
          extra_data_mib in (0, 1024, 3072, 12288) and
          path.stat().st_size in ((SIZE, SIZE + UBUNTU_SIZE) if not extra_data_mib else (SIZE + extra_data_mib*MIB,)) and
          re.fullmatch(r'[a-z0-9-]+\.raw', path.name),
          "invalid raw file")
    with path.open('rb') as f:
        f.seek(64*512)
        check(f.read(len(TAG)) == TAG, "missing lab marker")


def disk_hash(path):
    with path.open('rb') as file:
        return hashlib.file_digest(file, 'sha256').hexdigest()


def vm(folder, disk, action, name, image="", kind="aws", writable=False):
    check(action in ACTIONS and kind in KERNELS and re.fullmatch('[a-z0-9-]+', name), "invalid run")
    check(not image or re.fullmatch('[a-f0-9]{64}', image), 'image hash')
    fixture(disk, folder)
    check((disk.stat().st_size == SIZE) or action in ('seed', 'dedicated'), 'dedicated fixture only')
    opts = ["console=ttyAMA0", "panic=1", "loglevel=4", "kirinlab_simulation", "labcase=" + action,
            "systemd.unit=lab.target", "systemd.gpt_auto=0", "systemd.show_status=no", "fstab=no"]
    if action != 'unguarded':
        opts.append("noresume")
    if action == 'badflags':
        opts.extend(["resume=/dev/vda7", "systemd.force-hibernate=1"])
    if action == 'repair':
        opts.extend(["fsck.mode=force", "fsck.repair=yes"])
    if image:
        opts.append("imagehash=" + image)
    args = [QEMU, "-machine", "virt,gic-version=3", "-accel", "tcg", "-cpu", "max",
            "-smp", "2", "-m", "1024", "-display", "none", "-no-user-config",
            "-nodefaults", "-nic", "none", "-serial", "stdio", "-monitor", "none", "-no-reboot",
            "-trace", f"enable=virtio_blk_handle_*,file={name}.trace",
            "-kernel", CACHE / (kind + ".kernel"), "-initrd",
            CACHE / ("conflict.cpio" if action == "badconfig" else kind + ".cpio"),
            "-append", " ".join(opts)]
    def drive(path, ident, ro):
        args.extend(["-drive", f"file={path},if=none,id={ident},format=raw,readonly={'on' if ro else 'off'}",
                     "-device", "virtio-blk-device,discard=off,write-zeroes=off,drive=" + ident])
    drive(disk.name, "lab", not (writable or action in MUTATE))
    if action == "seed":
        drive("../root.tar", "payload", True)
    if action == "duplicate":
        duplicate = folder / "duplicate.raw"
        check(not duplicate.exists() and not duplicate.is_symlink(), 'existing duplicate')
        shutil.copyfile(disk, duplicate)
        fixture(duplicate, folder)
        drive(duplicate.name, "second", True)
    log = folder / (name + ".log")
    print("Starting", name, kind, flush=True)
    with log.open("wb") as stream:
        r = subprocess.run(args, cwd=folder, stdin=subprocess.DEVNULL, stdout=stream,
                           stderr=subprocess.STDOUT, timeout=140)
    output = log.read_text(encoding='utf-8', errors='replace')
    fields = {}
    for line in output.splitlines():
        if line.startswith('LAB '):
            for k, v in re.findall(r"([a-z0-9_]+)=([a-zA-Z0-9:/_.,-]+)", line[4:]):
                check(k not in fields, f"duplicate {k}")
                fields[k] = v
    print(name, fields, flush=True)
    if r.returncode or fields.get('result') in (None, 'unexpected') or 'Kernel panic' in output or 'error while loading' in output:
        raise RuntimeError(output[-1600:])
    return fields
