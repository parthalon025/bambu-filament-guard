"""The card's drawn shapes as pixels: smooth circles, rounded corners, rings, meters and the status marks.

Tk's canvas draws without anti-aliasing on Windows, so a circle or a rounded corner drawn there is stepped. These are
painted here instead, as plain arithmetic, and guard_ui turns them into Tk images (Card._image). Nothing here imports
Tk or calls Windows: the shapes can be checked without a screen.

A picture is a background colour with shapes painted over it in order, each in its own colour. A pixel takes each
shape's colour by how much of the pixel the shape covers, from the shape's signed distance (negative inside) with an
edge one pixel soft. Colours are '#RRGGBB' in and out; sizes are in device pixels (guard_ui scales them).

Picture: (width, height, fills, patches): fills [(colour, x0, y0, x1, y1)] are flat rectangles, patches [(rows, x, y)]
blocks of pixels, rows a tuple of tuples of colours. A rounded rectangle is mostly flat, so only its corners are worked
out pixel by pixel; Tk fills the rest.
"""
import math


def channels(colour):
    return int(colour[1:3], 16), int(colour[3:5], 16), int(colour[5:7], 16)

def hexc(r, g, b):
    return '#%02X%02X%02X' % (max(0, min(255, round(r))), max(0, min(255, round(g))), max(0, min(255, round(b))))

def mix(top, under, amount):
    """top over under, amount of it from 0 to 1."""
    a, b = channels(top), channels(under)
    return hexc(*(x * amount + y * (1 - amount) for x, y in zip(a, b)))

def luminance(colour):
    """WCAG 2 relative luminance."""
    def lin(c):
        c /= 255.0
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = channels(colour)
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)

def contrast(a, b):
    """WCAG 2 contrast ratio of two colours, 1 to 21."""
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


# ---------------------------------------------------------------- shapes: signed distance from a pixel centre, negative inside

def circle(cx, cy, r):
    return lambda x, y: math.hypot(x - cx, y - cy) - r

def box(x0, y0, x1, y1, r=0.0):
    """A rectangle with corners rounded by r."""
    cx, cy, hx, hy = (x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) / 2 - r, (y1 - y0) / 2 - r
    def d(x, y):
        qx, qy = abs(x - cx) - hx, abs(y - cy) - hy
        return math.hypot(max(qx, 0.0), max(qy, 0.0)) + min(max(qx, qy), 0.0) - r
    return d

def segment(ax, ay, bx, by, width):
    """A stroke from a to b with round ends."""
    dx, dy = bx - ax, by - ay
    length = dx * dx + dy * dy or 1e-9
    def d(x, y):
        t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / length))
        return math.hypot(x - ax - t * dx, y - ay - t * dy) - width / 2
    return d

def arc(cx, cy, r, width, start, sweep):
    """A stroke along a circle of radius r, from `start` (degrees, 0 at the top, clockwise) over `sweep` degrees, with round ends."""
    if sweep >= 360: return lambda x, y: abs(math.hypot(x - cx, y - cy) - r) - width / 2
    a0, ends = math.radians(start), [(cx + r * math.sin(math.radians(a)), cy - r * math.cos(math.radians(a))) for a in (start, start + sweep)]
    span = math.radians(sweep)
    def d(x, y):
        angle = (math.atan2(x - cx, cy - y) - a0) % (2 * math.pi)
        if angle <= span: return abs(math.hypot(x - cx, y - cy) - r) - width / 2
        return min(math.hypot(x - ex, y - ey) for ex, ey in ends) - width / 2
    return d

def triangle(points, r=0.0):
    """A triangle with corners rounded by r (its sides move out by r: give it the points r inside the wanted ones)."""
    (x0, y0), (x1, y1), (x2, y2) = points
    edges = ((x0, y0, x1, y1), (x1, y1, x2, y2), (x2, y2, x0, y0))
    sign = 1 if (x1 - x0) * (y2 - y0) - (y1 - y0) * (x2 - x0) > 0 else -1
    def d(x, y):
        best, inside = float('inf'), True
        for ax, ay, bx, by in edges:
            ex, ey = bx - ax, by - ay
            t = max(0.0, min(1.0, ((x - ax) * ex + (y - ay) * ey) / (ex * ex + ey * ey)))
            best = min(best, math.hypot(x - ax - t * ex, y - ay - t * ey))
            if sign * (ex * (y - ay) - ey * (x - ax)) < 0: inside = False
        return (-best if inside else best) - r
    return d


def paint(w, h, bg, layers):
    """A w by h picture: bg, with each (shape, colour) of layers painted over it in order. For small pictures (marks,
    swatches, rings, meters): every pixel is worked out."""
    base = channels(bg)
    cols = [(shape, channels(colour)) for shape, colour in layers]
    rows = []
    for py in range(h):
        y, row = py + 0.5, []
        for px in range(w):
            x, (r, g, b) = px + 0.5, base
            for shape, (cr, cg, cb) in cols:
                a = 0.5 - shape(x, y)
                if a <= 0: continue
                if a >= 1: r, g, b = cr, cg, cb
                else: r, g, b = cr * a + r * (1 - a), cg * a + g * (1 - a), cb * a + b * (1 - a)
            row.append(hexc(r, g, b))
        rows.append(tuple(row))
    return (w, h, [], [(tuple(rows), 0, 0)])


def rounded(w, h, r, fill, bg, edge=None, edge_w=1, ring=None, ring_w=2, gap=1, inset=None, margin=0):
    """A w by h rounded rectangle of fill on bg, with corners of radius r (h / 2 or more: a pill), a border of edge_w
    pixels in edge, and a focus ring outside it: ring_w pixels of ring, margin pixels inside the picture's edge. inset:
    how far inside the picture the rectangle sits (margin + ring_w + gap where there is a ring, else 0); a button that
    can take the keyboard gives it with or without its ring, so that it does not move when the ring comes. Flat parts
    are fills; the corners are worked out."""
    inset = (margin + ring_w + gap if ring is not None else 0) if inset is None else inset
    x0, y0, x1, y1 = inset, inset, w - inset, h - inset
    r = min(r, (x1 - x0) / 2, (y1 - y0) / 2)
    layers = []
    if ring is not None:
        m, apart = margin, inset - margin - ring_w                     # apart: from the ring to the rectangle
        outer = box(m, m, w - m, h - m, r + inset - m)
        inner = box(m + ring_w, m + ring_w, w - m - ring_w, h - m - ring_w, r + apart)
        layers.append((lambda x, y: max(outer(x, y), -inner(x, y)), ring))
    if edge is not None and edge_w:
        layers.append((box(x0, y0, x1, y1, r), edge))
        layers.append((box(x0 + edge_w, y0 + edge_w, x1 - edge_w, y1 - edge_w, max(0.0, r - edge_w)), fill))
    else: layers.append((box(x0, y0, x1, y1, r), fill))
    c = int(math.ceil(r + inset)) + 1                                # the corner squares that hold every curved pixel
    c = min(c, w // 2, h // 2)
    corners = []
    for cx, cy in ((0, 0), (w - c, 0), (0, h - c), (w - c, h - c)):
        _, _, _, [(rows, _, _)] = paint(c, c, bg, [(lambda x, y, s=s, cx=cx, cy=cy: s(x + cx, y + cy), colour) for s, colour in layers])
        corners.append((rows, cx, cy))
    # The straight parts: one row (top and bottom bands) or one column (left and right bands), the same all along.
    def band(x, y): return paint(1, 1, bg, [(lambda px, py, s=s: s(px + x, py + y), colour) for s, colour in layers])[3][0][0][0][0]
    fills = []
    if w - 2 * c > 0:
        for y in list(range(c)) + list(range(h - c, h)):              # top and bottom bands, between the corners
            fills.append((band(w // 2, y), c, y, w - c, y + 1))
    if h - 2 * c > 0:
        for x in list(range(c)) + list(range(w - c, w)):              # left and right bands
            fills.append((band(x, h // 2), x, c, x + 1, h - c))
        if w - 2 * c > 0: fills.append((band(w // 2, h // 2), c, c, w - c, h - c))   # the middle
    return (w, h, fills, corners)


# ---------------------------------------------------------------- the card's pictures

MARKS = ('check', 'warning', 'cross', 'info', 'dash')

def mark(size, kind, colour, glyph, bg):
    """The status mark: a disc (a rounded triangle for 'warning') of colour, with its glyph in glyph: a check, an
    exclamation mark, a cross, an "i", or a dash. The shape and the glyph say the status without the colour."""
    s, layers = float(size), []
    stroke = max(1.5, s * 0.11)
    if kind == 'warning':
        r = s * 0.09
        pts = [(s * 0.5, s * 0.1 + r * 1.6), (s * 0.95 - r * 1.2, s * 0.9 - r), (s * 0.05 + r * 1.2, s * 0.9 - r)]
        layers.append((triangle(pts, r), colour))
        layers += [(segment(s * 0.5, s * 0.40, s * 0.5, s * 0.60, stroke), glyph), (circle(s * 0.5, s * 0.75, stroke * 0.62), glyph)]
    else:
        layers.append((circle(s / 2, s / 2, s / 2 - 0.25), colour))
        if kind == 'check':
            layers += [(segment(s * 0.29, s * 0.52, s * 0.44, s * 0.67, stroke), glyph), (segment(s * 0.44, s * 0.67, s * 0.72, s * 0.36, stroke), glyph)]
        elif kind == 'cross':
            layers += [(segment(s * 0.34, s * 0.34, s * 0.66, s * 0.66, stroke), glyph), (segment(s * 0.66, s * 0.34, s * 0.34, s * 0.66, stroke), glyph)]
        elif kind == 'info':
            layers += [(circle(s * 0.5, s * 0.3, stroke * 0.62), glyph), (segment(s * 0.5, s * 0.46, s * 0.5, s * 0.72, stroke), glyph)]
        else:
            layers.append((segment(s * 0.32, s * 0.5, s * 0.68, s * 0.5, stroke), glyph))
    return paint(size, size, bg, layers)

def spinner(size, step, steps, colour, track, bg, width):
    """One frame of the turning ring that says a check is under way: a quarter of a ring of colour on a ring of track."""
    r = size / 2 - width / 2 - 0.5
    return paint(size, size, bg, [(arc(size / 2, size / 2, r, width, 0, 360), track), (arc(size / 2, size / 2, r, width, 360 * step / steps, 100), colour)])

def disc(size, colour, bg, edge=None):
    """A filament's colour as a round swatch, with a hairline edge so white shows on white and black on black."""
    layers = [(circle(size / 2, size / 2, size / 2 - 0.25), edge if edge is not None else colour)]
    if edge is not None: layers.append((circle(size / 2, size / 2, size / 2 - 1.25), colour))
    return paint(size, size, bg, layers)

def ring(size, share, colour, track, fill, bg, width, gap, edge):
    """A tray as the AMS shows it: the spool's colour as a disc inside a ring that is `share` full (0 to 1, from the
    top, clockwise; None: unknown, the track alone)."""
    c, r = size / 2, size / 2 - width / 2 - 0.5
    layers = [(arc(c, c, r, width, 0, 360), track)]
    if share is not None and share > 0: layers.append((arc(c, c, r, width, 0, max(1.0, min(1.0, share) * 360)), colour))
    inner = r - width / 2 - gap
    layers += [(circle(c, c, inner), edge), (circle(c, c, inner - 1), fill)]
    return paint(size, size, bg, layers)

def meter(w, h, bar_h, have, need, reserve, top, track, fill, used, short, tick, bg, tick_w):
    """A spool against a print, as a bar w wide: the spool's amount (fill), the part of it the print uses (used), what
    the print needs beyond the spool (short), and a tick where the reserve starts (the spool less the reserve). top:
    the grams the bar's full width stands for. have/need/reserve: grams, or None where not known."""
    y0, y1 = (h - bar_h) / 2, (h + bar_h) / 2
    def at(g): return w * max(0.0, min(g, top)) / top if top else 0.0
    outline = box(0, y0, w, y1, bar_h / 2)
    def within(x0, x1):
        part = box(x0, y0, x1, y1)
        return lambda x, y: max(outline(x, y), part(x, y))
    layers = [(outline, track)]
    if have is None: return paint(w, h, bg, layers)                  # the spool is not known: the bare track, nothing to set the need against
    if have > 0: layers.append((within(-bar_h, at(have)), fill))
    if need is not None and need > 0:
        layers.append((within(-bar_h, at(min(need, have))), used))
        if need > have: layers.append((within(at(have), at(need)), short))
    if reserve and have > reserve:                                   # a spool all reserve has no tick: it would stand at its very start
        x = min(max(at(have - reserve), tick_w / 2), w - tick_w / 2)
        layers.append((box(x - tick_w / 2, 0, x + tick_w / 2, h, tick_w / 2), tick))
    return paint(w, h, bg, layers)

def bar(w, h, share, colour, track, bg):
    """A share (0 to 1) as a rounded bar w wide on its track."""
    outline, layers = box(0, 0, w, h, h / 2), [(box(0, 0, w, h, h / 2), track)]
    if share and share > 0:
        part = box(-h, 0, w * min(1.0, share), h)
        layers.append((lambda x, y: max(outline(x, y), part(x, y)), colour))
    return paint(w, h, bg, layers)
