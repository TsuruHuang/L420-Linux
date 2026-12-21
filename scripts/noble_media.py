"""Authenticate the default Ubuntu Desktop install sources in the official ARM64 ISO."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
from pathlib import Path
import shutil
import subprocess
import tempfile

from scripts import verify_inputs as v

NAME = 'ubuntu-24.04.5-desktop-arm64.iso'
CACHE = v.REF / 'noble-desktop'
BASE = 'https://cdimage.ubuntu.com/ubuntu/releases/24.04/release/'
MIRRORS = ['https://mirrors.' + host + '/ubuntu-cdimage/ubuntu/releases/24.04/release/'
           for host in ('bfsu.edu.cn', 'tuna.tsinghua.edu.cn')] + [BASE]
# Byte positions in this pressing only. Neither offsets nor HTTPS confer trust.
LAYERS = {
    'minimal.squashfs': (94791680, 1903902720, 'a041643c7f4b33bde728d452cdc08dc039b90795e72b68b29fd018f8e5a996c4'),
    'minimal.zh.squashfs': (3826522112, 16433152, '18c67fd2498251d6d1cdfde468854ad2b079406a1d3c7a2a465bf6e800885c8c'),
}
CHUNK = 2 * 1024**2
