"""Generate true-weight small caps for Lora and add smcp/c2sc + kerning.
Output family is renamed (OFL Reserved Font Name "Lora")."""
import copy, math, sys, unicodedata
from fontTools.ttLib import TTFont
from fontTools.ttLib.tables._g_l_y_f import Glyph, GlyphCoordinates, GlyphComponent
from fontTools.ttLib.tables import otTables as ot
from fontTools.otlLib import builder as otl

SRC, DST = sys.argv[1], sys.argv[2]
FAMILY = sys.argv[3] if len(sys.argv) > 3 else "Laurus"

CAP, SCH = 700, 530            # cap height, target small-cap height
UC_V, UC_H = 87, 40            # capital stems (vertical, horizontal), measured
TGT_V, TGT_H = 84, 39          # target small-cap stems (~lowercase weight)
EY = (TGT_H * CAP - UC_H * SCH) / (CAP - UC_H)   # vertical embolden
SY = (SCH - EY) / CAP
SX = SY * 1.05                 # small caps are proportionally a bit wider
EX = TGT_V - UC_V * SX
TRACK = 12                     # extra letterspacing per side
DROP = CAP - SCH               # how far accents above the letter move down
print(f"sx={SX:.3f} sy={SY:.3f} ex={EX:.1f} ey={EY:.1f}")

f = TTFont(SRC)
glyf, hmtx = f["glyf"], f["hmtx"]
cmap = f.getBestCmap()
order = f.getGlyphOrder()


# ---------- outline helpers -------------------------------------------------
def contours_of(name):
    g = glyf[name]
    coords, ends, flags = g.getCoordinates(glyf)
    out, s = [], 0
    for e in ends:
        out.append(([tuple(p) for p in coords[s:e + 1]], list(flags[s:e + 1])))
        s = e + 1
    return out


def signed_area(pts):
    return sum(pts[i - 1][0] * pts[i][1] - pts[i][0] * pts[i - 1][1] for i in range(len(pts))) / 2


def embolden(contours, xs, ys):
    """FreeType FT_Outline_EmboldenXY, float version. Grows outline by xs/ys."""
    xs, ys = xs / 2, ys / 2
    total = sum(signed_area(p) for p, _ in contours)
    tt = total < 0  # clockwise outer contours (TrueType orientation)
    res = []
    for pts, fl in contours:
        n = len(pts)
        new = []
        for i in range(n):
            p = pts[i]
            # previous / next distinct points
            j = (i - 1) % n
            while pts[j] == p and j != i: j = (j - 1) % n
            k = (i + 1) % n
            while pts[k] == p and k != i: k = (k + 1) % n
            ix, iy = p[0] - pts[j][0], p[1] - pts[j][1]
            ox, oy = pts[k][0] - p[0], pts[k][1] - p[1]
            li, lo = math.hypot(ix, iy), math.hypot(ox, oy)
            if li == 0 or lo == 0:
                new.append(p); continue
            ix, iy, ox, oy = ix / li, iy / li, ox / lo, oy / lo
            d = ix * ox + iy * oy
            sx_ = sy_ = 0.0
            if d > -0.9396:
                d += 1
                sx_, sy_ = iy + oy, ix + ox
                if tt: sx_ = -sx_
                else: sy_ = -sy_
                q = ox * iy - oy * ix
                if tt: q = -q
                l = min(li, lo)
                sx_ = sx_ * xs / d if xs * q <= l * d else sx_ * l / q
                sy_ = sy_ * ys / d if ys * q <= l * d else sy_ * l / q
            new.append((p[0] + sx_, p[1] + sy_))
        res.append((new, fl))
    return res


def tx(x):  # capital x -> small-cap x (before emboldening shift)
    return x * SX + EX / 2 + TRACK


def transform(contours):
    scaled = [([(x * SX, y * SY) for x, y in pts], fl) for pts, fl in contours]
    bold = embolden(scaled, EX, EY)
    return [([(x + EX / 2 + TRACK, y + EY / 2) for x, y in pts], fl) for pts, fl in bold]


def make_simple(contours):
    g = Glyph()
    g.numberOfContours = len(contours)
    pts, flags, ends = [], [], []
    for p, fl in contours:
        pts += [(round(x), round(y)) for x, y in p]
        flags += fl
        ends.append(len(pts) - 1)
    g.coordinates = GlyphCoordinates(pts)
    g.flags = bytearray(flags)
    g.endPtsOfContours = ends
    g.program = None
    from fontTools.ttLib.tables import ttProgram
    g.program = ttProgram.Program(); g.program.fromBytecode(b"")
    return g


def bbox(pts):
    xs = [p[0] for p in pts]; ys = [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def move_accent(pts):
    """Keep accent at full size; re-centre over the small cap."""
    x0, y0, x1, y1 = bbox(pts)
    cx = (x0 + x1) / 2
    dx = tx(cx) - cx
    dy = -DROP if y0 > SCH * 0.5 else 0   # marks below the baseline stay put
    return [(x + dx, y + dy) for x, y in pts], dx, dy


def adv(cap_name):
    return round(hmtx[cap_name][0] * SX + EX + 2 * TRACK)


# ---------- decide which glyphs to build ------------------------------------
pairs = []   # (lowercase glyph, capital glyph, sc name)
for u, lg in sorted(cmap.items()):
    ch = chr(u)
    if unicodedata.category(ch) != "Ll": continue
    up = ch.upper()
    if len(up) != 1 or ord(up) not in cmap: continue
    if lg == "dotlessi": continue           # mapped to i.sc below
    pairs.append((lg, cmap[ord(up)], lg + ".sc"))
cap_to_sc = {c: s for _, c, s in pairs}

new_glyphs = {}
built_simple = {}  # capital name -> transformed base contours (for reuse)


def base_letter(cap):
    u = next((k for k, v in cmap.items() if v == cap), None)
    if u is None: return None
    nfd = unicodedata.normalize("NFD", chr(u))
    if len(nfd) > 1 and ord(nfd[0]) in cmap:
        return cmap[ord(nfd[0])]
    return None


stats = {"plain": 0, "composite": 0, "split": 0, "fallback": 0}
# first pass: letters without accents
for lg, cap, sc in pairs:
    if base_letter(cap) is None or glyf[cap].isComposite() and False:
        g = glyf[cap]
        if g.isComposite():
            continue
        new_glyphs[sc] = make_simple(transform(contours_of(cap)))
        hmtxs = adv(cap)
        new_glyphs[sc].advance = hmtxs
        stats["plain"] += 1

# second pass: accented / composite letters
for lg, cap, sc in pairs:
    if sc in new_glyphs: continue
    g = glyf[cap]
    base = base_letter(cap)
    if g.isComposite():
        comps = g.components
        b = comps[0].glyphName
        b_sc = cap_to_sc.get(b)
        if b_sc and b_sc in new_glyphs and all(c.x == 0 and c.y == 0 for c in comps[:1]):
            ng = Glyph(); ng.numberOfContours = -1; ng.components = []
            c0 = GlyphComponent(); c0.glyphName = b_sc; c0.x = c0.y = 0; c0.flags = 0
            ng.components.append(c0)
            for c in comps[1:]:
                acc = [(x + c.x, y + c.y) for p, _ in contours_of(c.glyphName) for x, y in p]
                _, dx, dy = move_accent(acc)
                nc = GlyphComponent(); nc.glyphName = c.glyphName
                nc.x, nc.y, nc.flags = round(c.x + dx), round(c.y + dy), 0
                ng.components.append(nc)
            ng.advance = new_glyphs[b_sc].advance
            new_glyphs[sc] = ng; stats["composite"] += 1
            continue
    if base and not glyf[base].isComposite():
        full = contours_of(cap)
        bc = contours_of(base)
        remaining = list(full)
        ok = True
        for pts, fl in bc:
            hit = next((i for i, (p2, _) in enumerate(remaining) if p2 == pts), None)
            if hit is None: ok = False; break
            remaining.pop(hit)
        if ok and remaining:
            out = transform(bc)
            for pts, fl in remaining:
                moved, _, _ = move_accent(pts)
                out.append((moved, fl))
            ng = make_simple(out); ng.advance = adv(base)
            new_glyphs[sc] = ng; stats["split"] += 1
            continue
    # fallback: transform whole outline
    ng = make_simple(transform(contours_of(cap))); ng.advance = adv(cap)
    new_glyphs[sc] = ng; stats["fallback"] += 1
    print("fallback:", cap)

# German sharp s -> SS in small caps (as LaTeX does)
if "s.sc" in new_glyphs and 0xDF in cmap:
    ng = Glyph(); ng.numberOfContours = -1; ng.components = []
    w = new_glyphs["s.sc"].advance
    for x in (0, w):
        c = GlyphComponent(); c.glyphName = "s.sc"; c.x = x; c.y = 0; c.flags = 0
        ng.components.append(c)
    ng.advance = 2 * w
    new_glyphs[cmap[0xDF] + ".sc"] = ng
    pairs.append((cmap[0xDF], None, cmap[0xDF] + ".sc"))
print(stats, "total", len(new_glyphs))

# ---------- insert glyphs ---------------------------------------------------
for name in new_glyphs:
    order.append(name)
f.setGlyphOrder(order)
for name, g in new_glyphs.items():
    width = g.advance; del g.advance
    glyf[name] = g
    g.recalcBounds(glyf)
    hmtx[name] = (width, getattr(g, "xMin", 0))
if "post" in f and hasattr(f["post"], "extraNames"):
    pass  # post names are regenerated from glyph order on save

gdef = f["GDEF"].table
if gdef.GlyphClassDef:
    for name in new_glyphs:
        gdef.GlyphClassDef.classDefs[name] = 1

# ---------- GSUB: smcp + c2sc, placed FIRST so they run before liga/calt ----
smcp = {lg: sc for lg, cap, sc in pairs}
if "dotlessi" in order and "i.sc" in new_glyphs:
    smcp["dotlessi"] = "i.sc"
c2sc = {cap: sc for lg, cap, sc in pairs if cap}
c2sc = {k: v for k, v in c2sc.items() if k not in ("I",) or True}
# capital I-dot keeps a dot: use Idotaccent -> its own sc if built
gsub = f["GSUB"].table


def shift_lookup_refs(table, n):
    for fr in table.FeatureList.FeatureRecord:
        fr.Feature.LookupListIndex = [i + n for i in fr.Feature.LookupListIndex]
    for lk in table.LookupList.Lookup:
        for st in lk.SubTable:
            s = st.ExtSubTable if lk.LookupType == 7 else st
            for attr in ("SubstLookupRecord", "PosLookupRecord"):
                for rec in getattr(s, attr, None) or []:
                    rec.LookupListIndex += n
            for setattr_ in ("SubRuleSet", "SubClassSet", "ChainSubRuleSet", "ChainSubClassSet"):
                for rs in getattr(s, setattr_, None) or []:
                    if rs is None: continue
                    for r in (getattr(rs, "SubRule", None) or getattr(rs, "SubClassRule", None)
                              or getattr(rs, "ChainSubRule", None) or getattr(rs, "ChainSubClassRule", None) or []):
                        for rec in r.SubstLookupRecord:
                            rec.LookupListIndex += n


def add_feature(table, tag, lookup_indices):
    fr = ot.FeatureRecord(); fr.FeatureTag = tag
    fr.Feature = ot.Feature(); fr.Feature.FeatureParams = None
    fr.Feature.LookupListIndex = lookup_indices; fr.Feature.LookupCount = len(lookup_indices)
    table.FeatureList.FeatureRecord.append(fr)
    idx = len(table.FeatureList.FeatureRecord) - 1
    for sr in table.ScriptList.ScriptRecord:
        langs = [sr.Script.DefaultLangSys] + [l.LangSys for l in sr.Script.LangSysRecord]
        for ls in langs:
            if ls is not None:
                ls.FeatureIndex.append(idx); ls.FeatureCount = len(ls.FeatureIndex)


def sort_features(table):
    recs = table.FeatureList.FeatureRecord
    order_ = sorted(range(len(recs)), key=lambda i: recs[i].FeatureTag)
    remap = {old: new for new, old in enumerate(order_)}
    table.FeatureList.FeatureRecord = [recs[i] for i in order_]
    for sr in table.ScriptList.ScriptRecord:
        for ls in [sr.Script.DefaultLangSys] + [l.LangSys for l in sr.Script.LangSysRecord]:
            if ls is None: continue
            ls.FeatureIndex = sorted(remap[i] for i in ls.FeatureIndex)
            if ls.ReqFeatureIndex != 0xFFFF: ls.ReqFeatureIndex = remap[ls.ReqFeatureIndex]


shift_lookup_refs(gsub, 2)
gsub.LookupList.Lookup[0:0] = [otl.buildLookup([otl.buildSingleSubstSubtable(smcp)]),
                               otl.buildLookup([otl.buildSingleSubstSubtable(c2sc)])]
gsub.LookupList.LookupCount = len(gsub.LookupList.Lookup)
add_feature(gsub, "smcp", [0])
add_feature(gsub, "c2sc", [1])
sort_features(gsub)
gsub.FeatureList.FeatureCount = len(gsub.FeatureList.FeatureRecord)

# ---------- GPOS: kerning for small caps, derived from capital kerning -------
gpos = f["GPOS"].table
kern_lookups = sorted({i for fr in gpos.FeatureList.FeatureRecord if fr.FeatureTag == "kern"
                       for i in fr.Feature.LookupListIndex})


def scale_vr(vr, k):
    if vr is None: return None
    v = copy.deepcopy(vr)
    for a in ("XAdvance", "XPlacement"):
        if hasattr(v, a): setattr(v, a, round(getattr(v, a) * k))
    return v


def remap_pairpos(st, left_map, right_map, k):
    """Copy a PairPos subtable; left/right glyphs renamed via maps (None = keep)."""
    L = (lambda g: left_map.get(g)) if left_map is not None else (lambda g: g)
    R = (lambda g: right_map.get(g)) if right_map is not None else (lambda g: g)
    if st.Format == 1:
        pairs_ = {}
        for g1, ps in zip(st.Coverage.glyphs, st.PairSet):
            n1 = L(g1)
            if not n1: continue
            for pv in ps.PairValueRecord:
                n2 = R(pv.SecondGlyph)
                if n2:
                    pairs_[(n1, n2)] = (scale_vr(pv.Value1, k), scale_vr(getattr(pv, "Value2", None), k))
        if not pairs_: return None
        return otl.buildPairPosGlyphsSubtable(pairs_, f.getReverseGlyphMap(), st.ValueFormat1, st.ValueFormat2)
    new = copy.deepcopy(st)
    new.Coverage.glyphs = [L(g) for g in st.Coverage.glyphs if L(g)]
    if not new.Coverage.glyphs: return None
    new.ClassDef1.classDefs = {L(g): c for g, c in st.ClassDef1.classDefs.items() if L(g)}
    new.ClassDef2.classDefs = {R(g): c for g, c in st.ClassDef2.classDefs.items() if R(g)}
    for c1 in new.Class1Record:
        for j, c2 in enumerate(c1.Class2Record):
            if j == 0:  # class 0 = "everything else": no kerning
                c2.Value1 = scale_vr(c2.Value1, 0); c2.Value2 = scale_vr(getattr(c2, "Value2", None), 0)
            else:
                c2.Value1 = scale_vr(c2.Value1, k); c2.Value2 = scale_vr(getattr(c2, "Value2", None), k)
    new.Coverage.glyphs.sort(key=f.getGlyphID)
    return new


new_lookups = []
for mode, lm, rm, k in (("sc-sc", c2sc, c2sc, SX), ("CAP-sc", None, c2sc, (1 + SX) / 2)):
    subs = []
    for li in kern_lookups:
        lk = gpos.LookupList.Lookup[li]
        for st in lk.SubTable:
            s = st.ExtSubTable if lk.LookupType == 9 else st
            if lk.LookupType == 9 and s.LookupType != 2: continue
            if lk.LookupType not in (2, 9): continue
            ns = remap_pairpos(s, lm, rm, k)
            if ns is not None: subs.append(ns)
    if subs:
        new_lookups.append(otl.buildLookup(subs, flags=gpos.LookupList.Lookup[kern_lookups[0]].LookupFlag))
        print(mode, "kerning subtables:", len(subs))
base_i = len(gpos.LookupList.Lookup)
gpos.LookupList.Lookup += new_lookups
gpos.LookupList.LookupCount = len(gpos.LookupList.Lookup)
for fr in gpos.FeatureList.FeatureRecord:
    if fr.FeatureTag == "kern":
        fr.Feature.LookupListIndex += list(range(base_i, base_i + len(new_lookups)))
        fr.Feature.LookupCount = len(fr.Feature.LookupListIndex)

# ---------- naming (OFL: Reserved Font Name "Lora" must not be used) ---------
name = f["name"]
ps = FAMILY.replace(" ", "")
for rec in list(name.names):
    s = rec.toUnicode()
    if rec.nameID == 0:
        rec.string = s + " Small caps added; renamed " + FAMILY + " per OFL RFN."
    elif rec.nameID in (1, 16): rec.string = FAMILY
    elif rec.nameID == 3: rec.string = s.replace("Lora", ps) + ";smcp"
    elif rec.nameID == 4: rec.string = FAMILY + " Regular"
    elif rec.nameID == 6: rec.string = ps + "-Regular"
    elif rec.nameID == 5: rec.string = s + "; small caps derivative"
    elif rec.nameID not in (2, 13, 14, 17) and "Lora" in s and rec.nameID < 256:
        rec.string = s.replace("Lora", FAMILY)
f.save(DST)
print("saved", DST)
