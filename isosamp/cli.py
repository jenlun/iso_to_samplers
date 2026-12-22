"""isosamp command line."""
from __future__ import annotations

import argparse
import csv
import json
import shutil
import time
from pathlib import Path

from .catalog import load_discs, set_name, unconfigured
from .plan import akai_plan, emu_plan

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_LIBRARY = next((p for p in (Path("/Volumes/Media/Sounds/ISO"), ROOT / "references")
                        if p.is_dir()), ROOT / "references")


def _mb(n: int) -> str:
    return f"{n / 2**20:6.1f} MB"


def cmd_scan(a) -> None:
    for p in unconfigured(a.config, a.library):
        print(f"[not in discs.toml] {p.name}")
    for d in load_discs(a.config, a.library, a.disc):
        units = d.scan()
        kinds = sorted({u.kind for u in units})
        print(f"\n## {d.name}  ({d.source}: {d.iso}; {', '.join(kinds)}; {len(units)} units, "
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
    from .emu_images import build
    if a.emu_fat:
        print("[note] --emu-fat needs every bank at once; it is not built in batch mode")
    rows = build(discs, a.images / ".work" / "emu", a.images / "emu", a.bank_mb, a.emu_disk_mb,
                 a.resume)
    _manifest(a.out, "emu", rows)
    _csv(a.out / "emu_report.csv", [{k: v for k, v in r.items() if k != "presets_list"}
                                    for r in rows])


def build_akai(a, discs) -> None:
    if not a.no_images:
        from .akai_images import build
        rows = build(discs, a.images / ".work" / "akai", a.images / "akai", a.gen, a.resume)
        _manifest(a.out, "akai", rows)
        _csv(a.out / "akai_report.csv", rows)
        return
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


def by_source(a, discs=None):
    """(source, its discs, a copy of the arguments pointed at its own folders).
    Each source is a set of images and a catalogue of its own:
    <images>/<source> CDs/{emu,akai}, out/<source> CDs/ for the manifest,
    reports and work files."""
    discs = load_discs(a.config, a.library, a.disc) if discs is None else discs
    sources = list(dict.fromkeys(d.source for d in discs))
    if a.source:
        # an exact source or set name ("Akai", "Akai CDs") wins over a part of one
        want = {s.casefold() for s in a.source}
        exact = [s for s in sources if want & {s.casefold(), set_name(s).casefold()}]
        sources = exact or [s for s in sources if any(w in s.casefold() for w in want)]
    for src in sources:
        sa = argparse.Namespace(**vars(a))
        sa.out = a.out / set_name(src)
        sa.images = a.images / set_name(src)
        sa.out.mkdir(parents=True, exist_ok=True)
        yield src, [d for d in discs if d.source == src], sa


def cmd_build(a) -> None:
    for src, discs, sa in by_source(a):
        for d in discs:
            d.scan()
        if a.target in ("emu", "both"):
            print(f"{set_name(src)}: E-mu banks")
            build_emu(sa, discs)
        if a.target in ("akai", "both"):
            print(f"{set_name(src)}: Akai programs")
            build_akai(sa, discs)


def cmd_sheet(a) -> None:
    from .sheet import write_sheet
    for src, discs, sa in by_source(a):
        if not (sa.out / "manifest.json").exists():
            print(f"{set_name(src)}: not built, no catalogue")
            continue
        print(write_sheet(sa.out, sa.images, discs, a.out / f"{set_name(src)}.pdf", src))


def cmd_verify(a) -> None:
    errs = []
    for src, _discs, sa in by_source(a):
        print(set_name(src))
        errs += [f"{src}: {e}" for e in _verify(sa)]
    for e in errs[:50]:
        print("  " + e)
    print(f"{len(errs)} problem(s)")
    raise SystemExit(1 if errs else 0)


def cmd_export(a) -> None:
    from .verify import export_akai, export_emu
    for src, _discs, sa in by_source(a):
        dest = a.dest / set_name(src)
        n = export_emu(sa.images, dest / "emu") if (sa.images / "emu").exists() else 0
        m = export_akai(sa.images, dest / "akai") if (sa.images / "akai").exists() else 0
        print(f"{set_name(src)}: {n} E-mu banks, {m} Akai files -> {dest}")


def _verify(a) -> list[str]:
    from .verify import verify_akai, verify_akai_images, verify_emu
    errs = []
    if (a.images / "emu").exists():
        errs += verify_emu(a.images)
    if list((a.images / "akai").glob("HD*_ISO.json")):
        errs += verify_akai_images(a.images)
    elif (a.out / "akai").exists() and (a.images / "akai").exists():
        errs += verify_akai(a.out, a.images)
    return errs


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="isosamp", description=__doc__)
    ap.add_argument("--library", type=Path, default=DEFAULT_LIBRARY,
                    help=f"folder holding the discs (default {DEFAULT_LIBRARY})")
    ap.add_argument("--config", type=Path, default=ROOT / "discs.toml")
    ap.add_argument("--out", type=Path, default=ROOT / "out",
                    help="reports and manifest")
    ap.add_argument("--images", type=Path, default=None,
                    help="where the disk images go, one folder per source, with the "
                         "build's work files in .work beside them "
                         "(default <out>/images)")
    ap.add_argument("--disc", action="append", help="only discs whose name contains this")
    ap.add_argument("--source", action="append",
                    help="only this source's set, e.g. --source 'Emulator X'")
    ap.add_argument("--bank-mb", type=int, default=96,
                    help="largest E-mu bank built by merging (MiB of samples)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan", help="show how each disc will be grouped")
    s.add_argument("-v", "--verbose", action="store_true")
    s.set_defaults(fn=cmd_scan)
    b = sub.add_parser("build", help="write banks/programs and disk images")
    b.add_argument("target", choices=["emu", "akai", "both"], nargs="?", default="both")
    b.add_argument("--no-images", action="store_true", help="Akai: write the folder tree to out/akai, no images")
    b.add_argument("--resume", action="store_true",
                   help="keep finished images and skip what is on them")
    b.add_argument("--emu-disk-mb", type=int, default=4096,
                   help="largest EMU-fs image (4 GB is what mpc2emu has verified)")
    b.add_argument("--emu-fat", action="store_true",
                   help="also one FAT disk for EOS 4.7+ with everything on it")
    b.add_argument("--gen", type=int, default=1, choices=[1, 2, 3],
                   help="AKP chunk generation (try 3 if the S6000 rejects programs)")
    b.set_defaults(fn=cmd_build)
    e = sub.add_parser("export", help="copy the banks, programs and WAVs off the images "
                                      "into <dest>/<set>/{emu,akai}")
    e.add_argument("dest", type=Path)
    e.set_defaults(fn=cmd_export)
    sub.add_parser("sheet", help="PDF catalogue (after build)").set_defaults(fn=cmd_sheet)
    sub.add_parser("verify", help="read back the banks, programs and images").set_defaults(fn=cmd_verify)
    a = ap.parse_args(argv)
    a.images = a.images or a.out / "images"
    a.fn(a)


if __name__ == "__main__":
    main()
