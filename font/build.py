#!/usr/bin/env python3
# START_MODULE_CONTRACT
# PURPOSE: Compile the optional Humanizer Volna proofreading face from a pinned OFL source.
# SCOPE: Offline build or read-only comparison of the three distributable files in site/font/.
# DEPENDS: fontTools, Brotli; source/GolosText[wght].ttf, source/OFL.txt, phrases.json.
# LINKS: M-VOLNA; R-VOLNA; V-VOLNA.
# END_MODULE_CONTRACT
# START_MODULE_MAP
# read_phrases: validate the bounded, literal vocabulary before generating feature syntax.
# decorate: add one unencoded alternate per glyph and a reusable wave per advance width.
# mirror_positioning: preserve kerning and combining marks when contextual forms are used.
# feature: compile boundaries and whole phrases without ligatures or changes to Unicode.
# build / main: name, license and serialize the two formats; --check never writes.
# END_MODULE_MAP
from __future__ import annotations

import argparse
import copy
import hashlib
import io
import json
import re
from pathlib import Path

from fontTools.colorLib.builder import buildCOLR, buildCPAL
from fontTools.feaLib.builder import addOpenTypeFeaturesFromString
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont
from fontTools.ttLib.tables.otBase import USE_HARFBUZZ_REPACKER
from fontTools.varLib.instancer import instantiateVariableFont


HERE = Path(__file__).resolve().parent
SITE = HERE.parent / "site" / "font"
SOURCE = HERE / "source" / "GolosText[wght].ttf"
SOURCE_SHA = "7beaf350d662e9304e61f0781d90ff340ed013c04b2e56607a160db444be2a4c"
LICENSE_SHA = "270e8bfc5b8f26a2ca1433cf4d65d6d93771d2131715a57460702c0df4057c06"
FAMILY = "Humanizer Volna"
STEM = "HumanizerVolna"
SUFFIX = ".volna"
SPACES = " \u00a0\u202f"


def read_phrases() -> list[str]:
    groups = json.loads((HERE / "phrases.json").read_text(encoding="utf-8"))
    phrases = [phrase for group in groups.values() for phrase in group]
    if not phrases or len({p.replace("ё", "е") for p in phrases}) != len(phrases):
        raise ValueError("Empty or duplicate font vocabulary")
    for phrase in phrases:
        if not re.fullmatch(r"[а-яё]+(?:,? [а-яё]+)+\??", phrase) or len(phrase) > 31:
            raise ValueError(f"Expected a short multiword phrase: {phrase!r}")
    # e.g. test «это не просто» before the shorter «это не про» and its right guard.
    return sorted(phrases, key=lambda phrase: (-len(phrase), phrase))


# START_BLOCK_OUTLINES
def wave(width: int):
    """Complete cycles join at the same phase. Units below are for the pinned 1000 UPM master."""
    pen = TTGlyphPen(None)
    halves = 2 * max(1, round(width / 350))

    def point(step, y):
        return round(width * step / halves), y

    for y, reverse in ((-266, False), (-322, True)):
        if reverse:
            pen.lineTo(point(halves, y))
        else:
            pen.moveTo(point(0, y))
        for i in (reversed(range(halves)) if reverse else range(halves)):
            control = point(i + .5, y + (66 if i % 2 else -66))
            pen.qCurveTo(control, point(i if reverse else i + 1, y))
    pen.closePath()
    return pen.glyph()


def decorate(font, glyphs):
    glyf, metrics = font["glyf"], font["hmtx"]
    layers, aliases = {}, {}
    for base in sorted(glyphs):
        width, bearing = metrics[base]
        line = f"wave{width}"
        if line not in glyf:
            glyf[line] = wave(width)
            metrics[line] = (width, 0)
        alt = aliases[base] = base + SUFFIX
        # A real composite works without color. Do not reference empty outlines
        # (Firefox warns about these); a space gets just the wave.
        layers[alt] = []
        pen = TTGlyphPen(glyf)
        if glyf[base].numberOfContours:
            layers[alt].append((base, 0xFFFF))  # the editor's foreground color
            pen.addComponent(base, (1, 0, 0, 1, 0, 0))
        layers[alt].append((line, 0))
        pen.addComponent(line, (1, 0, 0, 1, 0, 0))
        glyf[alt] = pen.glyph()
        metrics[alt] = (width, min(0, bearing))
    font.setGlyphOrder(list(glyf.glyphOrder))  # refresh IDs before compiling GSUB
    font["COLR"] = buildCOLR(layers, version=0)
    font["CPAL"] = buildCPAL([[(222 / 255, 35 / 255, 67 / 255, 1)]])
    font["hhea"].descent = font["OS/2"].sTypoDescender = -390
    font["OS/2"].usWinDescent = 390
    return aliases
# END_BLOCK_OUTLINES


# START_BLOCK_LAYOUT
def mirror_positioning(font, aliases):
    """Extend only the positioning formats used by this source, in glyph ID order."""
    def extend_classes(definition):
        classes = definition.classDefs
        classes.update({alt: classes[g] for g, alt in aliases.items() if g in classes})

    def extend_rows(coverage, records=None):
        extra = [(aliases[g], i) for i, g in enumerate(coverage.glyphs) if g in aliases]
        extra.sort(key=lambda pair: font.getGlyphID(pair[0]))
        for glyph, index in extra:
            coverage.glyphs.append(glyph)
            if records is not None:
                records.append(records[index])

    extend_classes(font["GDEF"].table.GlyphClassDef)
    for lookup in font["GPOS"].table.LookupList.Lookup:
        for sub in lookup.SubTable:
            kind = (lookup.LookupType, sub.Format)
            if kind == (2, 1):  # individual kerning pairs, both positions
                for pairs in sub.PairSet:
                    extra = []
                    for record in pairs.PairValueRecord:
                        if record.SecondGlyph in aliases:
                            new = copy.copy(record)
                            new.SecondGlyph = aliases[record.SecondGlyph]
                            extra.append(new)
                    pairs.PairValueRecord.extend(sorted(extra, key=lambda r: font.getGlyphID(r.SecondGlyph)))
                extend_rows(sub.Coverage, sub.PairSet)
            elif kind == (2, 2):  # class kerning
                extend_classes(sub.ClassDef1)
                extend_classes(sub.ClassDef2)
                extend_rows(sub.Coverage)
            elif kind == (4, 1):  # mark to base, including stress accents
                extend_rows(sub.BaseCoverage, sub.BaseArray.BaseRecord)
            elif kind != (6, 1):  # mark to mark needs no new base glyphs
                raise ValueError(f"Unexpected positioning lookup: {kind}")


def feature(font, phrases):
    cmap = font.getBestCmap()
    groups = {}
    for char in sorted(set("".join(phrases))):
        choices = SPACES if char == " " else "еёЕЁ" if char == "ё" else char + char.upper()
        groups[char] = sorted({cmap[ord(c)] for c in choices})
    aliases = decorate(font, set().union(*groups.values()))
    mirror_positioning(font, aliases)
    word = {g for cp, g in cmap.items() if chr(cp).isalnum() or chr(cp) == "_"}
    word.update(alt for g, alt in aliases.items() if g in word)
    starts = {name for p in phrases for name in groups[p[0]]}
    rules = ["languagesystem DFLT dflt; languagesystem cyrl dflt; languagesystem latn dflt;",
             "@word = [" + " ".join(sorted(word)) + "];",
             "@start = [" + " ".join(sorted(starts)) + "];"]
    for char, glyphs in groups.items():
        rules.append(f"@u{ord(char)} = [{' '.join(glyphs)}];")
    rules += ["lookup Draw { sub [" + " ".join(aliases) + "] by [" + " ".join(aliases.values()) + "]; } Draw;",
              "feature calt {", "lookupflag IgnoreMarks;", "ignore sub @word @start';"]
    for phrase in phrases:
        sequence = [f"@u{ord(c)}'" for c in phrase]
        rules.append("ignore sub " + " ".join(sequence) + " @word;")
        rules.append("sub " + " ".join(s + " lookup Draw" for s in sequence) + ";")
    rules.append("} calt;")
    addOpenTypeFeaturesFromString(font, "\n".join(rules), tables={"GSUB"})
    font["OS/2"].usMaxContext = 1 + max(map(len, phrases))
# END_BLOCK_LAYOUT


def name_font(font, license_text):
    names = font["name"]
    # Do not retain the original family, vendor or variable-instance identifiers.
    names.names = []
    entries = {0: license_text.partition("\n\n")[0], 1: FAMILY, 2: "Regular",
               3: "1.000;NONE;" + STEM + "-Regular", 4: FAMILY + " Regular",
               5: "Version 1.000", 6: STEM + "-Regular",
               10: "Russian proofreading alternates based on Golos Text 2.005 Regular.",
               11: "https://github.com/Vladimir-Human/humanizer-ru",
               13: license_text, 14: "https://openfontlicense.org/"}
    for key, value in entries.items():
        names.setName(value, key, 3, 1, 0x409)
    font["head"].fontRevision = 1.0
    font["OS/2"].achVendID = "NONE"


# START_CONTRACT: build
# PURPOSE: Produce deterministic static outlines and identical layout rules in TTF and WOFF2.
# INPUTS: the checked-in source, its OFL notice and the short Russian phrases.
# OUTPUTS: named byte strings. SIDE_EFFECTS: no writes, network or use of installed faces.
# END_CONTRACT: build
def build() -> dict[str, bytes]:
    source = SOURCE.read_bytes()
    license_text = (SOURCE.parent / "OFL.txt").read_text(encoding="utf-8")
    if (hashlib.sha256(source).hexdigest() != SOURCE_SHA or
            hashlib.sha256(license_text.encode()).hexdigest() != LICENSE_SHA):
        raise ValueError("Unexpected master or OFL notice")
    license_text = license_text.replace("\n", "\nCopyright 2026 The humanizer-ru contributors (modifications)\n", 1)
    font = TTFont(io.BytesIO(source), recalcTimestamp=False)
    instantiateVariableFont(font, {"wght": 400}, inplace=True, static=True)
    # Installing the optional shaping tests otherwise changes GSUB/GPOS byte order.
    font.cfg[USE_HARFBUZZ_REPACKER] = False
    for tag in ("STAT", "vhea", "vmtx", "GSUB"):
        del font[tag]
    name_font(font, license_text)
    feature(font, read_phrases())
    ttf = io.BytesIO()
    font.save(ttf)
    web = TTFont(io.BytesIO(ttf.getvalue()), recalcTimestamp=False)
    web.cfg[USE_HARFBUZZ_REPACKER] = False
    web.flavor = "woff2"
    woff = io.BytesIO()
    web.save(woff)
    return {STEM + ".ttf": ttf.getvalue(), STEM + ".woff2": woff.getvalue(),
            "OFL.txt": license_text.encode()}


def main():
    parser = argparse.ArgumentParser(description="Build Humanizer Volna offline")
    parser.add_argument("--check", action="store_true", help="compare all files without writing")
    args = parser.parse_args()
    files = build()
    if args.check:
        changed = [name for name, data in files.items()
                   if not (SITE / name).is_file() or (SITE / name).read_bytes() != data]
        if changed:
            raise SystemExit("Rebuild required: " + ", ".join(changed))
    else:
        SITE.mkdir(parents=True, exist_ok=True)
        for name, data in files.items():
            (SITE / name).write_bytes(data)
    print(f"{len(read_phrases())} phrases; " + ", ".join(f"{k}: {len(v)} B" for k, v in files.items()))


if __name__ == "__main__":
    main()
