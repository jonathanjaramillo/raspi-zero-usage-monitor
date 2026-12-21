"""Render dashboard pages to 250x122 1-bit images, and map taps to actions."""
import os

from PIL import Image, ImageDraw, ImageFont

import usage

W, H = 250, 122
TAB_H = 17
PAGES = ["usage", "lights"]
TABS = {"usage": ("Usage", (0, 0, 61, TAB_H)), "lights": ("Lights", (62, 0, 123, TAB_H))}

_assets = os.path.join(os.path.dirname(os.path.realpath(__file__)), "assets")
BOLD = os.path.join(_assets, "Roboto-Bold.ttf")
REGULAR = os.path.join(_assets, "Roboto-Regular.ttf")
f_tab = ImageFont.truetype(BOLD, 12)
f_col = ImageFont.truetype(BOLD, 15)
f_win = ImageFont.truetype(BOLD, 14)
f_pct = ImageFont.truetype(BOLD, 16)
f_reset = ImageFont.truetype(BOLD, 14)
f_small = ImageFont.truetype(REGULAR, 12)
f_btn = ImageFont.truetype(BOLD, 13)


def render(page, usage_data, groups, lights_status, now):
    img = Image.new("1", (W, H), 255)
    d = ImageDraw.Draw(img)
    _tabs(d, page)
    if page == "usage":
        _usage(d, usage_data, now)
    else:
        _lights(d, groups, lights_status)
    return img


def hit(page, x, y, n_groups):
    """Return ('page', name) | ('toggle', index) | None."""
    for name, (_, box) in TABS.items():
        if _inside(box, x, y):
            return ("page", name)
    if page == "lights":
        for i, box in enumerate(_grid(n_groups)):
            if _inside(box, x, y):
                return ("toggle", i)
    return None


# -- tab bar ---------------------------------------------------------------


def _tabs(d, page):
    for name, (label, box) in TABS.items():
        active = name == page
        d.rectangle(box, fill=0 if active else 255, outline=0)
        _center(d, box, label, f_tab, fill=255 if active else 0)
    d.line((0, TAB_H, W, TAB_H), fill=0)


# -- usage page ------------------------------------------------------------

HEADER_H = 16
BAR_H = 6


def _usage(d, data, now):
    if not data:
        _center(d, (0, TAB_H, W, H), "waiting for usage data", f_small)
        return
    age, stale = usage.fmt_age(data.get("updated_at"), now)
    status = f"STALE {age}" if stale else age
    d.text((W - 3, TAB_H // 2), status, font=f_small, fill=0, anchor="rm")

    providers = data.get("providers", [])[:3]
    if not providers:
        _center(d, (0, TAB_H, W, H), "no providers", f_small)
        return

    ncols = len(providers)
    header_y = TAB_H + HEADER_H
    d.line((0, header_y, W, header_y), fill=0)

    for i, p in enumerate(providers):
        x0 = round(i * W / ncols)
        x1 = round((i + 1) * W / ncols)
        if i > 0:
            d.line((x0, TAB_H, x0, H), fill=0)
        _provider_col(d, x0 + (1 if i > 0 else 0), x1, header_y, p, now)


def _provider_col(d, x0, x1, header_y, p, now):
    cx = (x0 + x1) // 2
    name = _fit(d, p.get("name", "?"), f_col, x1 - x0 - 4)
    d.text((cx, TAB_H + HEADER_H // 2 + 1), name, font=f_col, fill=0, anchor="mm")

    if p.get("error"):
        lines = _wrap(d, p["error"], f_small, x1 - x0 - 8)[:5]
        y = header_y + 6
        for line in lines:
            d.text((x0 + 4, y), line, font=f_small, fill=0, anchor="lt")
            y += 13
        return

    windows = p.get("windows", [])[:2]
    if not windows:
        _center(d, (x0, header_y, x1, H), "no data", f_small)
        return

    top = header_y + 1
    slot_h = (H - top) // 2
    for idx, w in enumerate(windows):
        _window_block(d, x0, x1, top + idx * slot_h, w, now)


def _window_block(d, x0, x1, y0, w, now):
    pad = 3
    bx0, bx1 = x0 + pad, x1 - pad
    pct = max(0.0, min(100.0, float(w.get("used_pct") or 0)))

    d.text((bx0, y0 + 9), w.get("label", ""), font=f_win, fill=0, anchor="lm")
    d.text((bx1, y0 + 9), f"{pct:.0f}%", font=f_pct, fill=0, anchor="rm")

    by0 = y0 + 18
    by1 = by0 + BAR_H
    d.rectangle((bx0, by0, bx1, by1), outline=0)
    fill_x = bx0 + round((bx1 - bx0) * pct / 100)
    if fill_x > bx0:
        d.rectangle((bx0, by0, fill_x, by1), fill=0)

    elapsed = usage.elapsed_frac(w.get("label"), w.get("resets_at"), now)
    if elapsed is not None:
        tx = bx0 + round((bx1 - bx0) * elapsed)
        tx = max(bx0 + 1, min(bx1 - 1, tx))
        # Vertical pacing tick: protrudes 2px above/below the bar; inverts inside filled black bar
        d.line((tx, by0 - 2, tx, by0), fill=0)
        d.line((tx, by1, tx, by1 + 2), fill=0)
        inner_fill = 255 if tx < fill_x else 0
        d.line((tx, by0 + 1, tx, by1 - 1), fill=inner_fill)
        # If the tick lands right on the fill boundary, add a 1px white separator on the filled side
        if tx == fill_x and tx - 1 > bx0:
            d.line((tx - 1, by0 + 1, tx - 1, by1 - 1), fill=255)

    reset = usage.fmt_reset(w.get("resets_at"), now)
    if reset:
        d.text(((x0 + x1) // 2, by1 + 9), _fit(d, reset, f_reset, bx1 - bx0), font=f_reset, fill=0, anchor="mm")


# -- lights page -----------------------------------------------------------


def _grid(n):
    if n == 0:
        return []
    cols = 1 if n == 1 else 2 if n <= 4 else 3
    rows = -(-n // cols)
    top, gap = TAB_H + 4, 4
    cw = (W - gap * (cols + 1)) // cols
    rh = (H - top - gap * rows) // rows
    return [
        (gap + c * (cw + gap), top + r * (rh + gap), gap + c * (cw + gap) + cw, top + r * (rh + gap) + rh)
        for i in range(n)
        for r, c in [divmod(i, cols)]
    ]


def _lights(d, groups, status):
    if status:
        d.text((W - 3, TAB_H // 2), status, font=f_small, fill=0, anchor="rm")
    if not groups:
        _center(d, (0, TAB_H, W, H), "no lights yet", f_small)
        return
    for g, box in zip(groups, _grid(len(groups))):
        on = g.on is True
        d.rounded_rectangle(box, radius=6, fill=0 if on else 255, outline=0, width=2)
        fg = 255 if on else 0
        state = "..." if g.pending else "ON" if g.on else "off" if g.on is False else "?"
        cx, cy = (box[0] + box[2]) // 2, (box[1] + box[3]) // 2
        if box[3] - box[1] >= 36:
            d.text((cx, cy - 7), _fit(d, g.name, f_btn, box[2] - box[0] - 8), font=f_btn, fill=fg, anchor="mm")
            d.text((cx, cy + 9), state, font=f_small, fill=fg, anchor="mm")
        else:  # short cells: name only, fill shows on/off
            label = g.name if state in ("ON", "off") else f"{g.name} {state}"
            d.text((cx, cy + 1), _fit(d, label, f_small, box[2] - box[0] - 8), font=f_small, fill=fg, anchor="mm")


# -- helpers ---------------------------------------------------------------


def _inside(box, x, y):
    return box[0] <= x <= box[2] and box[1] <= y <= box[3]


def _center(d, box, text, font, fill=0):
    d.text(((box[0] + box[2]) // 2, (box[1] + box[3]) // 2 + 1), text, font=font, fill=fill, anchor="mm")


def _fit(d, text, font, width):
    if d.textlength(text, font=font) <= width:
        return text
    while text and d.textlength(text + "…", font=font) > width:
        text = text[:-1]
    return text + "…"


def _wrap(d, text, font, width):
    lines, cur = [], ""
    for word in str(text).split():
        cand = f"{cur} {word}".strip()
        if d.textlength(cand, font=font) <= width:
            cur = cand
        else:
            if cur:
                lines.append(cur)
            cur = _fit(d, word, font, width)
    if cur:
        lines.append(cur)
    return lines
