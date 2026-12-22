"""The catalogue of a single-cycle waveform set (isosamp/akwf.py): every
waveform drawn, with its E-mu bank and preset number and its Akai program.

  cover      a tile per category, drawn with its first waveform, coloured by
             its starting patch
  guide      where the set is on the disks, the keyboard zones, the patches
  pages      the categories in bank order, a card per waveform"""
from __future__ import annotations

import html
from datetime import date
from pathlib import Path

from .akwf import PROFILES, PROFILE_TEXT, profile, thumbnail, zones
from .catalog import set_name
from .sheet import BASE_CSS, DiscPage

e = html.escape

COLOR = {"synth": (52, 86, 196), "pluck": (201, 82, 18), "bass": (95, 61, 196),
         "pad": (12, 132, 104), "organ": (178, 34, 90), "wind": (46, 125, 60)}

CSS = BASE_CSS + """
a { color: inherit; text-decoration: none; }
.cats { display: grid; grid-template-columns: repeat(8, 1fr); gap: 1.8mm; }
.cat { border-radius: 1.6mm; overflow: hidden; background: #f2f2f4; break-inside: avoid; display: block; }
.cat svg { display: block; width: 100%; height: 13mm; }
.cat .cap { padding: .8mm 1.2mm 1mm; }
.cat .cap b { display: block; font-size: 7pt; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.cat .cap span { display: block; color: #666; font-size: 5.8pt; white-space: nowrap; }
.legend { display: flex; gap: 3mm; flex-wrap: wrap; margin: 3mm 0 0; font-size: 7pt; color: #444; }
.legend i { display: inline-block; width: 2.6mm; height: 2.6mm; border-radius: .6mm; margin-right: 1mm;
            vertical-align: -.4mm; }
.guide h2 { font-size: 11pt; margin: 5mm 0 2mm; }
.guide p { margin: 0 0 1.6mm; color: #333; max-width: 175mm; }
.guide table { font-size: 7.4pt; margin-bottom: 2mm; }
.guide th { text-align: left; font-size: 6.6pt; text-transform: uppercase; letter-spacing: .4pt;
            color: #777; font-weight: 600; border-bottom: .6pt solid #ccc; padding: .8mm 1.4mm; }
.guide td { padding: .9mm 1.4mm; border-bottom: .4pt solid #e4e4e8; vertical-align: top; }
.guide td.sw { width: 3mm; }
.guide td.sw i { display: inline-block; width: 2.6mm; height: 2.6mm; border-radius: .6mm; }
.where2 { display: grid; grid-template-columns: 1fr 1fr; gap: 6mm; }
.where2 div { background: #f2f2f4; border-radius: 1.6mm; padding: 2.4mm 3mm; }
.where2 b { display: block; font-family: "SF Mono", Menlo, monospace; font-size: 9pt; margin: .6mm 0; }
.kbd { display: flex; height: 9mm; margin: 2mm 0 1mm; border-radius: 1mm; overflow: hidden; }
.kbd div { color: #fff; font-size: 6pt; display: flex; flex-direction: column; justify-content: center;
           padding: 0 1mm; border-right: .6pt solid #fff; overflow: hidden; white-space: nowrap; }
.sec { break-inside: avoid; break-after: avoid; display: flex; align-items: center; gap: 3mm; color: #fff;
       border-radius: 1.6mm; padding: 1.6mm 3mm; margin: 3mm 0 1.6mm; }
.sec svg { width: 22mm; height: 8mm; flex: none; }
.sec h3 { margin: 0; font-size: 11pt; }
.sec .p { font-size: 6.8pt; opacity: .9; }
.sec .loc { margin-left: auto; text-align: right; font-size: 6.6pt; opacity: .9; }
.sec .loc b { font-family: "SF Mono", Menlo, monospace; font-size: 7.6pt; opacity: 1; }
.waves { display: grid; grid-template-columns: repeat(8, 1fr); gap: 1.2mm; }
.w { border: .5pt solid #e0e0e4; border-radius: 1mm; padding: .6mm .8mm .7mm; break-inside: avoid; }
.w svg { display: block; width: 100%; height: 9mm; }
.w .n { display: flex; justify-content: space-between; gap: 1mm; font-size: 6pt; line-height: 1.2; }
.w .n b { font-family: "SF Mono", Menlo, monospace; font-weight: 600; }
.w .n span { color: #555; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
"""


def _rgb(c) -> str:
    return "rgb({},{},{})".format(*c)


def _svg(lines: list[str], stroke: str, w: int = 120, h: int = 40, axis: str | None = None,
         width: float = 1.4) -> str:
    out = [f'<svg viewBox="0 0 {w} {h}" preserveAspectRatio="none">']
    if axis:
        out.append(f'<line x1="0" y1="{h / 2}" x2="{w}" y2="{h / 2}" stroke="{axis}" stroke-width=".6"/>')
    for i, pts in enumerate(lines):
        op = "1" if i == 0 else ".5"
        out.append(f'<polyline points="{pts}" fill="none" stroke="{stroke}" stroke-opacity="{op}" '
                   f'stroke-width="{width}" stroke-linejoin="round" vector-effect="non-scaling-stroke"/>')
    return "".join(out) + "</svg>"


def _note(k: int) -> str:
    return ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"][k % 12] + str(k // 12 - 1)


def _fmt_s(s: float) -> str:
    return f"{s * 1000:.0f} ms" if s < 1 else f"{s:.1f} s"


def render(pages: list[DiscPage], source: str) -> str:
    cats, n_waves, n_banks = [], 0, 0
    for pg in pages:
        refs = {u.key: u.ref for u in pg.disc.units}
        for g in pg.groups.values():
            srcs = list(g.sources.values())
            if not srcs:
                continue
            folder = refs[srcs[0].key][2]
            cats.append((pg, g, profile(folder), refs))
            n_waves += len(srcs)
            n_banks += len(g.emu_banks)
    n_prog = sum(g.akai_programs for _p, g, _f, _r in cats)
    disc_pg = pages[0]

    def path_of(refs, key) -> Path:
        path, rel, _folder = refs[key]
        return Path(path) / rel

    # cover
    tiles = []
    for i, (pg, g, prof, refs) in enumerate(cats):
        first = next(iter(g.sources.values()))
        line = _svg(thumbnail(path_of(refs, first.key)), "#fff", width=1.6)
        slots = sorted(b["slot"] for b in g.emu_banks if b["slot"] is not None)
        bank = f"bank {slots[0]:03d}" + (f"–{slots[-1]:03d}" if len(slots) > 1 else "") if slots else ""
        tiles.append(f'<a class="cat" href="#c{i}"><div style="background:{_rgb(COLOR[prof])}">{line}</div>'
                     f'<div class="cap"><b>{e(g.name)}</b><span>{len(g.sources)} waves · {bank}</span></div></a>')
    legend = "".join(f'<span><i style="background:{_rgb(COLOR[k])}"></i>{e(PROFILE_TEXT[k].split(":")[0])}</span>'
                     for k in PROFILES)
    title = f"{set_name(source)} on hardware"
    cover = f"""
<section class="page cover" id="top">
  <h1>{e(title)}</h1>
  <div class="sub">{e(disc_pg.disc.name)}: single-cycle waveforms as playable presets for the E-mu E6400 Ultra
    and the Akai S6000 · generated {date.today():%Y-%m-%d}<br>
    Waveforms by Kristoffer Ekstrand / Adventure Kid (adventurekid.se), released under CC0</div>
  <div class="stats"><div><b>{len(cats)}</b>categories</div><div><b>{n_waves:,}</b>waveforms</div>
    <div><b>{n_banks}</b>E-mu banks</div><div><b>{n_prog:,}</b>Akai programs</div></div>
  <div class="cats">{"".join(tiles)}</div>
  <div class="legend">Starting patch: {legend}</div>
</section>"""

    # guide
    emu_where = " + ".join(f"{img} › {folder}" for img, folder in sorted(disc_pg.emu_where)) or "—"
    akai_where = " + ".join(f"{img} › {folder}" for img, folder in sorted(disc_pg.akai_where)) or "—"
    zl = zones()
    kbd = []
    shades = [(60, 60, 70), (80, 80, 92), (100, 100, 114), (120, 120, 136), (140, 140, 158),
              (160, 160, 178), (178, 178, 196), (196, 196, 212)]
    for j, (lo, hi, root) in enumerate(zl):
        kbd.append(f'<div style="flex:{hi - lo + 1};background:{_rgb(shades[j % len(shades)])}">'
                   f'<b>{_note(lo)}–{_note(hi)}</b>{"all harmonics" if j == 0 else f"root {_note(root)}"}</div>')
    prow = []
    for k, p in PROFILES.items():
        a, f = p["amp"], p["fenv"]
        prow.append(
            f'<tr><td class="sw"><i style="background:{_rgb(COLOR[k])}"></i></td>'
            f'<td><b>{e(PROFILE_TEXT[k].split(":")[0])}</b><br>{e(PROFILE_TEXT[k].split(": ", 1)[1])}</td>'
            f'<td>{_fmt_s(a[0])} / {_fmt_s(a[1])} / {a[2] * 100:.0f}% / {_fmt_s(a[3])}</td>'
            f'<td>{p["cutoff"]:,} Hz, res {p["res"] * 100:.0f}%</td>'
            f'<td>{"—" if not p["depth"] else f"{_fmt_s(f[0])} / {_fmt_s(f[1])} / {f[2] * 100:.0f}% / {_fmt_s(f[3])}, +{p["depth"] / 1200:.1f} oct"}</td>'
            f'<td>{"—" if not p["vel"] else f"+{p["vel"] / 1200:.1f} oct"}</td>'
            f'<td>{p["key"]:.1f}</td>'
            f'<td>{p["vib"]} ct{", half without the wheel" if p.get("auto") else ""}</td></tr>')
    used = sorted({prof for _p, _g, prof, _r in cats}, key=list(PROFILES).index)
    by_prof = {k: ", ".join(g.name for _p, g, prof, _r in cats if prof == k) for k in used}
    guide = f"""
<section class="page guide">
  <h2>Where it is</h2>
  <div class="where2"><div>E-mu E6400 Ultra · disk › folder<b>{e(emu_where)}</b>
      One bank per category (two for the largest), in the order of these pages. Each waveform is
      one preset.</div>
    <div>Akai S6000 · disk › folder<b>{e(akai_where)}</b>
      A folder per category, one program per waveform, named as on the E-mu.</div></div>

  <h2>Across the keyboard</h2>
  <p>A single cycle played over the whole keyboard turns harsh and metallic at the top, as its upper
     harmonics pass what the sampler can reproduce and fold back down. So each preset plays the
     waveform from eight copies, one per octave. Each copy keeps only the harmonics that still fit at
     the top of its octave, and no copy is played more than an octave above its own pitch. The bottom
     of the keyboard gets the waveform exactly as drawn. The waveform's character stays the same all
     the way up; only harmonics you could not hear cleanly anyway are taken out.</p>
  <div class="kbd">{"".join(kbd)}</div>

  <h2>The starting patches</h2>
  <p>Every preset gets a patch to start from, chosen by its category: a 4-pole low-pass filter with
     its own envelope, an amp envelope and vibrato on the mod wheel. Envelopes are attack / decay /
     sustain / release. The S6000 gets the envelopes and the filter. Velocity and key tracking of
     the filter and the vibrato are on the E6400 only.</p>
  <table><thead><tr><th></th><th>Patch</th><th>Amp envelope</th><th>Filter</th><th>Filter envelope</th>
    <th>Velocity → filter</th><th>Key → filter</th><th>Vibrato (wheel)</th></tr></thead>
    <tbody>{"".join(prow)}</tbody></table>
  <table><tbody>{"".join(f'<tr><td class="sw"><i style="background:{_rgb(COLOR[k])}"></i></td><td><b>{e(PROFILE_TEXT[k].split(":")[0])}</b></td><td>{e(v)}</td></tr>' for k, v in by_prof.items())}</tbody></table>

  <h2>Reading the pages</h2>
  <p>Each waveform's card shows one cycle (two lines for a stereo waveform: left, and right fainter).
     Under it is <span class="mono">bank·preset</span> on the E-mu, then the preset name, which is
     also the program name on the S6000.</p>
</section>"""

    # categories
    body = []
    for i, (pg, g, prof, refs) in enumerate(cats):
        col = _rgb(COLOR[prof])
        first = next(iter(g.sources.values()))
        banks = " + ".join(f'{"" if b["slot"] is None else f"{b["slot"]:03d} "}{e(b["bank"])}'
                           for b in g.emu_banks) or "—"
        akai = next(iter(g.akai_folders), "—")
        body.append(
            f'<div class="sec" id="c{i}" style="background:{col}"><a href="#top">'
            f'{_svg(thumbnail(path_of(refs, first.key)), "#fff", width=1.6)}</a>'
            f'<div><h3>{e(g.name)}</h3><div class="p">{len(g.sources)} waveforms · '
            f'{e(PROFILE_TEXT[prof])}</div></div>'
            f'<div class="loc">E-mu bank <b>{banks}</b><br>Akai folder <b>{e(akai)}</b></div></div>')
        cards = []
        for s in g.sources.values():
            num = "—"
            if s.emu:
                slot, a, _b = s.emu[0]
                num = f"{'' if slot is None else f'{slot:03d}·'}{a:03d}"
            name = s.programs[0] if s.programs else s.key.rsplit("/", 1)[-1]
            cards.append(f'<div class="w">{_svg(thumbnail(path_of(refs, s.key)), col, axis="#e4e4e8")}'
                         f'<div class="n"><b>{num}</b><span>{e(name)}</span></div></div>')
        body.append(f'<div class="waves">{"".join(cards)}</div>')

    return (f'<!doctype html><html><head><meta charset="utf-8"><title>{e(title)}</title>'
            f'<style>{CSS}</style></head><body>{cover}{guide}'
            f'<section class="page">{"".join(body)}</section></body></html>')
