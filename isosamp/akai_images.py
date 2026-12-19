"""FAT16 images for the S6000, built in batches like the E-mu ones.

Folders (one per category, or per source bank) are written to a local work
folder. When the next folder would not fit in the current image, the batch
becomes HDn_ISO.hda in <images>/akai: every file is read back from the image
and compared byte for byte, fsck_msdos checks it, and only then are the work
files deleted. HDn_ISO.json beside the image lists its folders and programs;
--resume reads these to skip finished folders.

Discs that already are S5000/S6000 sets (folders of AKP + WAV) are copied as
they are, folder for folder; everything else is converted."""
from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

from . import env  # noqa: F401
from .akai_out import Names, _clean, write_folder
from .plan import AkaiFolder, akai_plan, path_name
from sfm2samp.akai.program import FAT16_MAX_MB  # noqa: E402

LABEL = "ISO"
CLUSTER = 32768          # FAT16 clusters at the largest image size


def _mb(files: list[Path]) -> float:
    n_dirs = 1 + len({f.parent for f in files})
    return (sum(-(-f.stat().st_size // CLUSTER) for f in files) + n_dirs) * CLUSTER / 2**20


def copy_akp_folder(f: AkaiFolder, out_root: Path) -> list[dict]:
    """An S6000 set's folders, copied unchanged under <disc>/<their own path>."""
    rows = []
    for u in f.units:
        dest = out_root / path_name(f.disc.name)
        for part in u.key.split("/"):
            dest = dest / _clean(part)
        dest.mkdir(parents=True, exist_ok=True)
        for p in sorted(u.ref.iterdir()):
            if p.is_file() and p.suffix.lower() in (".akp", ".wav"):
                shutil.copyfile(p, dest / (p.stem + p.suffix.upper()))
                if p.suffix.lower() == ".akp":
                    rows.append({"disc": f.disc.name, "group": f.group,
                                 "folder": dest.relative_to(out_root).as_posix(),
                                 "program": p.stem, "keygroups": None, "zones": None,
                                 "source": u.key})
    return rows


def _flush(n: int, batch: list[dict], work: Path, img_dir: Path) -> None:
    from sfm2samp.akai.fat import build_image
    from sfm2samp.akai.fatread import read_tree
    from .verify import _fsck
    path = img_dir / f"HD{n}_{LABEL}.hda"
    files = {f.relative_to(work).as_posix(): f for b in batch for f in b["files"]}
    size = min(FAT16_MAX_MB, max(64, int(_mb(list(files.values())) * 1.02) + 16))
    t = time.time()
    if path.exists():
        path.unlink()
    build_image(path, files, size, label=f"{LABEL}{n}")
    got = read_tree(path)
    for rel, f in files.items():
        if got.get(rel) != f.read_bytes():
            raise RuntimeError(f"{path.name}: {rel} did not read back intact")
    del got
    bad = _fsck(path)
    if bad:
        raise RuntimeError(f"{path.name}: fsck_msdos: {bad}")
    rows = [dict(r, image=path.stem.split("_")[0]) for b in batch for r in b["rows"]]
    meta = {"image": path.name, "size_mb": size, "folders": [b["folder"] for b in batch],
            "rows": rows}
    path.with_suffix(".json").write_text(json.dumps(meta, indent=1))
    for b in batch:
        if b["log"]:
            dst = img_dir / "logs" / (b["folder"].replace("/", " - ") + ".log")
            dst.write_text("\n".join(b["log"]) + "\n")
    for f in files.values():
        f.unlink()
    for d in sorted((p for p in work.rglob("*") if p.is_dir()), key=lambda p: -len(p.parts)):
        if not any(d.iterdir()):
            d.rmdir()
    print(f"== {path.name}: {len(batch)} folders, {len(rows)} programs, {size} MB, "
          f"verified ({time.time() - t:.0f}s)", flush=True)


def build(discs, work: Path, img_dir: Path, gen: int, resume: bool) -> list[dict]:
    img_dir.mkdir(parents=True, exist_ok=True)
    (img_dir / "logs").mkdir(exist_ok=True)
    names = Names(20)                       # sample names, unique across all images
    done: set[str] = set()
    if resume:
        from sfm2samp.akai.fatread import list_tree
        for j in sorted(img_dir.glob(f"HD*_{LABEL}.json")):
            meta = json.loads(j.read_text())
            if (img_dir / meta["image"]).exists():
                done.update(meta["folders"])
                for rel in list_tree(img_dir / meta["image"]):
                    if rel.upper().endswith(".WAV"):
                        names.taken.add(rel.rsplit("/", 1)[-1][:-4].upper())
    else:
        for old in list(img_dir.glob(f"HD*_{LABEL}.hda")) + list(img_dir.glob(f"HD*_{LABEL}.json")):
            old.unlink()
    n = 1 + max((int(p.stem.split("_")[0][2:]) for p in img_dir.glob(f"HD*_{LABEL}.hda")), default=0)
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    batch: list[dict] = []
    used = 0.0
    failed = []
    for d in discs:
        try:
            plan = akai_plan(d)
        except Exception as ex:
            print(f"[FAIL] {d.name}: {ex}", flush=True)
            failed.append(d.name)
            continue
        todo = [f for f in plan if "/".join(f.path) not in done]
        if not todo:
            print(f"-- {d.name}: already on images", flush=True)
            continue
        t, n_prog, mb_disc = time.time(), 0, 0.0
        for f in todo:
            key = "/".join(f.path)
            before = {p for p in work.rglob("*") if p.is_file()}
            log: list[str] = []
            try:
                if all(u.kind == "akp" for u in f.units):
                    rows = copy_akp_folder(f, work)
                else:
                    rows = write_folder(f, work, names, gen, log)
            except Exception as ex:   # one bad folder should not stop the library
                print(f"  [FAIL] {key}: {ex}", flush=True)
                failed.append(f"{d.name}: {key}")
                for p in {p for p in work.rglob("*") if p.is_file()} - before:
                    p.unlink()
                continue
            files = sorted({p for p in work.rglob("*") if p.is_file()} - before)
            mb = _mb(files)
            if mb > FAT16_MAX_MB * 0.95:
                print(f"  [FAIL] {key}: {mb:.0f} MB does not fit on one FAT16 disk", flush=True)
                failed.append(f"{d.name}: {key} (too big)")
                for p in files:
                    p.unlink()
                continue
            if batch and used + mb > FAT16_MAX_MB * 0.95:
                # move this folder aside while the batch before it is imaged
                hold = work.parent / "akai_hold"
                shutil.rmtree(hold, ignore_errors=True)
                for p in files:
                    q = hold / p.relative_to(work)
                    q.parent.mkdir(parents=True, exist_ok=True)
                    p.replace(q)
                _flush(n, batch, work, img_dir)
                for p in files:
                    q = hold / p.relative_to(work)
                    p.parent.mkdir(parents=True, exist_ok=True)
                    q.replace(p)
                shutil.rmtree(hold, ignore_errors=True)
                n, batch, used = n + 1, [], 0.0
            batch.append({"folder": key, "files": files, "rows": rows, "log": log})
            used += mb
            n_prog += len(rows)
            mb_disc += mb
        print(f"-- {d.name}: {len(todo)} folders, {n_prog} programs, {mb_disc:.0f} MB "
              f"({time.time() - t:.0f}s)", flush=True)
    if batch:
        _flush(n, batch, work, img_dir)
    shutil.rmtree(work, ignore_errors=True)
    if failed:
        print(f"{len(failed)} failure(s):\n  " + "\n  ".join(failed), flush=True)
    rows = []
    for j in sorted(img_dir.glob(f"HD*_{LABEL}.json"), key=lambda p: int(p.stem.split("_")[0][2:])):
        rows += json.loads(j.read_text())["rows"]
    return rows
