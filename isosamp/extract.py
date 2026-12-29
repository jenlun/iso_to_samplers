"""Source units -> mpc2emu's common model (Bank / Preset / SampleData).

Akai volumes go through mpc2emu's S1000/S3000 program reader, EIII and E4B
banks through its EIII and E4B parsers. Several units can be gathered into one
Bank: sample names are kept unique across it (16 characters, the E4B limit)."""
from __future__ import annotations

import contextlib
import io
import os
import tempfile
from pathlib import Path

from . import env  # noqa: F401
from .catalog import Disc, Unit
from models.common import Bank  # noqa: E402
from parsers.akai_s3000_parser import build_preset_from_program, parse_program_bytes  # noqa: E402

NAME_LEN = 16


@contextlib.contextmanager
def quiet(log: list[str] | None = None):
    """mpc2emu reports on stdout; keep its warnings, drop the rest."""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        yield
    if log is not None:
        log += [l.strip() for l in buf.getvalue().splitlines()
                if "WARN" in l.upper() or "⚠" in l]


def _unique(name: str, taken: set[str]) -> str:
    base = name[:NAME_LEN]
    n = 2
    while base in taken:
        suf = f"~{n}"
        base = name[:NAME_LEN - len(suf)] + suf
        n += 1
    taken.add(base)
    return base


def fix_constant_pitch(preset, raw: bytes, s3000: bool) -> None:
    """Undo mpc2emu's constant-pitch misread (be3cbd9, 2026-09-27): it tests
    the CP1..CP4 bytes on its parsed keygroup dict, whose 24 keys make the
    offsets 132..135 out of range, so all() of nothing marks every voice
    non-transpose and the E6400 plays every key at the sample's own pitch.
    Read the bytes from the raw program instead: unless a keygroup really
    has all four set, no voice is constant pitch."""
    from parsers.akai_s3000_parser import AKAI_CP_OFFSETS, _block_len
    blk = _block_len(s3000)
    const = False
    for off in range(blk, len(raw) - blk + 1, blk):
        kg = raw[off:off + blk]
        if kg[0] == 0x02 and all(c < len(kg) and kg[c] == 1 for c in AKAI_CP_OFFSETS):
            const = True
    if not const:
        for v in preset.voices:
            v.non_transpose = False


def add_akai_volume(disc: Disc, unit: Unit, bank: Bank, log: list[str]) -> int:
    """Append a volume's programs (and the samples they use) to `bank`.
    Sample names resolve within the volume, as on the sampler."""
    vol = disc.volume
    smap: dict[str, bytes] = {}
    progs = []
    for e in vol.list(unit.ref):
        role = e.meta.get("role")
        if role == "sample":
            smap[e.meta["akai_name"].strip().upper()] = vol.read(e)
        elif role == "program":
            progs.append((e.name, vol.read(e), e.meta.get("akai_type")))

    def load(name: str):
        return smap.get(name.strip().upper())

    from vinsamlib.banks import akai as vs_akai
    cache: dict = {}
    taken = {s.name for s in bank.samples}
    n = 0
    with quiet(log):
        for fname, raw, ftype in progs:
            prog = parse_program_bytes(raw, fallback_name=fname.rsplit(".", 1)[0],
                                       s3000=vs_akai.generation_of_ftype(ftype))
            if prog is None:
                log.append(f"{unit.key}: unreadable program {fname}")
                continue
            missing: set = set()
            preset = build_preset_from_program(prog, load, bank,
                                               fallback_name=fname.rsplit(".", 1)[0],
                                               cache=cache, taken=taken, quiet=True,
                                               missing_out=missing)
            if missing:
                log.append(f"{unit.key}/{fname}: {len(missing)} sample(s) not on the volume")
            if preset is None:
                log.append(f"{unit.key}/{fname}: no keygroup has a sample")
                continue
            fix_constant_pitch(preset, raw, vs_akai.generation_of_ftype(ftype))
            preset.source = unit.key  # where it came from, for the report
            bank.presets.append(preset)
            n += 1
    return n


def add_akp_dir(disc: Disc, unit: Unit, bank: Bank, log: list[str]) -> int:
    """Append an S5000/S6000 folder's programs to `bank`. Zones name WAVs in
    the same folder; roots and loops come from the WAVs' smpl chunks."""
    from models.common import Envelope, LoopType, Preset, SampleData, VoiceLayer, ZoneMapping
    from sfm2samp.akai.akp import env_to_seconds, read_akp
    from sfm2samp.wav import read_wav

    d: Path = unit.ref
    wavs = {p.stem.upper(): p for p in d.iterdir() if p.suffix.lower() == ".wav"}
    taken = {s.name for s in bank.samples}
    loaded: dict[str, tuple[str, int]] = {}     # WAV stem -> (sample name, root)

    def sample(stem: str):
        key = stem.strip().upper()
        if key in loaded:
            return loaded[key]
        p = wavs.get(key)
        if p is None:
            return None
        try:
            pcm, rate, root, loop = read_wav(p)
        except Exception as ex:
            log.append(f"{unit.key}/{p.name}: unreadable WAV ({ex})")
            loaded[key] = None
            return None
        name = _unique(stem.strip(), taken)
        bank.samples.append(SampleData(
            name=name, data=pcm.astype("<i2").tobytes(), sample_rate=rate,
            channels=pcm.shape[1], bit_depth=16,
            loop_type=LoopType.FORWARD if loop else LoopType.NO_LOOP,
            loop_start=loop[0] if loop else 0, loop_end=loop[1] - 1 if loop else 0,
            root_note=root))
        loaded[key] = (name, root)
        return loaded[key]

    n = 0
    for p in sorted(d.iterdir()):
        if p.suffix.lower() != ".akp":
            continue
        try:
            prog = read_akp(p.read_bytes())
        except Exception as ex:
            log.append(f"{unit.key}/{p.name}: unreadable program ({ex})")
            continue
        voices = []
        for kg in prog["keygroups"]:
            zones = []
            for z in kg["zones"]:
                hit = sample(z["sample"])
                if hit is None:
                    log.append(f"{unit.key}/{p.name}: sample '{z['sample']}' not in the folder")
                    continue
                name, root = hit
                lo_v, hi_v = sorted((z["lovel"], z["hivel"]))
                zones.append(ZoneMapping(
                    sample_name=name, lo_key=kg["lokey"], hi_key=kg["hikey"],
                    lo_vel=lo_v, hi_vel=hi_v, root_key=root,
                    coarse_tune=z["semi"], fine_tune=z["fine"],
                    pan=max(-1.0, min(1.0, z["pan"] / 50)),
                    volume=max(-24.0, min(12.0, float(z["level"])))))
            if not zones:
                continue
            amp = kg["amp"]
            v = VoiceLayer(zones=zones, amp_env=Envelope(
                attack=env_to_seconds(amp["attack"]), decay=env_to_seconds(amp["decay"]),
                sustain=amp["sustain"] / 100, release=env_to_seconds(amp["release"])))
            mode, cutoff, res = kg.get("filter", (0, 100, 0))
            if cutoff < 100:
                v.filter_type = 2                    # 2-pole low-pass
                v.filter_cutoff = 20000.0 ** (cutoff / 100)
                v.filter_resonance = min(1.0, res / 12)
            voices.append(v)
        if not voices:
            log.append(f"{unit.key}/{p.name}: no keygroup has a sample")
            continue
        preset = Preset(name=p.stem[:16], voices=voices)
        preset.source = unit.key
        bank.presets.append(preset)
        n += 1
    return n


def parse_emu_unit(disc: Disc, unit: Unit, log: list[str]) -> Bank:
    """An E4B or EIII bank off an EMU3 disc, parsed by mpc2emu."""
    from parsers.e4b_parser import parse_e4b
    from parsers.eiii_parser import parse_eiii
    data = disc.read(unit)
    fd, tmp = tempfile.mkstemp(suffix=".e4b" if unit.kind == "e4b" else ".eiii")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        with quiet(log):
            b = parse_e4b(tmp) if unit.kind == "e4b" else parse_eiii(tmp)
    finally:
        os.unlink(tmp)
    for p in b.presets:
        p.source = unit.key
    return b


def merge_into(bank: Bank, other: Bank) -> None:
    """Add `other`'s presets and samples to `bank`, renaming clashing samples."""
    taken = {s.name for s in bank.samples}
    rename = {}
    for s in other.samples:
        new = _unique(s.name, taken)
        if new != s.name:
            rename[s.name] = new
            s.name = new
        bank.samples.append(s)
    for p in other.presets:
        for v in p.voices:
            for z in v.zones:
                z.sample_name = rename.get(z.sample_name, z.sample_name)
        bank.presets.append(p)


def units_bank(disc: Disc, units: list[Unit], name: str, log: list[str],
               target: str = "akai") -> Bank:
    """The units as one bank of the model. `target` ("emu" or "akai") lets a
    source that has a native E-mu form (Emulator X) keep it for the E4B."""
    bank = Bank(name=name[:NAME_LEN])
    for u in units:
        if u.kind == "akai":
            add_akai_volume(disc, u, bank, log)
        elif u.kind == "akp":
            add_akp_dir(disc, u, bank, log)
        elif u.kind == "exb":
            from .exb import add_presets
            path, rel, pr = u.ref
            add_presets(path, rel, [pr], bank, {s.name for s in bank.samples}, u.key, log,
                        target)
        elif u.kind == "floppy":
            from .floppies import add_disk
            add_disk(u.ref, bank, log, u.key)
        elif u.kind == "wave":
            from .akwf import add_wave
            add_wave(u.ref, bank, log, u.key)
        elif u.kind == "wavcd":
            from .wavcd import add_preset
            add_preset(u.ref, bank, log, u.key)
        elif u.kind == "roland":
            from .roland import add_patches
            add_patches(disc.path, [u.ref], bank, {s.name for s in bank.samples}, u.key, log)
        else:
            merge_into(bank, parse_emu_unit(disc, u, log))
    for i, p in enumerate(bank.presets):
        p.program_number = i % 128
    return bank
