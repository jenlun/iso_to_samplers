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
    kind: str           # "akai" | "e4b" | "eiii" | "akp" | "roland"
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
    merge: bool | str = "auto"     # True, False, or "auto": merge only small source banks
    rules: list[tuple[str, re.Pattern]] = field(default_factory=list)
    skip: re.Pattern | None = None
    art: Path | None = None
    source: str = ""               # which image set and catalogue: [sources] in discs.toml
    units: list[Unit] = field(default_factory=list)
    _vol: object = None

    @property
    def is_dir(self) -> bool:
        """An already extracted S5000/S6000 CD: folders of .AKP and .WAV."""
        return self.path.is_dir()

    @property
    def is_roland(self) -> bool:
        """A Roland S-750/760/770 disc (no filesystem VinSamLib reads)."""
        if not hasattr(self, "_roland"):
            from .roland import is_roland
            self._roland = not self.is_dir and is_roland(self.path)
        return self._roland

    @property
    def is_akai(self) -> bool:
        """Akai programs at the source (S1000/S3000 volumes or AKP folders)."""
        return self.is_dir or isinstance(self.volume, AkaiVolume)

    @property
    def volume(self):
        if self.is_dir or self.is_roland:
            return None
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

    def _scan_dir(self) -> list[Unit]:
        units = []
        for d in sorted({p.parent for p in self.path.rglob("*") if p.suffix.lower() == ".akp"}):
            rel = d.relative_to(self.path).as_posix()
            if rel == ".":
                rel = self.path.name
            files = [p for p in d.iterdir() if p.is_file()]
            units.append(Unit(rel, d.name, "akp",
                              sum(p.stat().st_size for p in files if p.suffix.lower() == ".wav"), d,
                              n_presets=sum(p.suffix.lower() == ".akp" for p in files),
                              n_samples=sum(p.suffix.lower() == ".wav" for p in files)))
        return units

    def _scan_roland(self) -> list[Unit]:
        """One unit per playable patch, keyed by its category: 'STR/STR:Vl mut vb 1a'."""
        from .roland import category, patch_samples, playable, read_disc
        disc = read_disc(str(self.path))
        units = []
        for pt in disc["patches"]:
            if not playable(disc, pt):
                continue
            sids = patch_samples(disc, pt)
            units.append(Unit(f"{category(pt['name'])}/{pt['name'].replace('/', '-')}", pt["name"],
                              "roland", sum(disc["samples"][i]["audio_len"] for i in sids), pt,
                              n_presets=1, n_samples=len(sids)))
        return units

    def scan(self) -> list[Unit]:
        v = self.volume
        units = self._scan_dir() if self.is_dir else self._scan_roland() if self.is_roland else []
        for folder in (v.list() if v else []):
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
        auto = auto_group_names(units) if units and units[0].kind == "akai" else {}
        if units and units[0].kind in ("e4b", "eiii"):
            folders = {u.key.split("/")[0] for u in units}
            if len(folders) == 1:     # one folder ("Designed by S&M.", "Default Folder")
                auto = {folders.pop(): self.short[:13]}
        for u in units:
            if self.skip and self.skip.search(u.key):
                continue
            part = u.key.split("/")[0]
            u.group = next((g for g, rx in self.rules if rx.search(u.key)), auto.get(part, part))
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


_STOP = {"VOL", "VOLUME", "THE", "AND", "MIX", "NEW", "ALL", "SET", "TRACK", "TRK", "LOOP",
         "LOOPS", "CONT", "PART", "STEREO", "MONO"}


def auto_group_names(units: list[Unit]) -> dict[str, str]:
    """Partition letter -> a name from the word most of its volumes share,
    e.g. "LA KICK | TIGHT KICK | ROCK KICK" -> "Kick"; when no word stands
    out, the partition letter and its first volume ("A Conga"). Used for Akai discs that discs.toml gives no rules for."""
    by_part: dict[str, list[str]] = {}
    for u in units:
        by_part.setdefault(u.key.split("/")[0], []).append(u.name)
    out = {}
    for part, names in by_part.items():
        counts: dict[str, int] = {}
        for n in names:
            for w in set(re.findall(r"[A-Z]{3,}", n.upper())) - _STOP:
                counts[w] = counts.get(w, 0) + 1
        best = max(counts.items(), key=lambda kv: (kv[1], len(kv[0]), kv[0]), default=(None, 0))
        if best[0] and best[1] >= max(2, 0.4 * len(names)):
            out[part] = best[0].title()[:13]
        else:
            # no shared word: name it after where it starts
            first = re.sub(r"^[\d\s.+-]+", "", names[0]).strip() or names[0].strip()
            out[part] = f"{part} {first.title()}"[:13].strip()
    return out


def load_discs(config: Path, library: Path, only: list[str] | None = None) -> list[Disc]:
    cfg = tomllib.loads(config.read_text())
    sources = cfg.get("sources", {})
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
            merge=d.get("merge", "auto"),
            rules=[(g, re.compile(rx)) for g, rx in d.get("groups", [])],
            skip=re.compile(d["skip"]) if d.get("skip") else None,
            art=config.parent / d["art"] if d.get("art") else None,
            # the library folder the disc is in; a folder [sources] does not
            # name is a source of its own
            source=sources.get(Path(d["iso"]).parts[0], Path(d["iso"]).parts[0])))
    # By name, so the catalogue and the images run alphabetically whatever
    # order discs.toml lists them in; numbers compare as numbers (Vol. 2 < Vol. 10).
    discs.sort(key=lambda d: [int(t) if t.isdigit() else t.casefold()
                              for t in re.split(r"(\d+)", d.name)])
    return discs


def library_items(library: Path) -> list[Path]:
    """Disc images (.iso, .dmg) and extracted AKP folders. A folder that holds
    disc images is a shelf, not a disc, and is looked into instead."""
    out = []

    def walk(d: Path, depth: int) -> None:
        for p in sorted(d.iterdir()):
            if p.is_file() and p.suffix.lower() in (".iso", ".dmg"):
                out.append(p)
            elif p.is_dir() and depth < 2:
                files = list(p.rglob("*"))
                if any(f.suffix.lower() in (".iso", ".dmg") for f in files):
                    walk(p, depth + 1)
                elif any(f.suffix.lower() == ".akp" for f in files):
                    out.append(p)

    walk(library, 0)
    return out


def unconfigured(config: Path, library: Path) -> list[Path]:
    """Discs in the library that discs.toml does not mention."""
    known = {d["iso"] for d in tomllib.loads(config.read_text()).get("disc", [])}
    return [p for p in library_items(library) if p.relative_to(library).as_posix() not in known]
