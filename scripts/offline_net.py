"""On Windows, stage verified Ubuntu ARM64 networking tools for offline transfer."""
import argparse
import json
import lzma
import re
import subprocess
import tempfile
from hashlib import sha256
from pathlib import Path

from scripts import verify_inputs as v
from trial.build import source, SHA

CACHE = v.REF / 'offline-net'
PACKAGES = ('iw', 'rfkill', 'wireless-regdb', 'wpasupplicant', 'libnl-3-200',
            'libnl-genl-3-200', 'libnl-route-3-200', 'libpcsclite1')
URL = 'https://ports.ubuntu.com/ubuntu-ports/'


def verify(path, rec):
    v.require(path.is_file() and path.stat().st_size == int(rec['Size']) and
              sha256(path.read_bytes()).hexdigest() == rec['SHA256'], f'bad package: {path.name}')
