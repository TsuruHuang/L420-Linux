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
