"""isosamp command line."""
from __future__ import annotations

import argparse
import csv
import json
import shutil
import time
from pathlib import Path

from .catalog import load_discs, unconfigured
from .plan import akai_plan, emu_plan

ROOT = Path(__file__).resolve().parents[1]


def _mb(n: int) -> str:
    return f"{n / 2**20:6.1f} MB"


def cmd_scan(a) -> None:
    for p in unconfigured(a.config, a.library):
        print(f"[not in discs.toml] {p.name}")
    for d in load_discs(a.config, a.library, a.disc):
        units = d.scan()
        kinds = sorted({u.kind for u in units})
        print(f"\n## {d.name}  ({d.iso}; {', '.join(kinds)}; {len(units)} units, "
              f"{_mb(sum(u.size for u in units)).strip()})")
        for b in emu_plan(d, a.bank_mb):
            print(f"  E-mu  {b.folder}/{b.name:16} {_mb(b.size)}  {len(b.units):3} unit(s)")
            if a.verbose:
                for u in b.units:
                    print(f"          {u.key}")
        for f in akai_plan(d):
            print(f"  Akai  {'/'.join(f.path):50} {len(f.units):3} unit(s)")


def _csv(path: Path, rows: list[dict]) -> None:
    if not rows:
        return
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def _manifest(out: Path, key: str, rows: list[dict]) -> None:
    """out/manifest.json: what each bank and folder holds, for `sheet`."""
    path = out / "manifest.json"
    try:
        m = json.loads(path.read_text())
    except (OSError, ValueError):
        m = {}
    m[key] = [r for r in rows if "FAILED" not in str(r.get("how", ""))]
    path.write_text(json.dumps(m, indent=1))


def build_emu(a, discs) -> None:
    from .emu_out import file_name, write_bank
    root = a.out / "emu"
    shutil.rmtree(root, ignore_errors=True)
    folders: dict[str, list[Path]] = {}
    rows = []
    for d in discs:
        for i, b in enumerate(emu_plan(d, a.bank_mb)):
            dest = root / file_name(b.folder) / f"{file_name(b.name)}.E4B"
            log: list[str] = []
            t = time.time()
            try:
                row = write_bank(b, dest, log)
            except Exception as ex:  # one bad bank should not stop the library
                print(f"  [FAIL] {b.folder}/{b.name}: {ex}")
                rows.append({"folder": b.folder, "bank": b.name, "how": f"FAILED: {ex}"})
                continue
            if log:
                dest.with_suffix(".log").write_text("\n".join(log) + "\n")
            rows.append(row)
            folders.setdefault(b.folder, []).append(dest)
            print(f"  {b.folder}/{b.name:16} {row['how']:9} {row['presets']:4} presets "
                  f"{row['mb']:6.1f} MB  {time.time() - t:4.1f}s")
    _manifest(a.out, "emu", rows)
    for r in rows:
        r.pop("presets_list", None)
    _csv(a.out / "emu_report.csv", rows)
    if a.no_images:
        return
    from sfm2samp.emu import build_fat_image, build_images
    img = a.out / "images" / "emu"
    for p in build_images(folders, img, "ISO", a.emu_disk_mb):
        print(f"  image {p}  ({p.stat().st_size / 2**20:.0f} MB)")
    if a.emu_fat:
        p = build_fat_image(folders, a.out / "images" / "emu-fat" / "HD1_ISO.hda", "ISO")
        print(f"  image {p}  ({p.stat().st_size / 2**20:.0f} MB)")


def build_akai(a, discs) -> None:
    from .akai_out import Names, write_folder
    root = a.out / "akai"
    shutil.rmtree(root, ignore_errors=True)
    shutil.rmtree(a.out / "akai_logs", ignore_errors=True)
    names = Names(20)
    rows = []
    for d in discs:
        for f in akai_plan(d):
            log: list[str] = []
            t = time.time()
            try:
                r = write_folder(f, root, names, a.gen, log)
            except Exception as ex:
                print(f"  [FAIL] {'/'.join(f.path)}: {ex}")
                continue
            if log:
                (root.joinpath(*f.path) / "_convert.log").write_text("\n".join(log) + "\n")
            rows += r
            print(f"  {'/'.join(f.path):52} {len(r):4} programs  {time.time() - t:4.1f}s")
    _manifest(a.out, "akai", rows)
    _csv(a.out / "akai_report.csv", rows)
    for logf in root.rglob("_convert.log"):   # logs stay beside the tree, not on the disk
        dst = a.out / "akai_logs" / logf.relative_to(root)
        dst.parent.mkdir(parents=True, exist_ok=True)
        logf.replace(dst)
    if a.no_images:
        return
    from sfm2samp.akai.program import build_images
    for p in build_images(root, a.out / "images" / "akai", "ISO"):
        print(f"  image {p}  ({p.stat().st_size / 2**20:.0f} MB)")


def cmd_build(a) -> None:
    discs = load_discs(a.config, a.library, a.disc)
    for d in discs:
        d.scan()
    if a.target in ("emu", "both"):
        print("E-mu banks")
        build_emu(a, discs)
    if a.target in ("akai", "both"):
        print("Akai programs")
        build_akai(a, discs)


def cmd_sheet(a) -> None:
    from .sheet import write_sheet
    if not (a.out / "manifest.json").exists():
        raise SystemExit("run `isosamp build` first")
    p = write_sheet(a.out, load_discs(a.config, a.library, a.disc), a.out / "Sample CDs.pdf")
    print(p)


def cmd_verify(a) -> None:
    from .verify import verify_akai, verify_emu
    errs = []
    if (a.out / "emu").exists():
        errs += verify_emu(a.out)
    if (a.out / "akai").exists():
        errs += verify_akai(a.out)
    for e in errs[:50]:
        print("  " + e)
    print(f"{len(errs)} problem(s)")
    raise SystemExit(1 if errs else 0)


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="isosamp", description=__doc__)
    ap.add_argument("--library", type=Path, default=ROOT / "references",
                    help="folder holding the .iso files")
    ap.add_argument("--config", type=Path, default=ROOT / "discs.toml")
    ap.add_argument("--out", type=Path, default=ROOT / "out")
    ap.add_argument("--disc", action="append", help="only discs whose name contains this")
    ap.add_argument("--bank-mb", type=int, default=96,
                    help="largest E-mu bank built by merging (MiB of samples)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan", help="show how each disc will be grouped")
    s.add_argument("-v", "--verbose", action="store_true")
    s.set_defaults(fn=cmd_scan)
    b = sub.add_parser("build", help="write banks/programs and disk images")
    b.add_argument("target", choices=["emu", "akai", "both"], nargs="?", default="both")
    b.add_argument("--no-images", action="store_true", help="banks and folders only")
    b.add_argument("--emu-disk-mb", type=int, default=4096,
                   help="largest EMU-fs image (4 GB is what mpc2emu has verified)")
    b.add_argument("--emu-fat", action="store_true",
                   help="also one FAT disk for EOS 4.7+ with everything on it")
    b.add_argument("--gen", type=int, default=1, choices=[1, 2, 3],
                   help="AKP chunk generation (try 3 if the S6000 rejects programs)")
    b.set_defaults(fn=cmd_build)
    sub.add_parser("sheet", help="PDF catalogue (after build)").set_defaults(fn=cmd_sheet)
    sub.add_parser("verify", help="read back the banks, programs and images").set_defaults(fn=cmd_verify)
    a = ap.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
