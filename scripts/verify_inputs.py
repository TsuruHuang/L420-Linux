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
def require(ok, label):
    if not ok:
        raise ValueError(label)
