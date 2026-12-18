"""Make the mpc2emu and VinSamLib checkouts importable (neither is an
installable package). Both are expected next to this project, or set
ISOSAMP_MPC2EMU / ISOSAMP_VINSAMLIB."""
from __future__ import annotations

import os
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]


def _add(env: str, default: Path, probe: str) -> Path:
    for c in (os.environ.get(env), default):
        if c and (Path(c) / probe).exists():
            p = str(Path(c).resolve())
            if p not in sys.path:
                sys.path.insert(0, p)
            return Path(p)
    raise RuntimeError(f"{default.name} not found: set {env} to its checkout")


def install() -> None:
    os.environ.setdefault("SFM2SAMP_MPC2EMU",
                          os.environ.get("ISOSAMP_MPC2EMU", str(_ROOT / "mpc2emu")))
    _add("ISOSAMP_MPC2EMU", _ROOT / "mpc2emu", "writers/e4b_writer.py")
    _add("ISOSAMP_VINSAMLIB", _ROOT / "VinSamLib", "vinsamlib/vfs/detect.py")


install()
