"""Akai S6000 output: <disc>/<group>/ folders of .AKP programs and their WAVs.

Every preset of the common model becomes a program. Each of its voices'
zones are grouped by key range into keygroups of up to four velocity zones,
carrying the voice's amp envelope and filter; the sample's root and loop go
in the WAV's smpl chunk. A program with more than 99 keygroups is split.

Sample names are unique across the whole Akai output, so programs from
different folders can sit in memory together."""
from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

import numpy as np

from . import env  # noqa: F401
from .extract import units_bank
from .plan import AkaiFolder, path_name
from models.common import LoopType  # noqa: E402
from processors.loop_renderer import bake_alternating_loop  # noqa: E402
from sfm2samp.akai.akp import (MAX_KEYGROUPS, MIN_KEY, PLAY_LOOP_IN_REL,  # noqa: E402
                               PLAY_LOOP_UNTIL_REL, PLAY_NO_LOOP, AkpKeygroup,
                               AkpProgram, AkpZone, hz_to_cutoff, seconds_to_env,
                               write_akp)
from sfm2samp.wav import write_wav  # noqa: E402

SAMPLE_NAME = 20         # AKP zone sample-name field
FILTER_OFF_HZ = 18000.0
# One step of the AKP 0..100 cutoff (hz_to_cutoff: log2(20 kHz) over 100 steps),
# in cents. The filter envelope depth is taken as cutoff steps at full level:
# an estimate, ConvertWithMoss leaves the depth's own scale undocumented.
CENTS_PER_CUTOFF = 1200 * np.log2(20000.0) / 100


def _filter_mode(filter_type: int) -> int:
    """Model filter type (MPC enum) -> AKP filter mode: 2-pole/4-pole LP, BP, HP."""
    if 6 <= filter_type <= 10:
        return 7 if filter_type >= 7 else 6
    if 11 <= filter_type <= 14:
        return 3 if filter_type == 11 else 4
    return 1 if filter_type >= 3 and filter_type <= 5 else 0

_PLAY = {LoopType.NO_LOOP: PLAY_NO_LOOP, LoopType.FORWARD: PLAY_LOOP_IN_REL,
         LoopType.ALTERNATING: PLAY_LOOP_IN_REL, LoopType.FORWARD_REL: PLAY_LOOP_UNTIL_REL}


def _clean(s: str) -> str:
    s = re.sub(r'[\\/:*?"<>|]', "-", s.encode("ascii", "replace").decode())
    return re.sub(r"\s+", " ", s).strip(" .") or "UNNAMED"


class Names:
    """Hands out names that are unique in a scope (case-insensitively)."""

    def __init__(self, limit: int):
        self.limit, self.taken = limit, set()

    def get(self, want: str) -> str:
        base = _clean(want)[:self.limit]
        name, n = base, 2
        while name.upper() in self.taken:
            suf = f"_{n}"
            name = base[:self.limit - len(suf)].rstrip() + suf
            n += 1
        self.taken.add(name.upper())
        return name


class Wavs:
    """The WAVs of one folder. A sample is written once at the root most of its
    zones use; a zone that would need more than MAX_SHIFT semitones from it
    gets its own copy rooted at that zone (rare: drum maps that spread one hit
    over several octaves)."""
    MAX_SHIFT = 36

    def __init__(self, dest: Path, bank, names: Names):
        self.dest, self.names = dest, names
        self.samples = {s.name: s for s in bank.samples}
        votes: dict[str, Counter] = {}
        for p in bank.presets:
            for v in p.voices:
                for z in v.zones:
                    votes.setdefault(z.sample_name, Counter())[z.root_key] += 1
        # E-mu banks keep the real root in each zone (the sample's own is often
        # a default 60), so the zones decide.
        self.root = {n: votes[n].most_common(1)[0][0] for n in votes if n in self.samples}
        self.written: dict[tuple[str, int], str] = {}

    def get(self, sample: str, zone_root: int, shift: int) -> tuple[str, int]:
        """(WAV name, its root) to play `sample` for a zone rooted at `zone_root`."""
        root = self.root[sample]
        if abs(root - zone_root + shift) > self.MAX_SHIFT:
            root = zone_root
        key = (sample, root)
        if key not in self.written:
            label = sample if root == self.root[sample] else f"{sample[:15]} {root}"
            name = self.names.get(label)
            _write_wav(self.samples[sample], self.dest / f"{name}.WAV", root)
            self.written[key] = name
        return self.written[key], root


def _keygroups(preset, wavs: Wavs, log: list[str]) -> list[AkpKeygroup]:
    """Zones grouped by key range, up to four per keygroup. Voices that share
    an envelope and filter share keygroups too, so a stereo pair or a stack of
    velocity layers held in separate voices lands in one keygroup."""
    groups: dict[tuple, list] = {}
    for v in preset.voices:
        env = v.amp_env
        cutoff, mode, fenv = 100, 0, (0, 50, 100, 15, 0)
        if v.filter_type and (v.filter_cutoff < FILTER_OFF_HZ or v.filter_type >= 6
                              or v.filter_env_cents):
            cutoff = hz_to_cutoff(v.filter_cutoff)
            mode = _filter_mode(v.filter_type)
            if v.filter_env_cents:
                fe = v.filter_env
                fenv = (seconds_to_env(fe.attack), seconds_to_env(fe.decay),
                        int(round(100 * max(0.0, min(1.0, fe.sustain)))),
                        seconds_to_env(fe.release),
                        int(round(max(-100, min(100, v.filter_env_cents / CENTS_PER_CUTOFF)))))
        res = int(round(12 * max(0.0, min(1.0, v.filter_resonance))))
        sig = (seconds_to_env(env.attack), seconds_to_env(env.decay),
               int(round(100 * max(0.0, min(1.0, env.sustain)))), seconds_to_env(env.release),
               cutoff, res, mode, fenv)
        for z in v.zones:
            if z.sample_name not in wavs.samples:
                continue
            if z.hi_key < MIN_KEY:
                log.append(f"{preset.name}: zone {z.lo_key}-{z.hi_key} below key {MIN_KEY} dropped")
                continue
            groups.setdefault((max(MIN_KEY, z.lo_key), z.hi_key, sig), []).append(z)
    kgs = []
    for (lo, hi, sig), zs in sorted(groups.items(), key=lambda kv: kv[0][:2]):
        attack, decay, sustain, release, cutoff, res, mode, fenv = sig
        zs.sort(key=lambda z: (z.lo_vel, z.hi_vel))
        for i in range(0, len(zs), 4):
            azs = []
            for z in zs[i:i + 4]:
                shift = z.coarse_tune + z.transpose
                wav, root = wavs.get(z.sample_name, z.root_key, shift)
                # The WAV plays at pitch on its smpl root; move that to the zone's root.
                cents = 100 * (root - z.root_key + shift) + z.fine_tune
                semi = int(round(cents / 100))
                azs.append(AkpZone(
                    sample=wav, lovel=z.lo_vel, hivel=z.hi_vel,
                    semi=semi, fine=max(-50, min(50, int(round(cents - 100 * semi)))),
                    pan=int(round(50 * max(-1.0, min(1.0, z.pan)))),
                    level=int(round(max(-100, min(100, z.volume)))),
                    playback=_PLAY[wavs.samples[z.sample_name].loop_type]))
            kgs.append(AkpKeygroup(
                lokey=lo, hikey=hi, zones=azs, attack=attack, decay=decay, sustain=sustain,
                release=release, cutoff=cutoff, resonance=res, filter_mode=mode,
                fenv_attack=fenv[0], fenv_decay=fenv[1], fenv_sustain=fenv[2],
                fenv_release=fenv[3], fenv_depth=fenv[4]))
    return kgs


def _write_wav(s, path: Path, root: int) -> None:
    if s.loop_type == LoopType.ALTERNATING:
        s = bake_alternating_loop(s)
    if s.bit_depth != 16:
        raise ValueError(f"{s.name}: {s.bit_depth}-bit sample")
    pcm = np.frombuffer(s.data, dtype="<i2").reshape(-1, s.channels)
    loop = None
    if s.loop_type != LoopType.NO_LOOP and s.loop_end > s.loop_start:
        loop = (s.loop_start, min(s.loop_end + 1, len(pcm)))
    write_wav(path, pcm, s.sample_rate, root, loop)


def write_folder(f: AkaiFolder, out_root: Path, sample_names: Names, gen: int,
                 log: list[str]) -> list[dict]:
    dest = out_root.joinpath(*f.path)
    dest.mkdir(parents=True, exist_ok=True)
    bank = units_bank(f.disc, f.units, f.path[-1], log)
    wavs = Wavs(dest, bank, sample_names)
    progs = Names(20)
    rows = []
    for p in bank.presets:
        kgs = _keygroups(p, wavs, log)
        if not kgs:
            log.append(f"{p.name}: no playable keygroups, skipped")
            continue
        parts = [kgs[i:i + MAX_KEYGROUPS] for i in range(0, len(kgs), MAX_KEYGROUPS)]
        for i, part in enumerate(parts, 1):
            name = progs.get(p.name if len(parts) == 1 else f"{p.name[:17]} {i}")
            (dest / f"{name}.AKP").write_bytes(write_akp(AkpProgram(keygroups=part), gen))
            rows.append({"disc": f.disc.name, "group": f.group,
                         "folder": "/".join(f.path), "program": name, "keygroups": len(part),
                         "zones": sum(len(k.zones) for k in part),
                         "source": getattr(p, "source", ""),
                         "trimmed": getattr(p, "trimmed", False)})
    return rows
