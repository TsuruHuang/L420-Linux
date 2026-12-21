"""Windows controller for the internal RAM-only trial. Opaque private copies stay in logs/."""
import argparse
import getpass
import json
import re
import sys
import tarfile
import io
import os
import shlex
import subprocess
from pathlib import Path

if __package__:
    from . import inspect_boot as boot, collect
else:
    import inspect_boot as boot, collect

BASE = collect.ROOT
P3 = BASE / "references/p3"
LOGS = BASE / "logs"
BASELINE = json.loads((BASE / "evidence/boot.json").read_text(encoding="utf8"))['verified_files']
