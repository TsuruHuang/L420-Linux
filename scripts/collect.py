"""Host-side read-only inventory via OpenSSH. Standard library only."""
import argparse
import getpass
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
GROUPS = ("system", "kernel", "boot", "devices", "drivers", "policy", "trace")
EXTRA_GROUPS = ("internal", "authorization", "activation-traces")
OPTIONS = ["-o", "StrictHostKeyChecking=yes", "-o", "UpdateHostKeys=no",
           "-o", "NumberOfPasswordPrompts=1", "-o", "ConnectTimeout=10",
           "-o", "ClearAllForwardings=yes", "-o", "ForwardAgent=no",
           "-o", "ServerAliveInterval=10", "-o", "ServerAliveCountMax=2"]
REMOTE = "/etc/os-release"


def digest(data):
    return hashlib.sha256(data).hexdigest()
