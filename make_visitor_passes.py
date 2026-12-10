#!/usr/bin/env python3
"""
Farming in Odisha 2.0 - build all passes into ONE PDF (one pass per page).

Every page uses the approved design artwork (assets/pass-template.png) and only
the personal details are drawn on top: category, name, organisation, QR code,
pass code and "Pass x of y".

SETUP (once):
    pip install reportlab qrcode pillow numpy

RUN (pick one):
    # A) straight from your Google Sheet through the Apps Script
    python make_startup_passes.py --pin "YOUR_DESK_PIN"

    # B) from a CSV downloaded from the Registrations tab
    python make_startup_passes.py --csv Registrations.csv

OPTIONS:
    --category Startup      which category to print (Guest / Visitor / Startup)
    --out startup-passes.pdf
    --assets ./assets       folder holding pass-template.png and fonts/
    --url https://script.google.com/macros/s/XXXX/exec
                            only needed if config.js is not next to this script

Folder layout expected next to this script:
    make_startup_passes.py
    assets/pass-template.png
    assets/fonts/Poppins-Bold.ttf, Poppins-Medium.ttf, Poppins-Regular.ttf
"""
import argparse
import colorsys
import csv
import json
import os
import re
import sys
import urllib.parse
import urllib.request

try:
    import numpy as np
    import qrcode
    from PIL import Image
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen import canvas as rl_canvas
except ImportError:
    sys.exit("Missing libraries. Run:  pip install reportlab qrcode pillow numpy")

# The design is laid out on a 1024 x 1536 px grid. All coordinates below use
# that grid (y measured from the TOP, like an image); the page is half that size.
PX_W, PX_H = 1024, 1536
SCALE = 0.5
PAGE_W, PAGE_H = PX_W * SCALE, PX_H * SCALE
CX = PX_W / 2

HERE = os.path.dirname(os.path.abspath(__file__))
CAT_COLOR = {"Guest": "#2e2a7a", "Visitor": "#0b6b2e", "Startup": "#ea7a00"}
INK = "#031f08"        # name colour
GREY = "#4b4b4b"       # organisation / note colour
PILL = "#0e3f13"       # pass-code pill
LIME = "#a5d30d"       # QR corner brackets
SEP = "#1f8a2a"        # small green separators
QR_INK = "#0a3d12"


# ----------------------------------------------------------------- data loading
def clean(v):
    return str(v or "").strip().lstrip("'").strip()


def passes_from_rows(rows, category):
    """rows: dicts with Registration ID, Category, Organisation, Visitor 1, Visitor 2"""
    out = []
    for r in rows:
        rid = clean(r.get("Registration ID"))
        cat = clean(r.get("Category")) or "Visitor"
        if not rid or cat.lower() != category.lower():
            continue
        names = [clean(r.get("Visitor 1")), clean(r.get("Visitor 2"))]
        names = [n for n in names if n]
        for i, name in enumerate(names, 1):
            out.append({"code": f"{rid.upper()}-{i}", "n": i, "of": len(names),
                        "name": name, "category": cat.title() if cat.islower() else cat,
                        "org": clean(r.get("Organisation"))})
    return out


def from_csv(path, category):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return passes_from_rows(list(csv.DictReader(f)), category)


def read_config_url():
    p = os.path.join(HERE, "config.js")
    if os.path.exists(p):
        m = re.search(r"REG_URL\s*:\s*['\"]([^'\"]+)['\"]", open(p, encoding="utf-8").read())
        if m:
            return m.group(1)
    return ""


def from_server(url, pin, category):
    q = urllib.parse.urlencode({"action": "passes", "pin": pin, "category": category})
    full = url + ("&" if "?" in url else "?") + q
    with urllib.request.urlopen(full, timeout=60) as r:
        d = json.loads(r.read().decode("utf-8"))
    if not d.get("ok"):
        err = d.get("error", "unknown error")
        hint = {"bad_pin": "Wrong desk PIN.",
                "not_configured": "DESK_PIN is not set in the Apps Script properties."}.get(err, "")
        if err == "invalid_code":
            hint = "The Apps Script does not have the 'passes' addition yet. Add apps-script-addition.gs and deploy a New version."
        sys.exit(f"Server said: {err}. {hint} {d.get('message', '')}")
    return passes_from_rows(d.get("items", []), category)


# ----------------------------------------------------------------- helpers
def hexc(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


def text_w(s, font, size):
    return pdfmetrics.stringWidth(s, font, size)


def fit(s, font, size, max_w, min_size=18):
    while size > min_size and text_w(s, font, size) > max_w:
        size -= 0.5
    return size


def wrap(text, font, size, max_w, max_lines):
    words, lines, cur = text.split(), [], ""
    for w in words:
        t = f"{cur} {w}".strip()
        if text_w(t, font, size) <= max_w or not cur:
            cur = t
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        l = lines[-1]
        while l and text_w(l + "…", font, size) > max_w:
            l = l[:-1]
        lines[-1] = l + "…"
    return lines


class Art:
    """Loads the template artwork and fonts once."""

    def __init__(self, assets):
        self.assets = assets
        tpl = os.path.join(assets, "pass-template.png")
        if not os.path.exists(tpl):
            sys.exit(f"Template not found: {tpl}\nPut pass-template.png inside the assets folder (or use --assets).")
        self.template = Image.open(tpl).convert("RGB")
        if self.template.size != (PX_W, PX_H):
            self.template = self.template.resize((PX_W, PX_H), Image.LANCZOS)
        self._cache = {}

        fdir = os.path.join(assets, "fonts")
        self.f_bold = self._font("PassBold", os.path.join(fdir, "Poppins-Bold.ttf"), "Helvetica-Bold")
        self.f_med = self._font("PassMed", os.path.join(fdir, "Poppins-Medium.ttf"), "Helvetica")
        self.f_reg = self._font("PassReg", os.path.join(fdir, "Poppins-Regular.ttf"), "Helvetica")
        if self.f_bold == "Helvetica-Bold":
            print("Note: Poppins fonts not found in assets/fonts - using Helvetica instead.")

    @staticmethod
    def _font(name, path, fallback):
        if os.path.exists(path):
            try:
                pdfmetrics.registerFont(TTFont(name, path))
                return name
            except Exception:
                pass
        return fallback

    def background(self, category):
        """Startup uses the artwork untouched. Guest / Visitor get the orange
        swoosh recoloured and the badge re-labelled by draw_category_badge()."""
        if category == "Startup":
            key = "Startup"
        else:
            key = category
        if key in self._cache:
            return self._cache[key]
        img = self.template
        if category != "Startup":
            img = recolour_orange(img, CAT_COLOR.get(category, "#0b6b2e"))
        self._cache[key] = ImageReader(img)
        return self._cache[key]


def recolour_orange(img, target_hex):
    """Shift orange pixels in the badge band to the category colour."""
    top, bottom = 600, 790
    arr = np.array(img).astype(np.float32) / 255.0
    band = arr[top:bottom]
    r, g, b = band[..., 0], band[..., 1], band[..., 2]
    mx, mn = band.max(-1), band.min(-1)
    sat = np.where(mx > 0, (mx - mn) / np.maximum(mx, 1e-6), 0)
    # orange-ish: red dominant, green mid, blue low, saturated
    mask = (r > g) & (g > b) & (sat > 0.55) & (r > 0.6)
    th, ts, tv = colorsys.rgb_to_hsv(*hexc(target_hex))
    out = band.copy()
    idx = np.argwhere(mask)
    for y, x in idx:
        h, s, v = colorsys.rgb_to_hsv(r[y, x], g[y, x], b[y, x])
        out[y, x] = colorsys.hsv_to_rgb(th, min(1.0, s * ts / 0.9 + 0.0), v * (0.55 + 0.45 * tv) if tv < 0.6 else v)
    arr[top:bottom] = out
    return Image.fromarray((arr * 255).clip(0, 255).astype("uint8"))


# ----------------------------------------------------------------- drawing
def draw_category_badge(c, art, category):
    """Startup badge is already part of the artwork. For other categories the
    badge interior is repainted with the category colour and label."""
    if category == "Startup":
        return
    col = CAT_COLOR.get(category, "#0b6b2e")
    c.saveState()
    x0, x1, y0, y1 = 292, 733, 626, 714
    c.setFillColorRGB(*hexc(col))
    c.setStrokeColorRGB(1, 1, 1)
    c.setLineWidth(3)
    c.roundRect(x0, PX_H - y1, x1 - x0, y1 - y0, 44, stroke=1, fill=1)
    label = category.upper()
    size = 64
    sp = 3
    tw = text_w(label, art.f_bold, size) + sp * (len(label) - 1)
    c.setFillColorRGB(1, 1, 1)
    t = c.beginText(CX - tw / 2, PX_H - 690)
    t.setFont(art.f_bold, size)
    t.setCharSpace(sp)
    t.textOut(label)
    t.setCharSpace(0)
    c.drawText(t)
    c.restoreState()


def draw_qr_frame(c):
    """White card + lime corner brackets, like the design."""
    bx0, bx1, by0, by1 = 314, 705, 868, 1200
    c.saveState()
    c.setFillColorRGB(1, 1, 1)
    c.setFillAlpha(0.92)
    c.roundRect(bx0, PX_H - by1, bx1 - bx0, by1 - by0, 34, stroke=0, fill=1)
    c.restoreState()

    arm = 62
    c.saveState()
    c.setStrokeColorRGB(*hexc(LIME))
    c.setLineWidth(7)
    c.setLineCap(1)
    for (cx0, cy0) in [(bx0, by0), (bx1 - arm, by0), (bx0, by1 - arm), (bx1 - arm, by1 - arm)]:
        p = c.beginPath()
        p.rect(cx0 - 6, PX_H - (cy0 + arm) - 6, arm + 12, arm + 12)
        c.saveState()
        c.clipPath(p, stroke=0, fill=0)
        c.roundRect(bx0 + 3, PX_H - by1 + 3, bx1 - bx0 - 6, by1 - by0 - 6, 32, stroke=1, fill=0)
        c.restoreState()
    c.restoreState()


def draw_qr(c, data):
    q = 300
    qx, qy = (bx_center() - q / 2), 884  # top-left in design px
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=0, box_size=1)
    qr.add_data(data)
    qr.make(fit=True)
    m = qr.get_matrix()
    n = len(m)
    cell = q / n
    c.setFillColorRGB(*hexc(QR_INK))
    for r in range(n):
        for k in range(n):
            if m[r][k]:
                # slight overlap avoids hairline gaps between modules
                c.rect(qx + k * cell - 0.15, PX_H - (qy + (r + 1) * cell) - 0.15, cell + 0.3, cell + 0.3, stroke=0, fill=1)


def bx_center():
    return (314 + 705) / 2


def draw_note(c, art, p):
    """'Pass 2 of 2 | Valid for this person only | Show at the desk' with green separators."""
    parts = []
    if p["of"] > 1:
        parts.append(f"Pass {p['n']} of {p['of']}")
    parts += ["Valid for this person only", "Show at the desk"]
    size = 27
    gap = 30
    sep_w = 3
    total = lambda s: sum(text_w(t, art.f_reg, s) for t in parts) + (len(parts) - 1) * (gap * 2 + sep_w)
    while size > 14 and total(size) > PX_W - 80:
        size -= 0.5
    x = CX - total(size) / 2
    base = 1317
    c.setFont(art.f_reg, size)
    for i, t in enumerate(parts):
        c.setFillColorRGB(*hexc(GREY))
        c.drawString(x, PX_H - base, t)
        x += text_w(t, art.f_reg, size)
        if i < len(parts) - 1:
            x += gap
            c.setFillColorRGB(*hexc(SEP))
            c.rect(x, PX_H - (base + 8), sep_w, 32, stroke=0, fill=1)
            x += sep_w + gap


def draw_pass(c, p, art):
    c.saveState()
    c.scale(SCALE, SCALE)

    # 1) artwork
    c.drawImage(art.background(p["category"]), 0, 0, PX_W, PX_H)
    draw_category_badge(c, art, p["category"])

    # 2) name (1 line at full size, otherwise up to 2 smaller lines) + organisation
    name_font = art.f_bold
    max_w = 800
    c.setFillColorRGB(*hexc(INK))
    if text_w(p["name"], name_font, 64) <= max_w or len(p["name"].split()) < 2:
        lines = [p["name"]]
        size = fit(p["name"], name_font, 64, max_w)
        name_base, gap, org_y, org_size_max = 792, 0, 840, 38
    else:
        size = 52
        lines = wrap(p["name"], name_font, size, max_w, 3)
        while len(lines) > 2 or (len(lines) == 2 and max(text_w(l, name_font, size) for l in lines) > max_w):
            size -= 2
            lines = wrap(p["name"], name_font, size, max_w, 3)
            if size <= 36:
                lines = wrap(p["name"], name_font, size, max_w, 2)
                break
        if len(lines) == 1:
            size = fit(lines[0], name_font, 64, max_w)
            name_base, gap, org_y, org_size_max = 792, 0, 840, 38
        else:
            name_base, gap, org_y, org_size_max = 752, 56, 850, 32
    c.setFont(name_font, size)
    for i, line in enumerate(lines):
        c.drawCentredString(CX, PX_H - (name_base + i * gap), line)

    org = clean(p.get("org", ""))
    if org:
        org_line = wrap(org, art.f_med, org_size_max, 760, 1)[0]
        osize = fit(org_line, art.f_med, org_size_max, 760)
        c.setFillColorRGB(*hexc(GREY))
        c.setFont(art.f_med, osize)
        c.drawCentredString(CX, PX_H - org_y, org_line)

    # 3) QR
    draw_qr_frame(c)
    draw_qr(c, p["code"])

    # 4) code pill
    px0, px1, py0, py1 = 208, 815, 1222, 1278
    c.setFillColorRGB(*hexc(PILL))
    c.roundRect(px0, PX_H - py1, px1 - px0, py1 - py0, (py1 - py0) / 2, stroke=0, fill=1)
    csize = fit(p["code"], art.f_bold, 42, (px1 - px0) - 60)
    c.setFillColorRGB(1, 1, 1)
    c.setFont(art.f_bold, csize)
    c.drawCentredString(CX, PX_H - (1250 + csize * 0.34), p["code"])

    # 5) note line
    draw_note(c, art, p)
    c.restoreState()


# ----------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description="All passes of one category in a single PDF (one pass per page).")
    ap.add_argument("--csv", help="CSV exported from the Registrations tab")
    ap.add_argument("--pin", default=os.environ.get("DESK_PIN", ""), help="desk PIN (or set env DESK_PIN)")
    ap.add_argument("--url", default="", help="Apps Script web app URL (default: read from config.js)")
    ap.add_argument("--category", default="Visitor")
    ap.add_argument("--out", default="")
    ap.add_argument("--assets", default=os.path.join(HERE, "assets"))
    a = ap.parse_args()

    if a.csv:
        items = from_csv(a.csv, a.category)
    else:
        url = a.url or read_config_url()
        if not url:
            sys.exit("No source. Use --csv Registrations.csv  or  --pin YOUR_PIN (with config.js next to this script).")
        if not a.pin:
            sys.exit("Desk PIN missing. Use --pin YOUR_PIN")
        items = from_server(url, a.pin, a.category)

    if not items:
        sys.exit(f"No '{a.category}' registrations found.")
    items.sort(key=lambda i: (i.get("org", "").lower(), i["name"].lower(), i["code"]))

    out = a.out or f"{a.category.lower()}-passes.pdf"
    art = Art(a.assets)
    c = rl_canvas.Canvas(out, pagesize=(PAGE_W, PAGE_H))
    c.setTitle(f"Farming in Odisha 2.0 - {a.category} passes")
    for p in items:
        draw_pass(c, p, art)
        c.showPage()
    c.save()
    print(f"Done: {len(items)} {a.category} passes -> {out}")


if __name__ == "__main__":
    main()