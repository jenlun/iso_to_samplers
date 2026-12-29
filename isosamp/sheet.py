"""A printable PDF catalogue: one page (or more) per source CD with its cover,
where each category landed on the E-mu and Akai disk images, and every
original volume or bank with the programs it became.

Reads out/manifest.json (written by `build`) and the finished images."""
from __future__ import annotations

import html
import json
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from . import env  # noqa: F401
from .catalog import Disc, is_collection_source, set_name
from sfm2samp.sheet import CSS as BASE_CSS, load_art, to_pdf  # noqa: E402

e = html.escape


@dataclass
class Source:
    key: str                                   # volume or bank on the CD
    emu: list[tuple[int, int, int]] = field(default_factory=list)   # (bank slot, first, last preset)
    programs: list[str] = field(default_factory=list)               # Akai program names
    trimmed: set[str] = field(default_factory=set)                  # samplers it was trimmed for


@dataclass
class Group:
    name: str
    emu_banks: list[dict] = field(default_factory=list)   # manifest rows + slot/image
    akai_folders: set = field(default_factory=set)
    akai_programs: int = 0
    sources: dict[str, Source] = field(default_factory=dict)


@dataclass
class DiscPage:
    disc: Disc
    kind: str
    n_units: int
    groups: dict[str, Group] = field(default_factory=dict)
    emu_where: set = field(default_factory=set)    # (image, folder)
    akai_where: set = field(default_factory=set)   # (image, folder)
    art: str | None = None
    color: tuple[int, int, int] = (60, 60, 70)

    @property
    def n_programs(self) -> int:
        return sum(g.akai_programs for g in self.groups.values())

    @property
    def n_banks(self) -> int:
        return sum(len(g.emu_banks) for g in self.groups.values())


# ── where things are on the images ──────────────────────────────────────────

def emu_slots(img_dir: Path) -> dict[tuple[str, str], tuple[str, int]]:
    """(folder, bank) -> (image, bank number) as EOS will list them."""
    from vinsamlib.vfs.emu3 import Emu3Volume
    out = {}
    for img in sorted(img_dir.glob("*.hda")):
        v = Emu3Volume(str(img))
        for f in v.list():
            for i, b in enumerate(x for x in v.list(f) if x.kind.name == "BANK"):
                out[(f.name, b.name.strip())] = (img.stem.split("_")[0], b.ref.get("slot", i))
    return out


def akai_images(img_dir: Path) -> dict[str, str]:
    """top-level folder -> image."""
    from sfm2samp.akai.fatread import list_tree
    out = {}
    for img in sorted(img_dir.glob("*.hda")):
        for rel in list_tree(img):
            out.setdefault(rel.split("/")[0], img.stem.split("_")[0])
    return out


# ── collect ─────────────────────────────────────────────────────────────────

KIND = {"akai": "Akai S1000/S3000 CD", "e4b": "E-mu EOS CD", "eiii": "Emulator III CD",
        "akp": "Akai S5000/S6000 CD", "roland": "Roland S-700 CD",
        "exb": "Emulator X library", "floppy": "Akai floppies", "wave": "Single-cycle waveforms",
        "wavcd": "Sample CD (WAV)"}


def _kind(d: Disc, units: list) -> str:
    if not units:
        return ""
    if units[0].kind == "floppy" and units[0].ref[1].lower().endswith(".out"):
        return "Roland S-550 disks"
    if units[0].kind == "floppy" and d.path.suffix.lower() == ".iso":
        return "Roland S-550 CD"
    return KIND[units[0].kind]


def collect(out: Path, images: Path, discs: list[Disc]) -> list[DiscPage]:
    m = json.loads((out / "manifest.json").read_text())
    slots = emu_slots(images / "emu")
    akai_img = akai_images(images / "akai")
    emu_rows = defaultdict(list)
    for r in m.get("emu", []):
        emu_rows[r["disc"]].append(r)
    akai_rows = defaultdict(list)
    # Akai rows only count when their images are in this image folder
    for r in (m.get("akai", []) if (images / "akai").exists() else []):
        akai_rows[r["disc"]].append(r)

    pages = []
    for d in discs:
        if d.name not in emu_rows and d.name not in akai_rows:
            continue                      # not built yet
        units = d.scan()
        pg = DiscPage(d, _kind(d, units), len(units))
        # the image JSONs say which group each unit's bank went into; that
        # wins over a fresh scan, whose names could differ from the build's
        built = {src: r["group"] for r in emu_rows[d.name] for _n, src in r["presets_list"]}
        for g, us in d.groups().items():
            for u in us:
                gn = built.get(u.key, g)
                pg.groups.setdefault(gn, Group(gn, sources={})).sources[u.key] = Source(u.key)
        for r in emu_rows[d.name]:
            pg.groups.setdefault(r["group"], Group(r["group"], sources={}))
        for r in emu_rows[d.name]:
            g = pg.groups[r["group"]]
            img, slot = slots.get((r["folder"], r.get("file", r["bank"])), ("?", None))
            g.emu_banks.append({**r, "image": img, "slot": slot})
            pg.emu_where.add((img, r["folder"]))
            runs: dict[str, list[int]] = defaultdict(list)
            for i, (_name, src) in enumerate(r["presets_list"]):
                runs[src].append(i)
            for src, idx in runs.items():
                if src in g.sources:
                    g.sources[src].emu.append((slot, min(idx), max(idx)))
            for src in r.get("trimmed", []):
                if src in g.sources:
                    g.sources[src].trimmed.add("E6400")
        for r in akai_rows[d.name]:
            g = pg.groups.setdefault(r["group"], Group(r["group"]))
            g.akai_programs += 1
            top = r["folder"].split("/")[0]
            g.akai_folders.add("/".join(r["folder"].split("/")[1:]) or top)
            pg.akai_where.add((r.get("image") or akai_img.get(top, "?"), top))
            if r["source"] in g.sources:
                g.sources[r["source"]].programs.append(r["program"])
                if r.get("trimmed"):
                    g.sources[r["source"]].trimmed.add("S6000")
        # E-mu-only discs without Akai rows still list their preset names
        if not akai_rows[d.name]:
            for r in emu_rows[d.name]:
                for name, src in r["presets_list"]:
                    if src in pg.groups[r["group"]].sources:
                        pg.groups[r["group"]].sources[src].programs.append(name)
        if d.art and d.art.exists():
            pg.art, pg.color = load_art(d.art)
        pages.append(pg)
    return pages


# ── render ──────────────────────────────────────────────────────────────────

CSS = BASE_CSS + """
.tile .cap span.k { color: #999; }
a.tile, a.chip, a.back { color: inherit; text-decoration: none; display: block; }
a.chip { display: inline-block; color: #fff; }
a.back { flex: none; }
.grid { grid-template-columns: repeat(5, 1fr); }
.grp { margin: 3.2mm 0 1mm; break-inside: avoid; break-after: avoid; display: flex; gap: 3mm;
       align-items: baseline; border-bottom: .8pt solid currentColor; padding-bottom: .6mm; }
.grp h3 { margin: 0; font-size: 10.5pt; }
.grp .loc { margin-left: auto; font-size: 7pt; color: #555; text-align: right; }
.grp .loc b { font-family: "SF Mono", Menlo, monospace; color: #1c1c1f; }
td.src { width: 30mm; font-weight: 600; white-space: nowrap; }
td.src span { color: #999; font-weight: 400; margin-right: 1mm; }
td.emu { width: 21mm; white-space: nowrap; color: #444; }
td.progs { font-size: 7pt; color: #333; }
td.progs i { color: #aaa; font-style: normal; }
"""


def _rgb(c) -> str:
    return "rgb({},{},{})".format(*c)


def _abbrev(d: Disc) -> str:
    return "".join(w[0] for w in re.findall(r"[A-Za-z0-9]+", d.short))[:4].upper()


def _art(cls: str, pg: DiscPage) -> str:
    if pg.art:
        return f'<div class="{cls}" style="background-image:url({pg.art})"></div>'
    return f'<div class="{cls}" style="background:{_rgb(pg.color)}">{e(_abbrev(pg.disc))}</div>'


def _where(locs) -> str:
    return " + ".join(f"{img} › {folder}" for img, folder in sorted(locs)) or "—"


def _emu_cell(runs: list[tuple[int, int, int]]) -> str:
    parts = []
    for slot, a, b in runs:
        bank = "" if slot is None else f"{slot:03d} · "
        parts.append(f"{bank}{a:03d}" + (f"–{b:03d}" if b != a else ""))
    return "<br>".join(parts) or "—"


def _src_cell(key: str, is_akai: bool) -> str:
    head, _, tail = key.partition("/")
    if is_akai:
        return f"<span>{e(head)}</span>{e(tail.strip())}"
    return e(tail.strip() or key)


def render(pages: list[DiscPage], source: str) -> str:
    n_prog = sum(p.n_programs for p in pages)
    n_banks = sum(p.n_banks for p in pages)
    mb = sum(b["mb"] for p in pages for g in p.groups.values() for b in g.emu_banks)
    tiles = "".join(
        f'<a class="tile" href="#d{i}">{_art("img", p)}<div class="cap"><b>{e(p.disc.name)}</b>'
        f'<span>{e(p.kind)}</span><span>{p.n_banks} E-mu banks · {p.n_programs} Akai programs</span>'
        f'</div></a>' for i, p in enumerate(pages))
    anchor = {id(p): i for i, p in enumerate(pages)}

    def diskmap(title: str, attr: str) -> str:
        disks: dict[str, list[DiscPage]] = defaultdict(list)
        for p in pages:
            for img, _ in getattr(p, attr):
                disks[img].append(p)
        rows = [f"<div><h2>{title}</h2>"]
        for img in sorted(disks, key=lambda s: int(re.sub(r"\D", "", s) or 0)):
            chips = "".join(f'<a class="chip" href="#d{anchor[id(p)]}" style="background:{_rgb(p.color)}">'
                            f'{e(p.disc.name)}</a>' for p in disks[img])
            rows.append(f'<div class="disk"><div class="hd">{e(img)}_ISO.hda <span>· '
                        f'{len(disks[img])} discs</span></div><div class="chips">{chips}</div></div>')
        return "".join(rows) + "</div>"

    cover = f"""
<section class="page cover" id="top">
  <h1>{e(set_name(source))} on hardware</h1>
  <div class="sub">{e(set_name(source))} reorganised for the E-mu E6400 Ultra and the Akai S6000 ·
    generated {date.today():%Y-%m-%d}</div>
  <div class="stats"><div><b>{len(pages)}</b>{"collections" if is_collection_source(source) else "CDs"}</div><div><b>{n_banks}</b>E-mu banks</div>
    <div><b>{n_prog:,}</b>Akai programs</div><div><b>{mb / 1024:.1f} GB</b>of samples</div></div>
  <div class="grid">{tiles}</div>
</section>
<section class="page">
  <div class="disks">{diskmap("E-mu E6400 Ultra · EMU-fs disks", "emu_where")}
    {diskmap("Akai S6000 · FAT16 disks", "akai_where")}</div>
  <div class="help">
    <h2>Reading the pages</h2>
    <p>Each CD has its own pages. Its sounds are grouped by category, and each category is one
       <b>E-mu bank</b> (several when it is large, e.g. <i>Violins 1</i>, <i>Violins 2</i>) and one
       <b>Akai folder</b>. The line above each category says where to find both.</p>
    <p><b>Source</b> is the volume (Akai CDs, with its partition letter) or bank (E-mu CDs) on the
       original CD, so the CD's own booklet still applies.</p>
    <p><b>E-mu</b> is <span class="mono">bank · presets</span>: the bank number in the CD's folder on the
       E-mu disk, then the preset numbers that volume became inside it.</p>
    <p><b>Programs</b> are the names on the S6000, in the category's folder; they are also the E-mu
       preset names. A name that appears twice in a folder gets <span class="mono">_2</span> on the Akai.</p>
    <p>Disk images go on the ZuluSCSI card as <span class="mono">HD&lt;ID&gt;_512.hda</span>; the names here
       are the files in <span class="mono">{e(set_name(source))}/emu</span> and <span class="mono">{e(set_name(source))}/akai</span>.</p>
  </div>
</section>"""

    out = []
    for i, p in enumerate(pages):
        is_akai = p.kind.startswith("Akai S")
        body = []
        for g in p.groups.values():
            if len(g.emu_banks) > 3:      # a CD whose banks were kept one for one
                nums = sorted(b["slot"] for b in g.emu_banks if b["slot"] is not None)
                banks = (f'{len(g.emu_banks)} banks' + (f' <b>{nums[0]:03d}–{nums[-1]:03d}</b>' if nums else "")
                         + f', one per source ({sum(b["mb"] for b in g.emu_banks):.0f} MB)')
            else:
                banks = " + ".join(
                    f'<b>{"" if b["slot"] is None else f"{b["slot"]:03d} "}{e(b["bank"])}</b> '
                    f'({b["presets"]} presets, {b["mb"]:.0f} MB)' for b in g.emu_banks) or "—"
            if len(g.akai_folders) > 1:
                akai = f'one per source, named after it ({g.akai_programs} programs)'
            elif g.akai_folders:
                akai = f'<b>{e(next(iter(g.akai_folders)))}</b> ({g.akai_programs} programs)'
            else:
                akai = "—"
            body.append(f'<div class="grp" style="color:{_rgb(p.color)}"><h3>{e(g.name)}</h3>'
                        f'<div class="loc">E-mu bank {banks}<br>Akai folder {akai}</div></div>')
            rows = []
            for s in g.sources.values():
                progs = " <i>·</i> ".join(e(n) for n in s.programs) or "—"
                if s.trimmed:
                    progs += f' <i>(fewer velocity layers, mono or a lower rate on the {" and ".join(sorted(s.trimmed))}, to fit its RAM)</i>'

                rows.append(f'<tr><td class="src">{_src_cell(s.key, is_akai)}</td>'
                            f'<td class="emu mono">{_emu_cell(s.emu)}</td>'
                            f'<td class="progs">{progs}</td></tr>')
            body.append('<table><thead><tr><th>Source</th><th>E-mu</th><th>Programs</th></tr></thead>'
                        f'<tbody>{"".join(rows)}</tbody></table>')
        out.append(f"""
<section class="page" id="d{i}">
  <div class="head" style="background:{_rgb(p.color)}">
    <a class="back" href="#top" title="Back to all CDs">{_art("art", p)}</a>
    <div class="txt"><h1>{e(p.disc.name)}</h1>
      <div class="meta">{e(p.kind)} · {p.n_units} {"volumes" if is_akai else "patches" if p.kind == KIND["roland"] else "volumes" if p.kind == "Roland S-550 CD" else "presets" if p.kind.startswith("Emulator X") or p.kind == KIND["wavcd"] else "disks" if p.kind in ("Akai floppies", "Roland S-550 disks") else "banks"} ·
        {len(p.groups)} categories · {e(p.disc.iso)}</div>
      <div class="where"><div>E-mu disk › folder<b>{e(_where(p.emu_where))}</b></div>
        <div>Akai disk › folder<b>{e(_where(p.akai_where))}</b></div></div></div>
  </div>
  {"".join(body)}
</section>""")

    return (f'<!doctype html><html><head><meta charset="utf-8"><title>{e(set_name(source))} on hardware</title>'
            f'<style>{CSS}</style></head><body>{cover}{"".join(out)}</body></html>')


def write_sheet(out: Path, images: Path, discs: list[Disc], dest: Path, source: str) -> Path:
    html_path = dest.with_suffix(".html")
    pages = collect(out, images, discs)
    if pages and pages[0].kind == KIND["wave"]:
        from .wavesheet import render as render_waves
        text = render_waves(pages, source)
    else:
        text = render(pages, source)
    html_path.write_text(text, encoding="utf-8")
    to_pdf(html_path, dest)
    return dest
