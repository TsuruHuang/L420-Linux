"""Small, synthetic test inputs. Do not require a paired laptop or a local cache."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]


def scratch(parent):
    """Make the empty parent required by path guards, only inside this checkout."""
    ref = ROOT / "references"
    if parent not in (ref, ref / "p2") or parent.resolve() != parent:
        raise ValueError("unexpected scratch directory")
    parent.mkdir(parents=True, exist_ok=True)
    return TemporaryDirectory(dir=parent)


def system_manifest():
    from lab.system_check import spec
    cfg = dict(spec(), size=16 * 1024**3, system_size=32 * 1024**3)
    fixture = Mock(spec=Path)
    fixture.read_text.return_value = json.dumps({"device": cfg})
    return fixture
