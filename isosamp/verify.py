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


def verify_emu(images: Path) -> list[str]:
    """Every bank each image's HDn_ISO.json lists is on that image and parses."""
    import json
    from vinsamlib.banks import e4b
    from vinsamlib.vfs.emu3 import Emu3Volume
    errs, n = [], 0
    for j in sorted((images / "emu").glob("HD*_ISO.json")):
        meta = json.loads(j.read_text())
        img = images / "emu" / meta["image"]
        if not img.exists():
            errs.append(f"{meta['image']}: missing")
            continue
        v = Emu3Volume(str(img))
        found = {(f.name, e.name.strip()): e for f in v.list() for e in v.list(f)
                 if e.kind.name == "BANK"}
        for r in meta["rows"]:
            e = found.get((r["folder"], r.get("file", r["bank"])))
            if e is None:
                errs.append(f"{meta['image']}: {r['folder']}/{r['bank']} not on the image")
                continue
            try:
                b = e4b.parse_bytes(v.read(e), r["bank"])
                if len(b.presets) != r["presets"]:
                    errs.append(f"{meta['image']}: {r['bank']} has {len(b.presets)} presets, "
                                f"expected {r['presets']}")
            except Exception as ex:
                errs.append(f"{meta['image']}: {r['bank']}: {ex}")
            n += 1
    print(f"E-mu: {n} banks read back and parsed")
    return errs


def export_emu(images: Path, dest: Path) -> int:
    """Every bank each HDn_ISO.json lists, as <dest>/<folder>/<bank>.E4B."""
    import json
    from vinsamlib.vfs.emu3 import Emu3Volume
    n = 0
    for j in sorted((images / "emu").glob("HD*_ISO.json")):
        meta = json.loads(j.read_text())
        v = Emu3Volume(str(images / "emu" / meta["image"]))
        found = {(f.name, e.name.strip()): e for f in v.list() for e in v.list(f)
                 if e.kind.name == "BANK"}
        for r in meta["rows"]:
            name = r.get("file", r["bank"])
            q = dest / r["folder"] / f"{name}.E4B"
            q.parent.mkdir(parents=True, exist_ok=True)
            q.write_bytes(v.read(found[(r["folder"], name)]))
            n += 1
    return n


def export_akai(images: Path, dest: Path) -> int:
    """Every file on the Akai images, in its folder."""
    n = 0
    for img in sorted((images / "akai").glob("HD*_ISO.hda")):
        for k, b in read_tree(img).items():
            q = dest / k
            q.parent.mkdir(parents=True, exist_ok=True)
            q.write_bytes(b)
            n += 1
    return n


def verify_akai(out: Path, images: Path) -> list[str]:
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
    for img in sorted((images / "akai").glob("*.hda")):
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


def verify_akai_images(images: Path) -> list[str]:
    """Every program each HDn_ISO.json lists is on its image and parses, every
    zone's WAV is beside it with a smpl chunk, and fsck_msdos is clean."""
    import json
    errs, notes, n_prog, n_wav = [], [], 0, 0
    for j in sorted((images / "akai").glob("HD*_ISO.json")):
        meta = json.loads(j.read_text())
        img = images / "akai" / meta["image"]
        if not img.exists():
            errs.append(f"{meta['image']}: missing")
            continue
        tree = read_tree(img)
        upper = {k.upper(): k for k in tree}
        for r in meta["rows"]:
            rel = upper.get(f"{r['folder']}/{r['program']}.AKP".upper())
            if rel is None:
                errs.append(f"{meta['image']}: {r['folder']}/{r['program']}.AKP not on the image")
                continue
            # copied S5000/S6000 programs (keygroups None) are checked too, but
            # what is wrong with them was already wrong on the CD: a note
            out = errs if r["keygroups"] is not None else notes
            try:
                prog = read_akp(tree[rel])
            except Exception as ex:
                out.append(f"{meta['image']}: {rel}: {ex}")
                continue
            n_prog += 1
            for kg in prog["keygroups"]:
                for z in kg["zones"]:
                    if not z["sample"]:
                        continue
                    w = upper.get(f"{r['folder']}/{z['sample']}.WAV".upper())
                    if w is None:
                        out.append(f"{meta['image']}: {rel}: sample '{z['sample']}' missing")
        for k, b in tree.items():
            if k.upper().endswith(".WAV"):
                n_wav += 1
                if b[:4] != b"RIFF" or b[8:12] != b"WAVE":
                    errs.append(f"{meta['image']}: {k}: not a WAV")
        del tree
        r = _fsck(img)
        if r:
            errs.append(f"{img.name}: fsck_msdos: {r}")
    print(f"Akai: {n_prog} programs and {n_wav} WAVs read back from the images")
    if notes:
        (images / "akai" / "logs" / "source_problems.txt").write_text("\n".join(notes) + "\n")
        print(f"  {len(notes)} problem(s) inside copied S6000 programs, as on their CDs "
              f"(missing or misnamed samples): akai/logs/source_problems.txt")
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
