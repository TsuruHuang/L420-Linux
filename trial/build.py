"""Build a RAM only Ubuntu 24.04 ARM64 trial and test it without any disks."""
from pathlib import Path
from hashlib import sha256
import gzip
import io
import json
import stat
import subprocess
import tarfile
import time
from lab import build as lab
from scripts import boot_archive, verify_inputs
from lab.build import check

HERE = Path(__file__).resolve().parent
CACHE = lab.CACHE.parent / 'p3'
NAME = "ubuntu-24.04-minimal-cloudimg-arm64-root.tar.xz"
SIGNER = 'D2EB44626FDDC30B513D5BB71A5D6C4C7DB87C81'
SHA = "5a13bd709bf2e17de4fc81da0c43f639b0fa9827a40aa8708f4f8e16c07c1c4e"
# Keep the exact bytes already installed available for verification and rollback.
OUTPUT = CACHE / "candidate"
IMAGE = OUTPUT / "kirin-ubuntu-ram.gz"
FLAGS = ('root=/dev/ram0 ro noresume kirin_ram_trial systemd.unit=kirin.target '
         'systemd.gpt_auto=0 fstab=no systemd.show_status=yes panic=20')
TERMINAL_FLAGS = FLAGS + ' kirin_terminal'
LAN_FLAGS = TERMINAL_FLAGS + ' kirin_ethernet'


def source():
    verify_inputs.check_signature(SIGNER, "p3/cloud.gpg", "p3/SHA256SUMS.gpg", "p3/SHA256SUMS")
    check(SHA + " *" + NAME in (CACHE / "SHA256SUMS").read_text().splitlines(), 'cloud manifest')
    check(sha256((CACHE / NAME).read_bytes()).hexdigest() == SHA, 'Ubuntu archive digest')
    return tarfile.open(CACHE / NAME)
