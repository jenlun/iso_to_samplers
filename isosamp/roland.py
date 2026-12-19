"""Roland S-750/760/770 discs, read patch by patch.

mpc2emu reads the samples and the partials (a partial is up to four velocity
or stereo zones of one sample each) but not which partial plays on which key,
so its presets span the whole keyboard. That mapping is in the PATCH record
(512 bytes from 0x155800): at +256, 88 little-endian words, one per key from
A0 (MIDI 21) to C8, each the 0-based index of the partial that key plays,
0xFFFF beyond the 88th key. Checked on two discs: every partial's sample root
lands 21 table positions (= MIDI 21) above where the partial starts, and keys
below the lowest sample repeat the lowest partial, as Roland's own fill does.

A patch becomes one preset. Runs of keys that play the same partial become
zones; a partial's zone slot k (stereo left/right, velocity layers) becomes
voice k, so both sides of a stereo pair and every layer sound. A zone whose
gate lacks bit 3 (drums: 1659 of 1711 zones on the drum disc) does not follow
the keyboard, so each of its keys is rooted on itself.

Not carried (as EOS's own Roland import does not carry them either): patch
and partial envelopes, filters, LFOs, velocity fades, patch-level tuning."""
from __future__ import annotations

import struct
from functools import lru_cache
from pathlib import Path

from . import env  # noqa: F401
from parsers.roland_s7xx_parser import (ROLAND_LOOP_LOOPED, RolandImage,  # noqa: E402
                                        is_roland_image, read_roland_partials,
                                        read_roland_samples)

PATCH_BASE = 0x155800
PATCH_STRIDE = 512
KEY_TABLE = 256
KEYS = 88
LOWEST_KEY = 21
UNUSED = 0xFFFF
PITCHED = 0x08           # partial zone gate bit: the sample follows the keyboard


def is_roland(path: Path) -> bool:
    return path.is_file() and is_roland_image(str(path))


@lru_cache(maxsize=4)
def read_disc(path: str) -> dict:
    """Samples, partials and patches of one disc."""
    samples = read_roland_samples(path)
    partials = read_roland_partials(path)
    with open(path, "rb") as f:
        f.seek(0x118)
        n_patch = struct.unpack("<H", f.read(2))[0]
        f.seek(PATCH_BASE)
        raw = f.read(PATCH_STRIDE * n_patch)
    patches = []
    for i in range(len(raw) // PATCH_STRIDE):
        r = raw[PATCH_STRIDE * i:PATCH_STRIDE * (i + 1)]
        name = r[:16].decode("latin1").rstrip("\x00 ").rstrip()
        table = struct.unpack(f"<{KEYS}H", r[KEY_TABLE:KEY_TABLE + 2 * KEYS])
        runs = []                      # (lo_key, hi_key, partial)
        for k, p in enumerate(table):
            if p == UNUSED or p >= len(partials):
                continue
            key = LOWEST_KEY + k
            if runs and runs[-1][2] == p and runs[-1][1] == key - 1:
                runs[-1] = (runs[-1][0], key, p)
            else:
                runs.append((key, key, p))
        patches.append({"index": i, "name": name, "runs": runs})
    return {"samples": samples, "partials": partials, "patches": patches}


def category(name: str) -> str:
    """'STR:Vl mut vb 1a' -> 'STR'; names without a prefix -> 'Misc'."""
    head, sep, _ = name.partition(":")
    return head.strip() if sep and 1 <= len(head.strip()) <= 4 else "Misc"


def playable(disc: dict, patch: dict) -> bool:
    """False for divider patches ('===:Keys Vol.I==') and empty ones."""
    if patch["name"].startswith("=") or not patch["runs"]:
        return False
    return any(disc["partials"][p]["zones"] for _lo, _hi, p in patch["runs"])


def patch_samples(disc: dict, patch: dict) -> set[int]:
    return {z["sample"] for _lo, _hi, p in patch["runs"]
            for z in disc["partials"][p]["zones"] if z["sample"] < len(disc["samples"])}


def add_patches(path: Path, patches: list[dict], bank, taken: set[str], source: str,
                log: list[str]) -> int:
    """Append `patches` to `bank` as presets, loading the samples they use."""
    from models.common import LoopType, Preset, SampleData, VoiceLayer, ZoneMapping
    from .extract import _unique
    disc = read_disc(str(path))
    S, P = disc["samples"], disc["partials"]
    loaded: dict[int, tuple[str, int]] = getattr(bank, "_roland_loaded", {})
    bank._roland_loaded = loaded
    n = 0
    with RolandImage(str(path)) as img:
        for pt in patches:
            voices: dict[int, list] = {}
            for lo, hi, p in pt["runs"]:
                for slot, z in enumerate(P[p]["zones"]):
                    sid = z["sample"]
                    if sid >= len(S):
                        log.append(f"{pt['name']}: partial {P[p]['name']} names sample {sid}, "
                                   f"not on the disc")
                        continue
                    s = S[sid]
                    if (str(path), sid) not in loaded:
                        pcm = img.at(s["audio_off"], s["audio_len"])
                        frames = len(pcm) // 2
                        ls, le = max(0, s["loop_start"]), s["loop_end"]
                        looped = s["loop_mode"] == ROLAND_LOOP_LOOPED and 0 <= ls < le <= frames
                        name = _unique(s["name"] or f"SMP {sid}", taken)
                        root = s["root"] if 0 < s["root"] < 128 else 60
                        bank.samples.append(SampleData(
                            name=name, data=pcm, sample_rate=s["rate"], channels=1,
                            bit_depth=16,
                            loop_type=LoopType.FORWARD if looped else LoopType.NO_LOOP,
                            loop_start=ls if looped else 0, loop_end=le if looped else 0,
                            root_note=root))
                        loaded[(str(path), sid)] = (name, root)
                    name, root = loaded[(str(path), sid)]
                    lo_v, hi_v = sorted((z["lo_vel"], z["hi_vel"]))
                    # gate bit 3 = pitched. Without it the sample plays at its own
                    # pitch on every key (drums), so each key is rooted on itself.
                    spans = ([(lo, hi, root)] if z["gate"] & PITCHED
                             else [(k, k, k) for k in range(lo, hi + 1)])
                    for a, b, r in spans:
                        voices.setdefault(slot, []).append(ZoneMapping(
                            sample_name=name, lo_key=a, hi_key=b, lo_vel=lo_v, hi_vel=hi_v,
                            root_key=r, coarse_tune=z["coarse"],
                            fine_tune=int(round(z["fine"] * 100 / 64.0)),
                            pan=max(-1.0, min(1.0, z["pan"] / 64.0)), volume=0.0))
            if not voices:
                log.append(f"{pt['name']}: no zone has a sample, skipped")
                continue
            preset = Preset(name=pt["name"][:16],
                            voices=[VoiceLayer(zones=voices[k]) for k in sorted(voices)])
            preset.source = source
            bank.presets.append(preset)
            n += 1
    return n
