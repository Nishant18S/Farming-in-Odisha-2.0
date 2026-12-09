#!/usr/bin/env python3
"""
Farming in Odisha 2.0 - build all Startup passes into ONE PDF (one pass per page).

SETUP (once):
    pip install reportlab qrcode pillow

RUN (pick one):
    # A) straight from your Google Sheet through the Apps Script (needs the small
    #    "passes" addition in apps-script-addition.gs, deployed as a new version)
    python make_startup_passes.py --pin "YOUR_DESK_PIN"

    # B) from a CSV downloaded from the Registrations tab
    #    (Google Sheet -> File -> Download -> Comma-separated values)
    python make_startup_passes.py --csv Registrations.csv

OPTIONS:
    --category Startup      which category to print (Guest / Visitor / Startup)
    --out startup-passes.pdf
    --assets ./assets       folder with the website assets (logos, hero image, Anton font)
    --url https://script.google.com/macros/s/XXXX/exec
                            only needed if config.js is not next to this script

Put this file in the same folder as index.html (so config.js and assets/ are found)
and the passes will use the same artwork as the website.
Every visitor gets their own page (a registration with 2 visitors makes 2 pages).
"""
import argparse
import csv
import json
import os
import re
import sys
import urllib.parse
import urllib.request

try:
    import qrcode
    from PIL import Image
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen import canvas as rl_canvas
except ImportError:
    sys.exit("Missing libraries. Run:  pip install reportlab qrcode pillow")

W, H = 600, 1100  # page size in points (same proportions as the website pass)
HERE = os.path.dirname(os.path.abspath(__file__))
CAT_COLOR = {"Guest": "#2e2a7a", "Visitor": "#0b6b2e", "Startup": "#ea7a00"}
G, GD, NAVY, LG = "#0b6b2e", "#0b4d24", "#2e2a7a", "#a6cf5a"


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
    return d.get("items", [])


# ----------------------------------------------------------------- drawing helpers
def hexc(c, h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


class Art:
    def __init__(self, assets):
        self.assets = assets
        self.photo = self._img("brochure-cover-hero.jpg")
        self.maruti = self._img("maruti-media-logo.png")
        self.uccil = self._img("uccil-logo.png")
        self.title_font = "Helvetica-Bold"
        ttf = os.path.join(assets, "fonts", "Anton-Regular.ttf")
        if os.path.exists(ttf):
            pdfmetrics.registerFont(TTFont("PassTitle", ttf))
            self.title_font = "PassTitle"
        self._photo_crop = None

    def _img(self, name):
        p = os.path.join(self.assets, name)
        try:
            return Image.open(p).convert("RGB") if name.endswith(".jpg") else Image.open(p).convert("RGBA")
        except Exception:
            return None

    def photo_band(self, ph):
        if self._photo_crop is None and self.photo:
            im = self.photo
            sh = im.width * ph / W
            sy = min(im.height - sh, im.height * 0.6)
            self._photo_crop = im.crop((0, int(sy), im.width, int(sy + sh)))
        return self._photo_crop


def text_w(c, s, font, size):
    return pdfmetrics.stringWidth(s, font, size)


def fit(c, s, font, size, max_w):
    while size > 9 and text_w(c, s, font, size) > max_w:
        size -= 0.5
    return size


def wrap(c, text, font, size, max_w, max_lines):
    words, lines, cur = text.split(), [], ""
    for w in words:
        t = f"{cur} {w}".strip()
        if text_w(c, t, font, size) <= max_w or not cur:
            cur = t
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        l = lines[-1]
        while l and text_w(c, l + "…", font, size) > max_w:
            l = l[:-1]
        lines[-1] = l + "…"
    return lines


def gradient_rect(c, x, y, w, h, c_bottom, c_top):
    """Vertical gradient inside a rectangle (PDF coords, y = bottom edge)."""
    c.saveState()
    p = c.beginPath(); p.rect(x, y, w, h); c.clipPath(p, stroke=0, fill=0)
    try:
        c.linearGradient(0, y, 0, y + h, (hexc(c, c_bottom), hexc(c, c_top)), extend=False)
    except Exception:
        c.setFillColorRGB(*hexc(c, c_top)); c.rect(x, y, w, h, stroke=0, fill=1)
    c.restoreState()


def draw_logo(c, img, x, ytop, h, max_w):
    """Draw image with top at ytop (web coordinates, y down). Returns drawn width."""
    if img is None:
        return 0
    w = min(max_w, img.width * h / img.height)
    hh = w * img.height / img.width
    c.drawImage(ImageReader(img), x, H - (ytop + (h - hh) / 2) - hh, w, hh, mask="auto")
    return w


def draw_pass(c, p, art):
    Y = lambda y: H - y  # web (y down) -> PDF (y up)
    col = CAT_COLOR.get(p["category"], G)
    CX = W / 2

    # page clip: rounded card
    c.saveState()
    path = c.beginPath()
    path.roundRect(0, 0, W, H, 26)
    c.clipPath(path, stroke=0, fill=0)
    c.setFillColorRGB(1, 1, 1)
    c.rect(0, 0, W, H, stroke=0, fill=1)

    # header wash
    gradient_rect(c, 0, Y(300), W, 300, "#d3e9a9", "#f4f9e4")

    def strip(ytop, h, x1a, x1b):
        c.setFillColorRGB(*hexc(c, LG)); c.rect(0, Y(ytop + h), W, h, stroke=0, fill=1)
        c.setFillColorRGB(*hexc(c, GD))
        pth = c.beginPath(); pth.moveTo(x1a, Y(ytop)); pth.lineTo(W, Y(ytop)); pth.lineTo(W, Y(ytop + h)); pth.lineTo(x1b, Y(ytop + h)); pth.close()
        c.drawPath(pth, stroke=0, fill=1)

    strip(0, 22, 330, 310)

    # title
    tf = art.title_font
    t1 = text_w(c, "Farming in Odisha", tf, 54)
    t2 = text_w(c, "/2.0", tf, 30)
    tx = CX - (t1 + 8 + t2) / 2
    c.setFillColorRGB(*hexc(c, G)); c.setFont(tf, 54); c.drawString(tx, Y(92), "Farming in Odisha")
    c.setFillColorRGB(*hexc(c, GD)); c.setFont(tf, 30); c.drawString(tx + t1 + 8, Y(92), "/2.0")
    c.setFillColorRGB(*hexc(c, GD)); c.setFont("Times-Italic", 21)
    c.drawCentredString(CX, Y(124), "-  a birds' eyeview")

    y = 124 + 34
    c.setFillColorRGB(*hexc(c, NAVY))
    s = "WORKSHOPS / SEMINARS FOR AGRICULTURE & AGRI ENTREPRENEURS"
    c.setFont("Helvetica-Bold", fit(c, s, "Helvetica-Bold", 15, W - 48))
    c.drawCentredString(CX, Y(y), s)

    # date line: 11th & 12th December 2026 | Bhubaneswar, Odisha
    y += 30
    seg = [("11", "b"), ("th", "s"), (" & 12", "b"), ("th", "s"), (" December 2026 ", "b"), ("|", "r"), (" Bhubaneswar, Odisha", "b")]
    fnt = lambda k: ("Helvetica-Bold", 11) if k == "s" else ("Helvetica-Bold", 19)
    dw = sum(text_w(c, t, *fnt(k)) for t, k in seg)
    dx = CX - dw / 2
    for t, k in seg:
        f, sz = fnt(k)
        c.setFont(f, sz)
        c.setFillColorRGB(*(hexc(c, "#d61f26") if k == "r" else (0.07, 0.07, 0.07)))
        c.drawString(dx, Y(y - 8 if k == "s" else y), t)
        dx += text_w(c, t, f, sz)

    # organisers row
    ly = y + 18
    mw = min(130, art.maruti.width * 44 / art.maruti.height) if art.maruti else 100
    uw0 = min(60, art.uccil.width * 48 / art.uccil.height) if art.uccil else 54
    c.setFont("Helvetica-Bold", 13)
    full = "The Utkal Chamber of Commerce & Industry Ltd."
    aw = min(text_w(c, full, "Helvetica-Bold", 13), W - 48 - mw - uw0 - 24)
    lx = CX - (mw + 12 + uw0 + 12 + aw) / 2
    if not draw_logo(c, art.maruti, lx, ly, 44, 130):
        c.setFillColorRGB(*hexc(c, "#f39200")); c.setFont("Helvetica-Bold", 22); c.drawString(lx, Y(ly + 28), "MARUTI")
        c.setFillColorRGB(*hexc(c, "#7b2d8b")); c.setFont("Helvetica-Bold", 11); c.drawString(lx + 60, Y(ly + 42), "MEDIA")
    lx += mw + 12
    if not draw_logo(c, art.uccil, lx, ly - 2, 48, 60):
        c.setFillColorRGB(*hexc(c, "#c62828")); c.setFont("Helvetica-Bold", 16); c.drawString(lx, Y(ly + 30), "UCCIL")
    lx += uw0 + 12
    c.setFillColorRGB(*hexc(c, NAVY)); c.setFont("Helvetica-Bold", 12); c.drawString(lx, Y(ly + 18), "In Association with")
    c.setFont("Helvetica-Bold", fit(c, full, "Helvetica-Bold", 13, aw)); c.drawString(lx, Y(ly + 36), full)

    # divider
    dy = 300
    strip(dy, 12, 250, 232)

    # photo band
    py, ph = dy + 12, 150
    band = art.photo_band(ph)
    if band is not None:
        c.drawImage(ImageReader(band), 0, Y(py + ph), W, ph)
    else:
        c.setFillColorRGB(*hexc(c, "#cfe7f3")); c.rect(0, Y(py + ph * .55), W, ph * .55, stroke=0, fill=1)
        c.setFillColorRGB(*hexc(c, "#7fb848")); c.rect(0, Y(py + ph), W, ph * .45, stroke=0, fill=1)

    # category band
    cy = py + ph
    c.setFillColorRGB(*hexc(c, col)); c.rect(0, Y(cy + 58), W, 58, stroke=0, fill=1)
    c.setFillColorRGB(1, 1, 1)
    label = p["category"].upper()
    # letter-spaced centred label
    tw = text_w(c, label, art.title_font, 32) + 7 * (len(label) - 1)
    t = c.beginText(CX - tw / 2, Y(cy + 42)); t.setFont(art.title_font, 32); t.setCharSpace(7); t.textOut(label); c.drawText(t)

    # name + organisation
    c.setFillColorRGB(*hexc(c, "#10301c"))
    y = cy + 58 + 50
    for l in wrap(c, p["name"], "Helvetica-Bold", 33, W - 70, 2):
        c.setFont("Helvetica-Bold", 33); c.drawCentredString(CX, Y(y), l); y += 38
    if p.get("org"):
        c.setFillColorRGB(*hexc(c, "#52665a")); c.setFont("Helvetica", 18)
        for l in wrap(c, p["org"], "Helvetica", 18, W - 90, 1):
            c.drawCentredString(CX, Y(y), l)
        y += 24

    # QR code
    q, pad = 250, 26
    qx, qy = (W - q) / 2, y + pad + 6
    c.setFillColorRGB(1, 1, 1); c.setStrokeColorRGB(*hexc(c, "#c4e08f")); c.setLineWidth(2.5)
    c.roundRect(qx - pad, Y(qy + q + pad), q + pad * 2, q + pad * 2, 18, stroke=1, fill=1)
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=0, box_size=1)
    qr.add_data(p["code"]); qr.make(fit=True)
    m = qr.get_matrix(); n = len(m)
    cell = q // n; off = (q - cell * n) / 2
    c.setFillColorRGB(*hexc(c, "#0b3d1f"))
    for r in range(n):
        for k in range(n):
            if m[r][k]:
                c.rect(qx + off + k * cell, Y(qy + off + (r + 1) * cell), cell, cell, stroke=0, fill=1)

    iy = qy + q + pad + 40
    mono = "Courier-Bold"
    c.setFillColorRGB(*hexc(c, "#10301c")); c.setFont(mono, fit(c, p["code"], mono, 29, W - 60))
    c.drawCentredString(CX, Y(iy), p["code"])
    c.setFillColorRGB(*hexc(c, "#52665a")); c.setFont("Helvetica", 15)
    prefix = f"Pass {p['n']} of {p['of']}  ·  " if p["of"] > 1 else ""
    c.drawCentredString(CX, Y(iy + 28), prefix + "Valid for this person only · Show at the desk")

    # footer
    fy = H - 84
    gradient_rect(c, 0, 0, W, 84, "#d3e9a9", "#eef6d8")
    c.setFillColorRGB(*hexc(c, GD)); c.setFont("Helvetica-Bold", 15)
    c.drawCentredString(CX, Y(fy + 30), "Day 1 · 11 Dec, 10:00 AM      Day 2 · 12 Dec, 10:30 AM")
    c.setFillColorRGB(*hexc(c, NAVY)); c.setFont("Helvetica-Bold", 13)
    c.drawCentredString(CX, Y(fy + 52), "Venue: Conference Hall, UCCIL, Bhubaneswar")
    strip(H - 12, 12, 330, 312)
    c.restoreState()


# ----------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description="All passes of one category in a single PDF (one pass per page).")
    ap.add_argument("--csv", help="CSV exported from the Registrations tab")
    ap.add_argument("--pin", default=os.environ.get("DESK_PIN", ""), help="desk PIN (or set env DESK_PIN)")
    ap.add_argument("--url", default="", help="Apps Script web app URL (default: read from config.js)")
    ap.add_argument("--category", default="Startup")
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
    if not art.photo:
        print("Note: assets/brochure-cover-hero.jpg not found, using a plain band. Use --assets to point at your assets folder.")
    c = rl_canvas.Canvas(out, pagesize=(W, H))
    c.setTitle(f"Farming in Odisha 2.0 - {a.category} passes")
    for p in items:
        draw_pass(c, p, art)
        c.showPage()
    c.save()
    print(f"Done: {len(items)} {a.category} passes -> {out}")


if __name__ == "__main__":
    main()