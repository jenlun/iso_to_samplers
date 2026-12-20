"""EMU-fs images built in batches, for libraries larger than the free disk.

Banks are written to a local work folder one disc at a time. When the next
disc would not fit in the current image, the batch becomes HDn_ISO.hda in
the image folder, every bank is read back from it and compared byte for
byte, and only then are the bank files deleted. Each image gets a
HDn_ISO.json beside it listing its discs and banks, which is what --resume
reads to skip finished discs and what the catalogue is built from."""
from __future__ import annotations

import json
import math
import shutil
import time
from pathlib import Path

from . import env  # noqa: F401
from .catalog import Disc
from .emu_out import file_name, write_bank
from .extract import quiet
from .plan import emu_plan

LABEL = "ISO"


def cluster_mb(disk_mb: int) -> float:
    from sfm2samp.emu import emufs_cluster_mb
    return emufs_cluster_mb(disk_mb)


def _image_mb(files: list[Path], max_mb: int) -> int:
    from writers.hda_builder import auto_hda_size_mb
    # max_mb only decides where batches split; a disc bigger than that still
    # gets an image it fits on
    return max(256, auto_hda_size_mb([str(f) for f in files], fs="emu"))


def _flush(n: int, batch: list[dict], img_dir: Path, max_mb: int) -> Path:
    """Write batch (a list of disc records) to HDn_ISO.hda, verify, clean up."""
    from vinsamlib.vfs.emu3 import Emu3Volume
    from writers.iso_builder import build_emu_hdd, emu_hdd_append
    path = img_dir / f"HD{n}_{LABEL}.hda"
    files = [Path(f) for d in batch for fo in d["folders"].values() for f in fo]
    size = _image_mb(files, max_mb)
    if path.exists():
        path.unlink()
    t = time.time()
    with quiet():
        build_emu_hdd([], str(path), f"{LABEL}{n}"[:16], size)
        for d in batch:
            for folder, banks in d["folders"].items():
                emu_hdd_append(str(path), banks, folder=folder, on_duplicate="rename")
    # read every bank back before the only other copy is deleted
    v = Emu3Volume(str(path))
    on_disk = {(f.name, e.name.strip()): e for f in v.list() for e in v.list(f)
               if e.kind.name == "BANK"}
    for d in batch:
        for folder, banks in d["folders"].items():
            for b in banks:
                e = on_disk.get((folder, Path(b).stem))
                if e is None or v.read(e) != Path(b).read_bytes():
                    raise RuntimeError(f"{path.name}: {folder}/{Path(b).stem} did not read back intact")
    meta = {"image": path.name, "size_mb": size,
            "discs": [d["disc"] for d in batch if not d.get("part") or d.get("final")],
            "parts": [f'{d["disc"]} (part {d["part"]})' for d in batch if d.get("part")],
            "rows": [r for d in batch for r in d["rows"]]}
    path.with_suffix(".json").write_text(json.dumps(meta, indent=1))
    for f in files:
        f.unlink()
        for side in (f.with_suffix(".log"),):
            if side.exists():
                shutil.move(side, img_dir / "logs" / f"{f.parent.name} - {side.name}")
    print(f"== {path.name}: {len(meta['discs'])} discs, {len(meta['rows'])} banks, {size} MB, "
          f"verified ({time.time() - t:.0f}s)", flush=True)
    return path


def build(discs: list[Disc], work: Path, img_dir: Path, bank_mb: int, max_mb: int,
          resume: bool) -> list[dict]:
    img_dir.mkdir(parents=True, exist_ok=True)
    (img_dir / "logs").mkdir(exist_ok=True)
    done: dict[str, dict] = {}
    if resume:
        for j in sorted(img_dir.glob(f"HD*_{LABEL}.json")):
            meta = json.loads(j.read_text())
            if (img_dir / meta["image"]).exists():
                done.update({d: meta for d in meta["discs"]})
        # a disc split over images that was interrupted before its last part
        # is built again from the start, so its earlier parts go
        for j in sorted(img_dir.glob(f"HD*_{LABEL}.json")):
            meta = json.loads(j.read_text())
            if meta.get("parts") and not meta["discs"] and not any(
                    pt.rsplit(" (part", 1)[0] in done for pt in meta["parts"]):
                (img_dir / meta["image"]).unlink(missing_ok=True)
                j.unlink()
    else:
        for old in list(img_dir.glob(f"HD*_{LABEL}.hda")) + list(img_dir.glob(f"HD*_{LABEL}.json")):
            old.unlink()
    n = 1 + max((int(p.stem.split("_")[0][2:]) for p in img_dir.glob(f"HD*_{LABEL}.hda")), default=0)
    shutil.rmtree(work, ignore_errors=True)
    clus = cluster_mb(max_mb)
    batch: list[dict] = []
    used = 0.0
    failed = []
    for d in discs:
        if d.name in done:
            print(f"-- {d.name}: already on {done[d.name]['image']}", flush=True)
            continue
        t = time.time()
        rec = {"disc": d.name, "folders": {}, "rows": []}
        try:
            plan = emu_plan(d, bank_mb)
        except Exception as ex:
            print(f"[FAIL] {d.name}: {ex}", flush=True)
            failed.append(d.name)
            continue
        taken: set[str] = set()
        rec_mb, part = 0.0, 1
        for b in plan:
            stem, k = file_name(b.name), 2
            while f"{b.folder}/{stem}".upper() in taken:     # two source banks, one name
                suf = f" {k}"
                stem, k = file_name(b.name)[:16 - len(suf)].rstrip() + suf, k + 1
            taken.add(f"{b.folder}/{stem}".upper())
            dest = work / file_name(b.folder) / f"{stem}.E4B"
            log: list[str] = []
            try:
                row = write_bank(b, dest, log)
            except Exception as ex:   # one bad bank should not stop the library
                print(f"  [FAIL] {b.folder}/{b.name}: {ex}", flush=True)
                failed.append(f"{d.name}: {b.name}")
                continue
            if log:
                dest.with_suffix(".log").write_text("\n".join(log) + "\n")
            bmb = math.ceil(dest.stat().st_size / 2**20 / clus) * clus
            if rec["rows"] and used + rec_mb + bmb > max_mb * 0.95:
                if batch:          # the discs before this one get their own image first
                    _flush(n, batch, img_dir, max_mb)
                    n, batch, used = n + 1, [], 0.0
                if rec_mb + bmb > max_mb * 0.95:
                    # this disc alone is larger than an image: what is written
                    # so far becomes one, and the disc goes on in the next
                    rec["part"] = part
                    _flush(n, [rec], img_dir, max_mb)
                    print(f"   {d.name} continues on the next image", flush=True)
                    n, part, rec_mb = n + 1, part + 1, 0.0
                    rec = {"disc": d.name, "folders": {}, "rows": [], "part": part}
            rec["rows"].append(row)
            rec["folders"].setdefault(b.folder, []).append(str(dest))
            rec_mb += bmb
        files = [Path(f) for fo in rec["folders"].values() for f in fo]
        mb = sum(math.ceil(f.stat().st_size / 2**20 / clus) * clus for f in files)
        print(f"-- {d.name}: {len(files)} banks, {mb:.0f} MB ({time.time() - t:.0f}s)", flush=True)
        if "part" in rec:
            rec["final"] = True
        if batch and used + mb > max_mb * 0.95:
            _flush(n, batch, img_dir, max_mb)
            n, batch, used = n + 1, [], 0.0
        batch.append(rec)
        used += mb
    if batch:
        _flush(n, batch, img_dir, max_mb)
    shutil.rmtree(work, ignore_errors=True)
    if failed:
        print(f"{len(failed)} failure(s):\n  " + "\n  ".join(failed), flush=True)
    rows = []
    for j in sorted(img_dir.glob(f"HD*_{LABEL}.json"), key=lambda p: int(p.stem.split("_")[0][2:])):
        rows += json.loads(j.read_text())["rows"]
    return rows
