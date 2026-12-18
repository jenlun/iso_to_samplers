"""Read back everything `build` wrote and check it.

- every E4B parses (VinSamLib and mpc2emu) and the EMU-fs images hold each
  bank byte for byte, in the folders the plan named;
- every AKP parses, every zone names a WAV in the same folder, every WAV is a
  16-bit file with a smpl chunk, and the FAT16 images hold each file byte for
  byte."""
from __future__ import annotations

import subprocess
from pathlib import Path

from . import env  # noqa: F401
from .extract import quiet
from sfm2samp.akai.akp import read_akp  # noqa: E402
from sfm2samp.akai.fatread import read_tree  # noqa: E402
from sfm2samp.wav import read_wav  # noqa: E402


def verify_emu(out: Path) -> list[str]:
    from parsers.e4b_parser import parse_e4b
    from vinsamlib.banks import e4b
    from vinsamlib.vfs.emu3 import Emu3Volume
    errs = []
    banks = {}
    for f in sorted((out / "emu").rglob("*.E4B")):
        data = f.read_bytes()
        try:
            b = e4b.parse_bytes(data, str(f))
            with quiet():
                m = parse_e4b(str(f))
            if len(b.presets) != len(m.presets):
                errs.append(f"{f}: VinSamLib sees {len(b.presets)} presets, mpc2emu {len(m.presets)}")
        except Exception as ex:
            errs.append(f"{f}: {ex}")
        banks[(f.parent.name, f.stem)] = data
    found = {}
    for img in sorted((out / "images" / "emu").glob("*.hda")):
        v = Emu3Volume(str(img))
        for folder in v.list():
            for e in v.list(folder):
                if e.kind.name == "BANK":
                    found[(folder.name, e.name.strip())] = v.read(e)
    for key, data in banks.items():
        got = found.get(key)
        if got is None:
            errs.append(f"EMU-fs: {key[0]}/{key[1]} not on any image")
        elif got != data:
            errs.append(f"EMU-fs: {key[0]}/{key[1]} differs from the bank file")
    print(f"E-mu: {len(banks)} banks checked, {len(found)} on images")
    return errs


def verify_akai(out: Path) -> list[str]:
    errs = []
    root = out / "akai"
    files = {p.relative_to(root).as_posix(): p for p in root.rglob("*") if p.is_file()}
    n_prog = n_zone = 0
    for rel, p in files.items():
        if p.suffix == ".AKP":
            try:
                prog = read_akp(p.read_bytes())
            except Exception as ex:
                errs.append(f"{rel}: {ex}")
                continue
            n_prog += 1
            for kg in prog["keygroups"]:
                for z in kg["zones"]:
                    n_zone += 1
                    if not (p.parent / f"{z['sample']}.WAV").exists():
                        errs.append(f"{rel}: zone names missing sample '{z['sample']}'")
        elif p.suffix == ".WAV":
            try:
                pcm, rate, root_key, _loop = read_wav(p)
                if not (0 <= root_key <= 127) or rate < 4000 or len(pcm) == 0:
                    errs.append(f"{rel}: odd WAV (rate {rate}, root {root_key}, {len(pcm)} frames)")
            except Exception as ex:
                errs.append(f"{rel}: {ex}")
    on_images: dict[str, bytes] = {}
    for img in sorted((out / "images" / "akai").glob("*.hda")):
        on_images.update(read_tree(img))
        r = _fsck(img)
        if r:
            errs.append(f"{img.name}: fsck_msdos: {r}")
    for rel, p in files.items():
        got = on_images.get(rel)
        if got is None:
            errs.append(f"FAT: {rel} not on any image")
        elif got != p.read_bytes():
            errs.append(f"FAT: {rel} differs")
    print(f"Akai: {n_prog} programs, {n_zone} zones, {len(files)} files checked, "
          f"{len(on_images)} on images")
    return errs


def _fsck(img: Path) -> str:
    """macOS fsck_msdos on the image's partition, read-only. '' when clean."""
    import shutil
    if not shutil.which("hdiutil") or not shutil.which("fsck_msdos"):
        return ""          # not on macOS: skip
    att = subprocess.run(["hdiutil", "attach", "-imagekey", "diskimage-class=CRawDiskImage",
                          "-nomount", "-readonly", str(img)], capture_output=True, text=True)
    if att.returncode:
        return f"could not attach: {att.stderr.strip()}"
    devs = [l.split()[0] for l in att.stdout.splitlines() if l.strip()]
    try:
        part = next((d for d in devs if "s1" in d), devs[0])
        r = subprocess.run(["fsck_msdos", "-n", part], capture_output=True, text=True)
        return "" if r.returncode == 0 else (r.stdout + r.stderr).strip().splitlines()[-1]
    finally:
        subprocess.run(["hdiutil", "detach", devs[0]], capture_output=True)
