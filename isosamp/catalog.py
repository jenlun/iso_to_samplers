"""What is on each disc: discs.toml plus the units (Akai volumes, E-mu banks)
read off the ISO with VinSamLib's readers."""
from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from . import env  # noqa: F401
from vinsamlib.vfs.akai import AkaiVolume  # noqa: E402
from vinsamlib.vfs.detect import sniff  # noqa: E402
from vinsamlib.vfs.emu3 import Emu3Volume  # noqa: E402


@dataclass
class Unit:
    """One loadable thing on a source disc: an Akai volume or an E-mu bank."""
    key: str            # "A/3001 G.PF 2" (Akai) or "Folder/Bank" (E-mu)
    name: str           # volume or bank name
    kind: str           # "akai" | "e4b" | "eiii"
    size: int           # bytes: an Akai volume's samples, an E-mu bank file
    ref: object         # VinSamLib Entry
    group: str = ""
    n_presets: int | None = None    # known for Akai volumes; counted on demand for E-mu
    n_samples: int | None = None


@dataclass
class Disc:
    iso: str
    name: str
    short: str
    path: Path
    merge: bool = True
    rules: list[tuple[str, re.Pattern]] = field(default_factory=list)
    skip: re.Pattern | None = None
    art: Path | None = None
    units: list[Unit] = field(default_factory=list)
    _vol: object = None

    @property
    def is_akai(self) -> bool:
        return isinstance(self.volume, AkaiVolume)

    @property
    def volume(self):
        if self._vol is None:
            cls = sniff(str(self.path))
            if cls not in (AkaiVolume, Emu3Volume):
                raise ValueError(f"{self.path.name}: not an Akai or EMU3 disc ({cls})")
            self._vol = cls(str(self.path))
        return self._vol

    def read(self, unit: Unit) -> bytes:
        return self.volume.read(unit.ref)

    def count(self, unit: Unit) -> tuple[int, int]:
        """(presets, samples) of a unit; parses an E-mu bank the first time."""
        if unit.n_presets is None:
            from vinsamlib.banks import e4b, eiii
            b = (e4b if unit.kind == "e4b" else eiii).parse_bytes(self.read(unit), unit.key)
            unit.n_presets, unit.n_samples = len(b.presets), len(b.samples)
        return unit.n_presets, unit.n_samples

    def scan(self) -> list[Unit]:
        v = self.volume
        units = []
        for folder in v.list():
            if self.is_akai:
                ents = v.list(folder)
                size = sum(e.size for e in ents if e.meta.get("role") == "sample")
                if not any(e.meta.get("role") == "program" for e in ents):
                    continue
                units.append(Unit(folder.name, folder.meta["volume_name"], "akai", size, folder,
                                  n_presets=sum(e.meta.get("role") == "program" for e in ents),
                                  n_samples=sum(e.meta.get("role") == "sample" for e in ents)))
            else:
                for e in v.list(folder):
                    fmt = e.meta.get("format")
                    if fmt not in ("E4B", "EIII"):
                        continue
                    units.append(Unit(f"{folder.name}/{e.name}", e.name, fmt.lower(), e.size, e))
        out = []
        for u in units:
            if self.skip and self.skip.search(u.key):
                continue
            u.group = next((g for g, rx in self.rules if rx.search(u.key)), u.key.split("/")[0])
            out.append(u)
        self.units = out
        return out

    def groups(self) -> dict[str, list[Unit]]:
        if not self.units:
            self.scan()
        out: dict[str, list[Unit]] = {}
        for u in self.units:
            out.setdefault(u.group, []).append(u)
        return out


def load_discs(config: Path, library: Path, only: list[str] | None = None) -> list[Disc]:
    cfg = tomllib.loads(config.read_text())
    discs = []
    for d in cfg.get("disc", []):
        if only and not any(o.lower() in (d["iso"] + d["name"] + d["short"]).lower() for o in only):
            continue
        path = library / d["iso"]
        if not path.exists():
            print(f"[skip] {d['iso']}: not in {library}")
            continue
        if len(d["short"]) > 16:
            raise ValueError(f"{d['iso']}: short name '{d['short']}' is over 16 characters")
        discs.append(Disc(
            iso=d["iso"], name=d["name"], short=d["short"], path=path,
            merge=d.get("merge", True),
            rules=[(g, re.compile(rx)) for g, rx in d.get("groups", [])],
            skip=re.compile(d["skip"]) if d.get("skip") else None,
            art=config.parent / d["art"] if d.get("art") else None))
    return discs


def unconfigured(config: Path, library: Path) -> list[Path]:
    """ISOs in the library that discs.toml does not mention."""
    known = {d["iso"] for d in tomllib.loads(config.read_text()).get("disc", [])}
    return sorted(p for p in library.glob("*.iso") if p.name not in known)
