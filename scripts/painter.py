#!/usr/bin/env python3
"""Paints backdrops stroke by stroke, like a painter would. Standard library only.

    python3 scripts/painter.py [scene-name ...]   (all scenes into backgrounds/ by default)

Each scene is a colour function ref(x, y), the picture the painter is looking at, and a
flow(x, y) angle field for brush direction. The painter lays coarse strokes first, then
finer ones where the picture has edges, each stroke following edges and stopping when the
colour under it changes. Every stroke is saved as one SVG path, so the result stays pure
vector, which is what the Claude app requires.
"""
import json
import math
import pathlib
import re
import sys

W, H = 1600, 1000
MAX_RAW, MAX_REWRITTEN = 108_000, 125_000  # Desktop re-serialises a scene and drops it past 131,072 chars


# ---------------------------------------------------------------- noise and colour

def _h(ix, iy, s):
    n = (ix * 374761393 + iy * 668265263 + s * 982451653) & 0xffffffff
    n = ((n ^ (n >> 13)) * 1274126177) & 0xffffffff
    return ((n ^ (n >> 16)) & 0xffff) / 65535


def vnoise(x, y, s):
    ix, iy = math.floor(x), math.floor(y)
    fx, fy = x - ix, y - iy
    fx, fy = fx * fx * (3 - 2 * fx), fy * fy * (3 - 2 * fy)
    a, b = _h(ix, iy, s), _h(ix + 1, iy, s)
    c, d = _h(ix, iy + 1, s), _h(ix + 1, iy + 1, s)
    return a + (b - a) * fx + (c - a) * fy + (a - b - c + d) * fx * fy


def fbm(x, y, s, octaves=4):
    t, amp, norm = 0.0, 1.0, 0.0
    for i in range(octaves):
        t += amp * vnoise(x, y, s + i * 17)
        norm += amp
        x, y, amp = x * 2.03, y * 2.03, amp * .5
    return t / norm


def ridged(x, s):
    return (1 - abs(2 * fbm(x, 0.5, s, 5) - 1)) ** 1.6


def smooth(a, b, v):
    t = min(1.0, max(0.0, (v - a) / (b - a)))
    return t * t * (3 - 2 * t)


def rgb(h):
    h = h.lstrip('#')
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def lerp(c1, c2, t):
    return tuple(a + (b - a) * t for a, b in zip(c1, c2))


def add(c1, c2, t):
    return tuple(min(255.0, a + b * t) for a, b in zip(c1, c2))


def grad(stops, t):
    """stops: [(offset, (r, g, b))] sorted by offset."""
    if t <= stops[0][0]:
        return stops[0][1]
    for (o1, c1), (o2, c2) in zip(stops, stops[1:]):
        if t <= o2:
            return lerp(c1, c2, (t - o1) / (o2 - o1))
    return stops[-1][1]


def lum(c):
    return .299 * c[0] + .587 * c[1] + .114 * c[2]


class Rng:
    def __init__(self, seed):
        self.s = seed

    def __call__(self):
        self.s = (self.s * 16807) % 2147483647
        return self.s / 2147483647


def hex3(c, r):
    """12-bit colour with random rounding: dithering, so gradients don't band."""
    return '#' + ''.join('%x' % min(15, int(v / 17 + r()) if v < 255 else 15) for v in c)


def palette(colours, k, seed):
    """k-means: the handful of mixed paints the whole picture is painted with."""
    r = Rng(seed)
    centres = [colours[int(r() * len(colours))] for _ in range(k)]
    sample = colours if len(colours) < 6000 else [colours[int(r() * len(colours))] for _ in range(6000)]
    for _ in range(8):
        sums = [[0.0, 0.0, 0.0, 0] for _ in range(k)]
        for c in sample:
            j = nearest(centres, c)
            s_ = sums[j]
            s_[0] += c[0]; s_[1] += c[1]; s_[2] += c[2]; s_[3] += 1
        centres = [(a / n, b / n, c / n) if n else centres[i] for i, (a, b, c, n) in enumerate(sums)]
    return centres


def nearest(centres, c):
    best, bj = 1e18, 0
    for j, (a, b, d) in enumerate(centres):
        e = (a - c[0]) ** 2 * .3 + (b - c[1]) ** 2 * .59 + (d - c[2]) ** 2 * .11
        if e < best:
            best, bj = e, j
    return bj


def hexc(c):
    return '#%02x%02x%02x' % tuple(round(min(255.0, max(0.0, v))) for v in c)


# ---------------------------------------------------------------- the painter

def paint(ref, flow, seed, passes, stars=(), paints=56, budget_chars=96_000, star_color='#fff'):
    """passes: (radius, spacing, max_steps, keep, opacity); `keep` thins a pass to edges (0..1 of flat areas kept)."""
    r = Rng(seed)
    strokes = []  # (pass, colour, width, d)
    for pi, (radius, spacing, steps, keep, opacity) in enumerate(passes):
        pts = [(x + (r() - .5) * spacing, y + (r() - .5) * spacing)
               for y in range(-spacing // 2, H + spacing, spacing) for x in range(-spacing // 2, W + spacing, spacing)]
        pts.sort(key=lambda _: r())
        for x, y in pts:
            c = ref(x, y)
            e = abs(lum(ref(x + 6, y)) - lum(ref(x - 6, y))) + abs(lum(ref(x, y + 6)) - lum(ref(x, y - 6)))
            if keep < 1 and e < 10 and r() > keep:
                continue  # fine brushes only go where there is detail
            jit = (r() - .5) * 10
            c = tuple(min(255.0, max(0.0, v * (1 + jit / 100) + jit * .3)) for v in c)
            path, px, py, last = [(x, y)], x, y, None
            for _ in range(steps):
                gx = lum(ref(px + 5, py)) - lum(ref(px - 5, py))
                gy = lum(ref(px, py + 5)) - lum(ref(px, py - 5))
                a = math.atan2(gy, gx) + math.pi / 2 if gx * gx + gy * gy > 40 else flow(px, py)
                dx, dy = math.cos(a), math.sin(a)
                if last and dx * last[0] + dy * last[1] < 0:
                    dx, dy = -dx, -dy  # keep going the same way
                nx, ny = px + dx * radius * 1.3, py + dy * radius * 1.3
                n = ref(nx, ny)
                if sum(abs(p - q) for p, q in zip(n, c)) > 60:
                    break  # the colour changed: lift the brush
                path.append((nx, ny))
                px, py, last = nx, ny, (dx, dy)
            x0, y0 = path[0]
            if len(path) == 1:
                d = f'M{x0:.0f} {y0:.0f}l{(r() - .5) * radius:.0f} {(r() - .5) * radius * .4:.0f}'
            else:
                (xm, ym), (x1, y1) = path[len(path) // 2], path[-1]
                cx, cy = 2 * xm - (x0 + x1) / 2, 2 * ym - (y0 + y1) / 2
                d = f'M{x0:.0f} {y0:.0f}q{cx - x0:.0f} {cy - y0:.0f} {x1 - x0:.0f} {y1 - y0:.0f}'
            w = round(radius * (1.5 if r() < .5 else 2.1))
            strokes.append((pi, c, w, d))
    cents = palette([c for _, c, _, _ in strokes], paints, seed)
    order = sorted(range(len(strokes)), key=lambda _: r())  # random, so thinning stays evenly spread

    def build(keep_n):
        """All coarse strokes, plus as many of the finer ones as fit."""
        fine = [k for k in order if strokes[k][0] > 0]
        kept = set(k for k in range(len(strokes)) if strokes[k][0] == 0) | set(fine[:keep_n])
        out = []
        for pi, (*_, opacity) in enumerate(passes):
            groups = {}
            for k in sorted(kept):
                p_, c, w, d = strokes[k]
                if p_ == pi:
                    groups.setdefault((nearest(cents, c), w), []).append(d)
            body = ''.join(f'<path stroke="{hexc(cents[j])}" stroke-width="{w}" d="{"".join(ds)}"/>' for (j, w), ds in groups.items())
            out.append(f'<g opacity="{opacity}">{body}</g>')
        paint.strokes, paint.kept = len(kept), kept
        return out

    n = len(strokes)
    out = build(n)
    while (len(''.join(out)) > budget_chars) and n > 0:
        n = int(n * .92)
        out = build(n)
    # Stars as zero-length round-capped dots: three twinkle groups, small and bright sizes.
    sets = {}
    for i, (x, y, sz, o) in enumerate(stars):
        sets.setdefault((i % 3, sz > 1.6), []).append(f'M{x:.0f} {y:.0f}h0')
    dots = ''.join(f'<path class="t{t}" stroke="{star_color}" stroke-linecap="round" stroke-width="{3.4 if big else 1.8}" '
                   f'opacity="{.95 if big else .7}" d="{"".join(ds)}"/>' for (t, big), ds in sets.items())
    paint.palette = ui_palette(cents, ref)
    edge = paint.palette['surface-0']
    paint.ground = still_ground(ref, strokes, paint.kept, stars, star_color, seed)
    col = [ref(800, y) for y in (0, 200, 400, 600, 800, 1000)]
    stops = ''.join(f'<stop offset="{i / 5}" stop-color="{hex3(c, lambda: .5)}"/>' for i, c in enumerate(col))
    css = ('.t0{animation:tw 7s ease-in-out infinite}.t1{animation:tw 11s ease-in-out infinite 2s}'
           '.t2{animation:tw 9s ease-in-out infinite 4s}@keyframes tw{50%{opacity:.25}}')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" preserveAspectRatio="xMidYMax slice">'
            f'<style>{css}</style><defs><linearGradient id="u" x1="0" y1="0" x2="0" y2="1">{stops}</linearGradient>'
            f'<filter id="cv"><feTurbulence type="fractalNoise" baseFrequency=".7" numOctaves="2" stitchTiles="stitch"/>'
            f'<feColorMatrix values="0 0 0 0 1 0 0 0 0 .96 0 0 0 0 .9 0 0 0 .5 0"/></filter>'
            # the bottom edge fades into the app's own page colour, so the band around the message box,
            # which the app paints flat in that colour, meets the painting with no seam
            # Solid from y=880 down, so it still shows where a wide box crops the bottom off (Windows draws the
            # backdrop in the chat area alone, often 2.4:1, which hides up to 17% of the bottom if centred).
            f'<linearGradient id="fd" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{edge}" stop-opacity="0"/>'
            f'<stop offset=".45" stop-color="{edge}" stop-opacity=".7"/><stop offset=".67" stop-color="{edge}"/>'
            f'<stop offset="1" stop-color="{edge}"/></linearGradient></defs>'
            f'<rect width="{W}" height="{H}" fill="url(#u)"/>'
            f'<g fill="none" stroke-linecap="round" stroke-linejoin="round">{"".join(out)}</g>{dots}'
            f'<rect y="{H * .64:.0f}" width="{W}" height="{H * .36:.0f}" fill="url(#fd)"/>'
            f'<rect width="{W}" height="{H}" filter="url(#cv)" opacity=".07"/></svg>\n')


GROUND_PAINTS = (30, 19, 13)  # colours per pass: with a base and the stars, the 64 paths a still ground allows
GROUND_SCALE = 256 / W        # a still ground's viewBox is at most 256 wide
POINTS = .9                   # its stroke widths are in screen points: about a 1440-point-wide window
GROUND_CHARS = 95_000         # the app refuses a backdrop over 100,000 characters (Windows enforces it)


def still_ground(ref, strokes, kept, stars, star_color, seed):
    """The same painting as a still ground (`$.theme.set({ backdrop: { vector } })`), which the app
    draws itself with no mod code running, so it is there before a session's first prompt too."""
    num = re.compile(r'-?\d+(?:\.\d+)?')
    scale = lambda d: num.sub(lambda m: f'{float(m.group()) * GROUND_SCALE:.1f}'.removesuffix('.0'), d)
    keep = 1.0
    while True:
        ground = _ground(ref, strokes, kept, stars, star_color, seed, scale, keep)
        if len(json.dumps(ground, separators=(',', ':'))) <= GROUND_CHARS:
            return ground
        keep *= .92  # thin the finer passes evenly until it fits


def _ground(ref, strokes, kept, stars, star_color, seed, scale, keep):
    paths = [{'d': f'M0 0H256V160H0Z', 'color': hexc(tuple(sum(ref(x, y)[i] for x in range(100, W, 200) for y in range(62, H, 125)) / 64 for i in range(3)))}]
    for pi, k in enumerate(GROUND_PAINTS):
        mine = [strokes[i] for i in sorted(kept) if strokes[i][0] == pi and (pi == 0 or (i * 2654435761) % 1000 < keep * 1000)]
        if not mine:
            continue
        cents = palette([c for _, c, _, _ in mine], k, seed + pi)
        groups = {}
        for _, c, w, d in mine:
            groups.setdefault(nearest(cents, c), []).append((w, scale(d)))
        for j, items in groups.items():
            d, width = '', sum(w for w, _ in items) / len(items)
            for _, sd in items:
                if len(d) + len(sd) > 16_000:
                    break  # a ground path holds at most 16,384 characters
                d += sd
            paths.append({'d': d, 'strokeWidth': round(min(64, width * POINTS), 1), 'color': hexc(cents[j])})
    if stars:
        paths.append({'d': ''.join(f'M{x * GROUND_SCALE:.1f} {y * GROUND_SCALE:.1f}h.3' for x, y, *_ in stars)[:16_000],
                      'strokeWidth': 2, 'color': star_color})
    assert len(paths) <= 64, len(paths)
    return {'viewBox': [256, 160], 'paths': paths}


def ui_palette(paints, ref):
    """The app's own colours to go with a painting. The page and the band around the message box take
    the colour of the painting's bottom edge, which they sit against, so there is no visible seam; the
    accent is the painting's most vivid colour. Unlike the painting, these also show on an empty new chat."""
    import colorsys
    edge = [ref(x, y) for x in range(20, W, 40) for y in range(int(H * .9), H, 10)]
    hue, l, sat = colorsys.rgb_to_hls(*(sum(c[i] for c in edge) / len(edge) / 255 for i in range(3)))
    l, sat = min(.17, max(.07, l)), min(.6, sat)  # dark enough for light text to read on it
    tone = lambda l_, s_=sat: hexc(tuple(v * 255 for v in colorsys.hls_to_rgb(hue, l_, s_)))
    hls = [colorsys.rgb_to_hls(*(v / 255 for v in c)) for c in paints]
    h, al, s_ = max(hls, key=lambda q: q[2] * (1 - abs(2 * q[1] - 1)) * (q[1] > .25))
    accent = hexc(tuple(v * 255 for v in colorsys.hls_to_rgb(h, min(.68, max(.55, al)), max(.55, s_))))
    return {'surface-0': tone(l), 'surface-1': tone(l), 'surface-2': tone(l + .03), 'surface-3': tone(l + .05),
            'text-primary': tone(.95, .25), 'text-secondary': tone(.82, .18), 'text-muted': tone(.68, .14), 'accent': accent}


def rewritten_len(svg):
    """About how long Desktop's re-serialised copy is: tags spelled out, colours as rgb()."""
    s = re.sub(r'<(\w+)([^<>]*?)/>', r'<\1\2></\1>', svg)
    return len(re.sub(r'#[0-9a-fA-F]{3,6}\b', 'rgb(255, 255, 255)', s))


def star_field(seed, n, ymax, test=lambda x, y: True):
    r = Rng(seed)
    out = []
    for _ in range(n):
        x, y = r() * W, r() * ymax
        if test(x, y):
            out.append((x, y, .6 + r() * (1.6 if r() < .06 else .8), .4 + r() * .6))
    return out


# ---------------------------------------------------------------- building blocks
# A picture is a function (x, y) -> colour. Each block takes the picture behind it and returns
# that picture with itself painted on, so a scene reads back to front.

def col(c):
    return rgb(c) if isinstance(c, str) else c


def mixh(a, b, t):
    return lerp(col(a), col(b), t)


def flat(c):
    c = col(c)
    return lambda x, y: c


def sky(*stops):
    st = [(o, col(c)) for o, c in stops]
    return lambda x, y: grad(st, y / H)


def glow(f, cx, cy, r, c, a=.6):
    c = col(c)
    return lambda x, y: add(f(x, y), c, a * math.exp(-math.hypot(x - cx, y - cy) / r))


def disc(f, cx, cy, r, c1, c2=None, seed=0):
    c1, c2 = col(c1), col(c2 or c1)

    def g(x, y):
        if (x - cx) ** 2 + (y - cy) ** 2 < r * r:
            return lerp(c1, c2, fbm(x / (r * .5), y / (r * .5), seed, 3))
        return f(x, y)
    return g


def clouds(f, lit, seed, shadow=None, sx=560, sy=70, lo=.55, hi=.78, amt=.85, y1=H):
    """Banks of cloud, lit in their thick middles and shadowed at their edges, fading out above y1."""
    c1, c2 = col(lit), col(shadow or lit)

    def g(x, y):
        base = f(x, y)
        if y > y1:
            return base
        n = fbm(x / sx, y / sy, seed)
        m = smooth(lo, hi, n) * smooth(y1, y1 - 160, y)
        if m <= 0:
            return base
        return lerp(base, lerp(c2, c1, smooth(hi - .08, hi + .12, n)), m * amt)
    return g


def nebula(f, layers, lanes=.85, lane_scale=170, seed=0):
    """Glowing gas added in layers of (colour, scale, amount, seed), with dark dust lanes over it."""
    ls = [(col(c), sc, a, sd) for c, sc, a, sd in layers]

    def g(x, y):
        bg = f(x, y)
        c = bg
        for cc, sc, a, sd in ls:
            c = add(c, cc, smooth(.46, .76, fbm(x / sc, y / sc, sd, 5)) * a)
        if lanes:
            c = lerp(c, bg, smooth(.58, .7, fbm(x / lane_scale, y / lane_scale, seed + 99, 4)) * lanes)
        return c
    return g


def masked(f, inner, m):
    return lambda x, y: lerp(f(x, y), inner(x, y), min(1.0, m(x, y)))


def land(f, h, top, bot, depth=320, rim=None, rim_a=.6, tex=None, tex_a=.3, tex_s=(45, 30), seed=0,
         shadow=None, snow=None, shade=None):
    """Ground below the line h(x): a top-to-bottom gradient, a lit rim, texture, slope shadow, snow."""
    cache = {}

    def hx(x):
        k = int(x)
        v = cache.get(k)
        if v is None:
            v = cache[k] = h(k)
        return v
    t1, b1 = col(top), col(bot)
    rc, tx = (col(rim) if rim else None), (col(tex) if tex else None)
    sh = (col(shadow[0]), shadow[1]) if shadow else None
    sn = (col(snow[0]), snow[1]) if snow else None

    def g(x, y):
        hh = hx(x)
        if y < hh:
            return f(x, y)
        d = y - hh
        c = lerp(t1, b1, min(1.0, d / depth))
        if sn:
            c = lerp(c, sn[0], smooth(sn[1] + 40, sn[1] - 40, y + (fbm(x / 40, y / 40, seed + 7) - .5) * 110) * .9)
        if sh:
            c = lerp(c, sh[0], smooth(0, 7, hx(x + 6) - hx(x - 6)) * sh[1])  # faces turned from a sun on the left
        if rc:
            c = lerp(c, rc, math.exp(-d / 14) * rim_a)
        if tx:
            c = lerp(c, tx, smooth(.5, .72, fbm(x / tex_s[0], y / tex_s[1], seed)) * tex_a)
        if shade:
            c = shade(x, y, d, c)
        return c
    return g


def mist(f, y0, hh, c, seed, amt=.6, sx=500):
    c = col(c)

    def g(x, y):
        base = f(x, y)
        w = math.exp(-((y - y0) / hh) ** 2)
        if w < .02:
            return base
        return lerp(base, c, w * amt * smooth(.35, .7, fbm(x / sx, y / 40, seed)))
    return g


def water(f, hz, top, bot, seed, refl=.4, glint=None):
    """Water below hz, mirroring the picture above it with ripples, and an optional glint path."""
    t1, b1 = col(top), col(bot)
    gl = (glint[0], glint[1], col(glint[2])) if glint else None

    def g(x, y):
        if y < hz:
            return f(x, y)
        t = (y - hz) / (H - hz)
        c = lerp(t1, b1, t ** .7)
        if refl:
            my = 2 * hz - y
            if my >= 0:
                wob = (fbm(x / 80, y / 7, seed, 3) - .5) * (10 + 60 * t)
                c = lerp(c, f(x + wob, my), refl * (1 - t * .7))
        if gl:
            gx, gw, gc = gl
            band = math.exp(-((x - gx) / (gw + t * 260)) ** 2)
            if band > .02:
                c = lerp(c, gc, band * smooth(.5, .68, fbm(x / 40, y / 5, seed + 1)) * .95)
        return c
    return g


def blob(f, cx, cy, rx, ry, c1, c2, seed, rough=.35):
    """A ragged mass such as a tree's canopy or blossom."""
    c1, c2 = col(c1), col(c2)

    def g(x, y):
        e = math.hypot((x - cx) / rx, (y - cy) / ry)
        if e > 1 + rough or e > 1 + (fbm(x / 50, y / 50, seed, 3) - .5) * 2 * rough:
            return f(x, y)
        return lerp(c2, c1, smooth(.35, .7, fbm(x / 30, y / 30, seed + 1, 3)))
    return g


def lines(f, polys, c, glow_c=None, glow_w=30):
    """Polylines [(points, width)]: branches, trunks, lightning."""
    c = col(c)
    gc = col(glow_c) if glow_c else None
    segs = []
    for pts, w in polys:
        for (ax, ay), (bx, by) in zip(pts, pts[1:]):
            segs.append((ax, ay, bx, by, w / 2, min(ax, bx) - 200, max(ax, bx) + 200, min(ay, by) - 200, max(ay, by) + 200))

    def g(x, y):
        best, inside = 1e9, False
        for ax, ay, bx, by, hw, x0, x1, y0, y1 in segs:
            if x < x0 or x > x1 or y < y0 or y > y1:
                continue
            dx, dy = bx - ax, by - ay
            t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy or 1)))
            d = math.hypot(x - ax - t * dx, y - ay - t * dy)
            best = min(best, d)
            inside = inside or d < hw
        if inside:
            return c
        base = f(x, y)
        return add(base, gc, math.exp(-best / glow_w) * .8) if gc and best < 1e8 else base
    return g


def aurora(f, base_y, height, bottom, top, seed, amt=1.0):
    """Curtains of light hanging from a wavy lower edge."""
    cb, ct = col(bottom), col(top)

    def g(x, y):
        c = f(x, y)
        bl = base_y + (fbm(x / 400, .3, seed, 3) - .5) * 180
        u = (bl - y) / height
        if u < -.1 or u > 1.3:
            return c
        env = smooth(-.08, .04, u) * smooth(1.25, .3, u)
        xs = x + (fbm(x / 300, y / 500, seed + 3) - .5) * 240
        cur = smooth(.42, .78, fbm(xs / 75, y / 700, seed + 5, 4))
        k = env * (cur * .9 + .25 * math.exp(-((u - .03) / .05) ** 2))
        return add(c, lerp(cb, ct, min(1.0, max(0.0, u))), k * amt)
    return g


# ---------------------------------------------------------------- shapes of the land

def ridge_h(base, amp, scale, seed):
    return lambda x: base - amp * ridged(x / scale, seed)


def hill_h(base, amp, scale, seed):
    return lambda x: base - amp * (fbm(x / scale, .5, seed, 3) - .5) * 2.2


def mesa_h(base, amp, scale, seed, step=.18):
    return lambda x: base - amp * round(fbm(x / scale, .5, seed, 4) ** 1.2 / step) * step * 1.8


def island_h(cx, w, base, amp, seed):
    def h(x):
        u = 1 - ((x - cx) / w) ** 2
        return base - amp * u * (.7 + .6 * fbm(x / 90, .5, seed, 3)) if u > 0 else H + 1
    return h


def cone_h(cx, top, half, crater):
    def h(x):
        dx = abs(x - cx)
        if dx < crater:
            return top + 14 * (1 - (dx / crater) ** 2)
        return top + 540 * ((dx - crater) / half) ** 1.5
    return h


def pines_h(base, hmin, hmax, cell, seed):
    def h(x):
        k, best = math.floor(x / cell), 0.0
        for j in (k - 1, k, k + 1):
            cx = (j + .5 + (_h(j, 1, seed) - .5) * .6) * cell
            th = hmin + (hmax - hmin) * _h(j, 2, seed)
            u = 1 - abs(x - cx) / (th * .22)
            if u > 0:
                v = th * u
                best = max(best, v * (.86 + .14 * ((v / th * 4) % 1)))  # tiers of branches
        return base - best
    return h


def bumps_h(base, rmin, rmax, cell, seed, lift=40):
    """A canopy of round crowns."""
    def h(x):
        k, best = math.floor(x / cell), 0.0
        for j in range(k - 2, k + 3):
            cx = (j + _h(j, 1, seed)) * cell
            r = rmin + (rmax - rmin) * _h(j, 2, seed)
            dx = x - cx
            if abs(dx) < r:
                best = max(best, math.sqrt(r * r - dx * dx) * .8 + r * .4 * _h(j, 3, seed))
        return base - best - (fbm(x / 400, .5, seed, 2) - .5) * lift
    return h


def skyline_h(base, hmin, hmax, wmin, wmax, seed):
    r, xs, x = Rng(seed), [], -20.0
    while x < W + 40:
        w = wmin + r() * (wmax - wmin)
        xs.append((x + w, base - (hmin + r() * (hmax - hmin))))
        x += w

    def h(x):
        for right, top in xs:
            if x < right:
                return top
        return base
    return h


def windows(seed, colours, chance=.3):
    cs = [col(c) for c in colours]

    def shade(x, y, d, c):
        if d < 18 or x % 20 > 10 or y % 26 > 14:
            return c
        i, j = math.floor(x / 20), math.floor(y / 26)
        if _h(i, j, seed) < chance:
            return lerp(c, cs[int(_h(i, j, seed + 1) * len(cs))], .9)
        return c
    return shade


def foliage(colours, seed, amt=.6, sx=70, sy=50):
    st = [(k / (len(colours) - 1), col(c)) for k, c in enumerate(colours)]

    def shade(x, y, d, c):
        return lerp(c, grad(st, fbm(x / sx, y / sy, seed)), amt * smooth(400, 0, d))
    return shade


# ---------------------------------------------------------------- brush direction

def drift(amt=1.0, seed=7):
    return lambda x, y: (fbm(x / 500, y / 220, seed) - .5) * amt


def swirl(seed=21, k=1.6, s=520):
    return lambda x, y: fbm(x / s, y / s, seed) * math.tau * k


def upright(lean=0.0, seed=5):
    return lambda x, y: math.pi / 2 + lean + (fbm(x / 300, y / 300, seed) - .5) * .5


def split(y0, above, below):
    return lambda x, y: above(x, y) if y < y0 else below(x, y)


P3 = [(22, 34, 5, 1, 1), (10, 22, 6, .2, .9), (4, 12, 6, .04, .9)]


def done(f, flow, seed, n_stars=0, ymax=H, test=lambda x, y: True, **kw):
    return paint(f, flow, seed, P3, star_field(seed, n_stars, ymax, test), **kw)


# ---------------------------------------------------------------- space

def space(bg, layers, seed, core=None, lanes=.85, k=1.6, n=260, lane_scale=170):
    f = nebula(flat(bg), layers, lanes, lane_scale, seed)
    if core:
        f = glow(f, *core)
    return done(f, swirl(seed, k), seed, n)


def nebula_drift():
    return space('#05030c', [('#e0407a', 430, .85, 3), ('#3a6cf0', 320, .75, 58)], 31, (880, 480, 260, '#ffc8ec', .6))


def crimson_veil():
    return space('#080204', [('#d02838', 420, .9, 5), ('#ff8a3a', 300, .5, 12), ('#6a1030', 600, .6, 40)], 41, (700, 460, 240, '#ffb090', .5))


def emerald_cloud():
    return space('#020806', [('#1fbf7a', 440, .85, 7), ('#2a8cc0', 330, .6, 19)], 51, (820, 500, 260, '#b8ffd8', .45))


def golden_dust():
    return space('#070503', [('#e0a83a', 420, .85, 9), ('#ff7030', 300, .45, 23), ('#7a5aa0', 520, .35, 31)], 61, (760, 440, 260, '#fff0c0', .5))


def ice_nebula():
    return space('#02060c', [('#3ab0f0', 420, .85, 11), ('#a8e8ff', 260, .5, 27), ('#3050c0', 560, .5, 33)], 71, (800, 480, 240, '#e8f8ff', .55))


def violet_storm():
    return space('#050210', [('#8a3af0', 400, .9, 13), ('#e040c0', 300, .6, 29)], 81, (850, 520, 240, '#f0c8ff', .5), k=2.4)


def orion():
    return space('#04030a', [('#e83a50', 380, .8, 15), ('#3a70f0', 340, .75, 35), ('#f0a0d0', 220, .45, 45)], 91, (800, 500, 200, '#fff0f8', .9))


def rose_quartz():
    return space('#1a0e18', [('#f0a0c0', 460, .7, 17), ('#b8a0e8', 340, .55, 37)], 101, (800, 480, 320, '#ffe8f0', .4), lanes=.5)


def cotton_candy():
    return space('#120e22', [('#ff9ad0', 480, .75, 19), ('#8ad0ff', 360, .65, 39)], 111, (780, 460, 320, '#ffffff', .3), lanes=.45)


def smoke_ink():
    return space('#050507', [('#c8c8d0', 420, .7, 21), ('#606478', 280, .5, 41)], 121, lanes=.9, k=2.6)


def bioluminescence():
    return space('#020a10', [('#10c8c0', 420, .6, 23), ('#30f0a0', 200, .45, 43), ('#2050a0', 560, .5, 47)], 131, lanes=.9, n=420)


def milky_way():
    bg = '#04040a'
    inner = nebula(flat(bg), [('#f0e0d0', 260, .9, 61), ('#e0a070', 180, .5, 63), ('#7090f0', 420, .4, 65)], .95, 110, 67)

    def m(x, y):
        d = abs(y - (900 - .469 * x)) / 1.105
        return math.exp(-(d / 180) ** 2) * (.6 + .8 * fbm(x / 300, y / 300, 69))
    f = glow(masked(flat(bg), inner, m), 820, 520, 300, '#ffe0c0', .35)
    return done(f, lambda x, y: -.44 + (fbm(x / 300, y / 300, 7) - .5) * 1.2, 141, 420)


def andromeda():
    bg, cx, cy, ang = rgb('#030308'), 820, 500, -.38
    ca, sa = math.cos(ang), math.sin(ang)
    inner, outer, dust = rgb('#fff0d8'), rgb('#7aa0ff'), rgb('#120a10')

    def f(x, y):
        dx, dy = x - cx, y - cy
        u, v = dx * ca + dy * sa, -dx * sa + dy * ca
        e = math.hypot(u / 560, v / 150)
        if e > 1.6:
            return bg
        arm = smooth(.4, .75, fbm(u / 120, v / 40, 71, 4)) * smooth(1.3, .3, e)
        c = add(bg, lerp(outer, inner, math.exp(-e * 3)), min(1.0, math.exp(-e * 2.6) * 1.2 + arm * .55))
        lane = smooth(.56, .68, fbm(u / 90, v / 25, 73)) * smooth(1.1, .35, e) * smooth(.05, .25, e)
        return lerp(c, dust, lane * .75)
    return done(f, lambda x, y: ang + (fbm(x / 300, y / 300, 75) - .5) * .8, 151, 300)


def supernova():
    bg, cx, cy = flat('#04020a'), 820, 480
    gas = nebula(bg, [('#5a3ac8', 380, .6, 83)], .6, 200, 84)
    hot, shell, core = rgb('#ff9a50'), rgb('#ff5a8a'), rgb('#fff6e0')

    def f(x, y):
        dx, dy = x - cx, y - cy
        d = math.hypot(dx, dy) + 1e-6
        streak = fbm(dx / d * 5 + 20, dy / d * 5 + 20, 81, 4)  # depends on the angle only: rays
        c = add(gas(x, y), hot, math.exp(-d / 260) * (.3 + streak) * .9)
        c = add(c, shell, math.exp(-((d - 330 - (streak - .5) * 120) / 40) ** 2) * .8 * smooth(.35, .6, fbm(x / 60, y / 60, 85)))
        return add(c, core, math.exp(-d / 70) * 1.2)
    return done(f, lambda x, y: math.atan2(y - cy, x - cx), 161, 220)


def eclipse():
    cx, cy, r = 1050, 400, 120
    base = nebula(flat('#030208'), [('#4a2a90', 480, .6, 91), ('#c05a3a', 360, .35, 93)], .8, 170, 95)
    moon, corona, warm = rgb('#040306'), rgb('#ffe2b8'), rgb('#ff9a60')

    def f(x, y):
        d = math.hypot(x - cx, y - cy)
        if d < r:
            return moon
        ray = fbm((x - cx) / d * 6 + 30, (y - cy) / d * 6 + 30, 97, 4)
        c = add(base(x, y), corona, math.exp(-(d - r) / (30 + 90 * ray)) * 1.1)
        return add(c, warm, math.exp(-(d - r) / 260) * .35)
    return done(f, swirl(171), 171, 280, test=lambda x, y: math.hypot(x - cx, y - cy) > r + 20)


def deep_field():
    base = nebula(flat('#03030a'), [('#3a3a8a', 520, .35, 101), ('#8a4a7a', 380, .25, 103)], .6, 200, 105)
    cols, cell = [rgb(c) for c in ('#ffe8c8', '#a8c0ff', '#ffb8a0', '#e8d0ff', '#fff4e0')], 64

    def f(x, y):
        c = base(x, y)
        kx, ky = math.floor(x / cell), math.floor(y / cell)
        for j in (kx - 1, kx, kx + 1):
            for i in (ky - 1, ky, ky + 1):
                if _h(j, i, 107) > .45:
                    continue
                gx, gy = (j + _h(j, i, 108)) * cell, (i + _h(j, i, 109)) * cell
                rr, a = 6 + _h(j, i, 110) * 16, _h(j, i, 111) * math.pi
                dx, dy = x - gx, y - gy
                u, v = dx * math.cos(a) + dy * math.sin(a), -dx * math.sin(a) + dy * math.cos(a)
                e = math.hypot(u / rr, v / (rr * (.35 + _h(j, i, 112) * .6)))
                if e < 1.6:
                    c = add(c, cols[int(_h(j, i, 113) * 5)], math.exp(-e * 2.2) * .9)
        return c
    return done(f, swirl(181), 181, 300)


def ringed_world():
    cx, cy, r, tilt = 1120, 380, 150, -.28
    base = nebula(flat('#04030a'), [('#3a4ab0', 480, .55, 121), ('#b05a8a', 380, .35, 123)], .8, 170, 125)
    ct, st = math.cos(tilt), math.sin(tilt)
    dark, light, rim, haze = rgb('#c87a4a'), rgb('#f0d0a0'), rgb('#ffe8c8'), rgb('#ffb880')

    def f(x, y):
        dx, dy = x - cx, y - cy
        u, v = dx * ct + dy * st, -dx * st + dy * ct
        e, d = math.hypot(u / (r * 2.1), v / (r * .42)), math.hypot(dx, dy)
        if .72 < e < 1.0 and not .84 < e < .87 and (v > 0 or d > r):
            return lerp(lerp(rgb('#a08870'), rim, fbm(e * 30, .5, 127, 3)), base(x, y), .15)
        if d < r:
            c = lerp(dark, light, fbm(x / 500, y / 16, 129, 4))
            lit = max(0.0, min(1.0, (-dx * .6 - dy * .5) / r * .7 + .6))
            k = .12 + .88 * (1 - (d / r) ** 2) ** .35 * lit
            return tuple(q * k for q in c)
        return add(base(x, y), haze, math.exp(-(d - r) / 25) * .5)
    return done(f, swirl(191), 191, 260, test=lambda x, y: math.hypot(x - cx, y - cy) > r + 10)


def lava_flow():
    crust, warm, hot, core, under = rgb('#120604'), rgb('#2a0e08'), rgb('#ff5a10'), rgb('#ffd060'), rgb('#ff3a00')

    def f(x, y):
        n = fbm(x / 260, y / 260, 141, 5)
        crack = (1 - abs(2 * fbm(x / 180 + n * 1.5, y / 180, 143, 4) - 1)) ** 7
        c = add(lerp(crust, warm, smooth(.3, .7, n)), hot, crack * 1.4)
        c = add(c, core, crack ** 3 * 1.2)
        return add(c, under, smooth(.55, .8, fbm(x / 400, y / 400, 145)) * .25)
    return done(f, swirl(201, 1.0), 201, 60, star_color='#ffb060')


def ocean_depths():
    f = sky((0, '#1a7a9a'), (.4, '#0a4060'), (1, '#020c18'))
    ray = rgb('#a8f0ff')
    g = lambda x, y: add(f(x, y), ray, smooth(.55, .8, fbm((x - y * .35) / 90, y / 1400, 211, 3)) * smooth(950, 0, y) * .35)
    return done(g, upright(-.34), 211, 180, star_color='#c8f4ff')


def aurora_veil():
    f = sky((0, '#020610'), (.7, '#061a24'), (1, '#0a2a30'))
    f = aurora(f, 760, 560, '#3affa0', '#a050ff', 221)
    f = aurora(f, 620, 380, '#2ad8ff', '#ff60c0', 223, .6)
    f = land(f, hill_h(930, 40, 400, 225), '#040a0e', '#010305')
    return done(f, split(900, upright(0, 226), drift(.6)), 221, 300, 880)


def sunset_haze():
    f = sky((0, '#3a1a50'), (.4, '#b0406a'), (.7, '#f08a5a'), (1, '#ffd090'))
    f = glow(f, 900, 800, 300, '#fff0c0', .7)
    f = clouds(f, '#ffc8a0', 231, '#8a3a6a', sx=600, sy=60)
    f = clouds(f, '#ffe0c0', 233, '#c05a70', sx=420, sy=40, lo=.6, amt=.7)
    return done(f, drift(1.1), 231, 60, 400)


def twilight_clouds():
    f = sky((0, '#0e1a40'), (.5, '#3a5a9a'), (.8, '#e0907a'), (1, '#ffc890'))
    f = glow(f, 400, 950, 300, '#ffd8a0', .6)
    f = clouds(f, '#ffd0b0', 241, '#2a3a6a', sx=500, sy=80, lo=.52)
    return done(f, drift(1.0), 241, 160, 450)


# ---------------------------------------------------------------- landscapes

def alpine_dawn():
    f = sky((0, '#1c1838'), (.33, '#4a2c5e'), (.52, '#a8506a'), (.64, '#f08a64'), (.72, '#ffc488'))
    f = disc(glow(f, 1050, 395, 210, '#ffd9a0', .65), 1050, 395, 40, '#fff3dc')
    f = clouds(f, '#ffd0a4', 303, '#9a5a80', y1=560)
    cols = [('#c08aa0', '#7a5a80'), ('#8a5a7e', '#4a3050'), ('#5a3654', '#2a1a34'), ('#3a2240', '#1a0e22'), ('#1c1024', '#0c060e')]
    for k in range(5):
        f = land(f, ridge_h(560 + k * 70, 250 - k * 40, 420 - k * 50, 40 + k), *cols[k],
                 rim='#ffb48e' if k < 2 else None, rim_a=.5, seed=k, shadow=('#2a1a3a', .35))
        if k < 4:
            f = mist(f, 610 + k * 70, 40, '#f2a48e', 90 + k, .45)
    return done(f, drift(1.3), 301, 90, 330)


def misty_pines():
    f = sky((0, '#1a2a2c'), (.5, '#5a7a74'), (1, '#b8c8b8'))
    f = clouds(glow(f, 1200, 260, 300, '#f0fff4', .35), '#d8e8e0', 311, '#6a8480', y1=520, amt=.6)
    for k in range(5):
        t = k / 4
        f = land(f, pines_h(560 + k * 90, 90 + k * 50, 200 + k * 90, 50 + k * 28, 312 + k),
                 mixh('#8aa49a', '#06100c', t ** .8), mixh('#6a8a80', '#020604', t ** .8), tex='#2a4a3a', tex_a=.25, seed=k)
        if k < 4:
            f = mist(f, 590 + k * 90, 55, '#d8e8e0', 320 + k, .7 - .1 * k)
    return done(f, split(600, drift(.8), upright(0, 9)), 311)


def desert_dunes():
    f = sky((0, '#3a1e40'), (.4, '#b0506a'), (.65, '#f09060'), (.8, '#ffd090'))
    f = disc(glow(f, 560, 580, 260, '#fff0c8', .8), 560, 580, 70, '#fff4dc')
    f = clouds(f, '#ffc890', 323, '#8a3a5a', y1=520, amt=.7)
    for k in range(5):
        t = k / 4
        f = land(f, hill_h(610 + k * 80, 70 + k * 20, 260 + k * 60, 322 + k), mixh('#f8c898', '#8a3a20', t ** .8),
                 mixh('#d08a6a', '#3a1008', t), rim='#fff0c8', rim_a=.6, shadow=('#4a1a3a', .75),
                 tex='#ffd0a0', tex_a=.2, tex_s=(160, 8), seed=k)
    return done(f, drift(.6), 321, 40, 260)


def ocean_sunset():
    f = sky((0, '#1c1440'), (.35, '#6a3a7a'), (.55, '#e0706a'), (.62, '#ffb070'))
    f = disc(glow(f, 800, 600, 260, '#ffd8a0', .8), 800, 590, 60, '#fff0d0')
    f = clouds(f, '#ffb890', 332, '#6a3a6a', y1=560)
    f = water(f, 620, '#5a3050', '#0c0614', 333, refl=.5, glint=(800, 70, '#ffc890'))
    return done(f, drift(.5), 331, 20, 200)


def moonlit_sea():
    mx, my = 1110, 270
    f = sky((0, '#04081a'), (.4, '#101e46'), (.62, '#55658f'))
    f = clouds(glow(f, mx, my, 190, '#8aa8ff', .55), '#cfd8f6', 12, '#3a4878', sx=650, sy=45, y1=600, amt=.8)
    f = disc(f, mx, my, 50, '#f6f8ff', '#cfd8f0', 5)
    f = water(f, 620, '#0e1838', '#02040b', 343, refl=.25, glint=(mx, 50, '#e6edff'))
    return done(f, drift(.5), 341, 230, 560, lambda x, y: math.hypot(x - mx, y - my) > 140)


def lavender_fields():
    f = sky((0, '#2a2050'), (.5, '#8a6aa8'), (.8, '#f0b0a8'), (1, '#ffd8b8'))
    f = clouds(glow(f, 1150, 600, 240, '#ffe0c0', .6), '#ffd8d8', 353, '#7a5a9a', y1=560)
    f = land(f, hill_h(600, 30, 500, 352), '#8a78a8', '#6a5a8a')
    f = mist(f, 640, 30, '#f0d0e0', 354, .5)
    green, bloom = rgb('#2a4a30'), rgb('#c08ae8')

    def rows(x, y, d, c):
        stripe = .5 + .5 * math.cos((x - 800) / (y - 630) * 40)  # rows meeting at the horizon
        c = lerp(green, c, smooth(.25, .55, stripe))
        return lerp(c, bloom, smooth(.55, .8, fbm(x / 14, y / 10, 356)) * .5 * stripe)
    f = land(f, hill_h(680, 14, 700, 355), '#8a5ac0', '#3a1a5a', depth=360, shade=rows)
    return done(f, split(680, drift(.8), lambda x, y: math.atan2(y - 630, x - 800)), 351, 20, 300)


def tropical_lagoon():
    f = sky((0, '#1d5a9a'), (.5, '#5aa0d0'), (.8, '#e8c8a8'), (1, '#ffe0c0'))
    f = clouds(f, '#ffffff', 362, '#8aa0c0', sx=300, sy=90, y1=580, lo=.56)
    f = land(f, island_h(1050, 340, 625, 110, 363), '#2a6a4a', '#0e3028', tex='#5aa05a', tex_a=.35, seed=363)
    trunk = [(1000, 560), (1010, 470), (1030, 390), (1060, 330)]
    fronds = [([(1060, 330), (1060 + dx, 330 + dy)], 9) for dx, dy in [(-110, 20), (-80, 60), (100, 25), (80, 70), (10, -60), (-40, -40), (60, -40)]]
    f = lines(f, [(trunk, 14)] + fronds, '#123020')
    f = water(f, 620, '#3ac0c0', '#05506a', 364, refl=.35, glint=(300, 60, '#fff4d8'))
    return done(f, drift(.7), 361)


def volcano():
    f = sky((0, '#0a0204'), (.6, '#3a0a0a'), (1, '#7a1a10'))
    f = clouds(f, '#6a3428', 372, '#1a0808', sx=400, sy=120, y1=700, amt=.9)
    f = glow(f, 800, 430, 200, '#ff7030', .8)
    f = land(f, ridge_h(780, 120, 300, 373), '#2a0a08', '#140404')
    hot, core = rgb('#ff6a20'), rgb('#ffe080')

    def lava(x, y, d, c):
        c = add(c, hot, math.exp(-math.hypot(x - 800, y - 445) / 40))
        for k, off in enumerate((-40, 10, 60)):
            lx = 800 + off + (y - 440) * off / 150 + (fbm(y / 80, k, 375) - .5) * 90
            v = math.exp(-((x - lx) / (4 + (y - 440) * .02)) ** 2) * smooth(720 + k * 80, 600 + k * 80, y)
            c = add(add(c, hot, v * 1.2), core, v ** 3)
        return c
    f = land(f, cone_h(800, 440, 560, 60), '#2a0c08', '#080202', tex='#3a1a10', seed=376, shade=lava)
    f = land(f, hill_h(930, 30, 300, 377), '#0a0303', '#030000')
    return done(f, drift(.9), 371, 140, 760, star_color='#ffb060')


def glacier_bay():
    f = sky((0, '#1a3a6a'), (.5, '#5a8ac0'), (1, '#c8e0f0'))
    f = clouds(f, '#ffffff', 382, '#7a90b0', y1=520)
    for k, (top, bot) in enumerate([('#e8f2ff', '#7a98b8'), ('#a8c4e0', '#3a5a7a'), ('#5a7898', '#14283c')]):
        f = land(f, ridge_h(600 + k * 60, 300 - k * 70, 380 - k * 60, 383 + k), top, bot, depth=260,
                 shadow=('#3a5a80', .4), seed=k)
    f = mist(f, 800, 25, '#e0f0ff', 387, .5)
    f = water(f, 820, '#3a6080', '#081828', 388, refl=.55)
    return done(f, drift(.9), 381)


def autumn_hills():
    f = sky((0, '#3a2048'), (.5, '#c0604a'), (.8, '#f8b060'), (1, '#ffe0a0'))
    f = clouds(glow(f, 1100, 640, 260, '#fff0c0', .7), '#ffd0a0', 393, '#8a3a4a', y1=560)
    for k in range(6):
        t = k / 5
        f = land(f, bumps_h(580 + k * 75, 30 + k * 10, 60 + k * 18, 60 + k * 25, 392 + k), mixh('#e0a890', '#3a0e06', t ** .7),
                 mixh('#c08878', '#140402', t ** .7), depth=200, rim='#ffd0a0', rim_a=.5 * (1 - t), seed=k,
                 shade=foliage(['#8a1808', '#d04a10', '#f09a20', '#a02810'], 400 + k, .7 * t ** 1.5))
        if k < 4:
            f = mist(f, 610 + k * 75, 35, '#ffd8b0', 410 + k, .6)
    return done(f, drift(1.0), 391)


def rainforest_haze():
    f = sky((0, '#0a1a14'), (.5, '#2a4a3a'), (1, '#7a9a80'))
    f = clouds(glow(f, 800, 200, 420, '#e0ffe8', .3), '#c8e0d0', 403, '#3a5a48', y1=500, amt=.6)
    for k in range(6):
        t = k / 5
        f = land(f, bumps_h(520 + k * 82, 30 + k * 12, 70 + k * 20, 70 + k * 22, 402 + k), mixh('#9ab8a4', '#04100a', t ** .7),
                 mixh('#6a8a78', '#010402', t ** .7), depth=220, seed=k, shade=foliage(['#0e3a14', '#2a6a28', '#5a9a3a'], 420 + k, .6 * t ** 1.5))
        if k < 5:
            f = mist(f, 560 + k * 82, 50, '#d8eee0', 410 + k, .75 - .1 * k)
    return done(f, drift(.8), 401)


def canyon_dusk():
    f = sky((0, '#2a1438'), (.5, '#b04a40'), (.8, '#f09050'), (1, '#ffc880'))
    f = clouds(glow(f, 400, 620, 260, '#ffd8a0', .6), '#ffc090', 412, '#6a2a3a', y1=520)
    for k in range(4):
        t = k / 3
        f = land(f, mesa_h(620 + k * 100, 380 - k * 60, 380 - k * 60, 413 + k), mixh('#d07a5a', '#4a1408', t),
                 mixh('#a05040', '#1a0604', t), rim='#ffb080', rim_a=.4 * (1 - t), tex='#f0a070', tex_a=.25,
                 tex_s=(220, 7), seed=k, shadow=('#4a1820', .4))
        if k < 3:
            f = mist(f, 680 + k * 100, 35, '#ffc8a0', 420 + k, .4)
    return done(f, drift(.6), 411, 30, 220)


def snowy_peaks():
    mx, my = 400, 220
    f = sky((0, '#02040c'), (.45, '#0a1a38'), (.62, '#2a4068'))
    f = clouds(f, '#7a8ab0', 422, '#1a2440', sx=600, sy=45, y1=420, amt=.5)
    f = disc(glow(f, mx, my, 170, '#c8d8ff', .5), mx, my, 40, '#f0f4ff', '#d8e0f0', 3)
    cols = [('#c8d4ec', '#6a7a9a'), ('#8a9abc', '#3a4a68'), ('#5a6a8a', '#1e2840'), ('#323e5a', '#0e1424'), ('#141a2a', '#04060c')]
    for k in range(5):
        f = land(f, ridge_h(560 + k * 70, 260 - k * 40, 420 - k * 50, 423 + k), *cols[k],
                 rim='#f4f8ff' if k < 3 else None, rim_a=.7, seed=k, shadow=('#1a2440', .45))
        if k < 4:
            f = mist(f, 610 + k * 70, 40, '#8a9ac0', 430 + k, .4)
    return done(f, drift(1.1), 421, 280, 520, lambda x, y: math.hypot(x - mx, y - my) > 80)


def cherry_blossom():
    f = sky((0, '#3a2048'), (.5, '#c07090'), (.85, '#ffc0c8'), (1, '#ffe0e0'))
    f = clouds(glow(f, 800, 640, 260, '#fff0f0', .6), '#ffe0e8', 433, '#9a5a80', y1=600)
    f = land(f, hill_h(700, 40, 500, 434), '#b07090', '#8a5070')
    f = mist(f, 740, 35, '#ffe0ea', 435, .5)
    f = land(f, hill_h(820, 30, 400, 436), '#7a3a60', '#2a1020', tex='#c06080', seed=436)
    branch = [([(-20, 360), (160, 280), (300, 200), (560, 80)], 22), ([(180, 270), (260, 320), (380, 310)], 10),
              ([(1620, 320), (1460, 250), (1340, 180), (1120, 70)], 20), ([(1430, 240), (1360, 300), (1250, 290)], 9)]
    f = lines(f, branch, '#2a1020')
    f = blob(f, 240, 70, 470, 230, '#ffd0e0', '#c04a7a', 437)
    f = blob(f, 1430, 40, 430, 220, '#ffd0e0', '#c04a7a', 438)
    return done(f, swirl(439, .5), 431, 120, H, star_color='#ffd0e0')


def storm_plains():
    f = sky((0, '#0a0e18'), (.6, '#3a4458'), (1, '#7a8090'))
    f = clouds(f, '#8a92a8', 442, '#141a26', sx=500, sy=110, lo=.45, amt=.95, y1=720)
    f = lines(f, [([(1120, 120), (1090, 260), (1130, 270), (1080, 430), (1120, 440), (1060, 600), (1075, 740)], 3)],
              '#f4f6ff', '#9ab0ff', 18)
    f = land(f, hill_h(740, 30, 400, 443), '#3a4048', '#262c34')
    f = mist(f, 770, 25, '#8a90a0', 444, .5)
    f = land(f, lambda x: 800, '#4a5038', '#0a0c08', depth=200, tex='#8a9060', tex_a=.35, tex_s=(200, 6), seed=445)
    return done(f, split(800, drift(1.4), drift(.2)), 441)


def golden_wheat():
    f = sky((0, '#2a2a50'), (.45, '#a07080'), (.75, '#f8c080'), (1, '#fff0c0'))
    f = disc(glow(f, 500, 680, 300, '#fff4d0', .85), 500, 680, 55, '#fffae8')
    f = clouds(f, '#ffe0b0', 452, '#7a5a7a', y1=600)
    f = land(f, hill_h(690, 26, 500, 453), '#8a7088', '#6a5070')
    f = mist(f, 715, 25, '#ffe8c8', 454, .5)
    light, dark = rgb('#ffd890'), rgb('#6a3a10')
    f = land(f, hill_h(730, 10, 600, 455), '#d09848', '#7a4a18', depth=270,
             shade=lambda x, y, d, c: lerp(c, lerp(dark, light, fbm(x / 6, y / 40, 456, 3)), .55))
    return done(f, split(730, drift(.9), upright(.1)), 451)


def lake_reflection():
    f = sky((0, '#1a1a40'), (.5, '#6a5a90'), (.82, '#f0a0a0'))
    f = clouds(glow(f, 950, 640, 240, '#ffd8c8', .55), '#ffd0d0', 462, '#4a3a70', y1=540)
    for k, (top, bot) in enumerate([('#9a8ab8', '#5a4a78'), ('#5a4a78', '#2a1e44'), ('#2e2448', '#120c22')]):
        f = land(f, ridge_h(540 + k * 60, 260 - k * 60, 380 - k * 50, 463 + k), top, bot, depth=240, seed=k,
                 shadow=('#2a2048', .35), rim='#ffc0b0' if k == 0 else None, rim_a=.4)
    f = water(f, 700, '#6a5888', '#120c22', 467, refl=.7, glint=(950, 50, '#ffc8b8'))
    f = mist(f, 705, 20, '#ffe0e0', 468, .5)
    return done(f, drift(.6), 461, 60, 300)


def rolling_meadows():
    f = sky((0, '#2a5a9a'), (.5, '#7aa8d0'), (.85, '#f8e0c0'))
    f = clouds(f, '#ffffff', 473, '#8a9ab8', sx=320, sy=90, y1=560, lo=.55)
    for k in range(5):
        t = k / 4
        f = land(f, hill_h(600 + k * 80, 60, 400 + k * 60, 472 + k), mixh('#9ab898', '#2a5a20', t), mixh('#6a8a68', '#0a2008', t),
                 seed=k, shade=foliage(['#3a6a20', '#7aa040', '#b8c860'], 480 + k, .45 * (.3 + t), 120, 40))
        if k < 2:
            f = mist(f, 640 + k * 80, 25, '#f0f0e0', 490 + k, .4)
    return done(f, drift(.8), 471)


def savanna_sunset():
    f = sky((0, '#2a1020'), (.4, '#a03a30'), (.65, '#f08030'), (.8, '#ffc060'))
    f = disc(glow(f, 900, 640, 330, '#ffe0a0', .9), 900, 640, 140, '#fff0c8', '#ffd890', 7)
    f = clouds(f, '#ffb060', 482, '#5a1a18', sy=50, y1=560, amt=.7)
    f = mist(f, 760, 30, '#ffb070', 483, .5)
    f = land(f, hill_h(790, 10, 500, 484), '#2a0c06', '#0a0302')
    ink = '#160604'
    trees = [(260, 790, 260), (1180, 790, 340), (1430, 790, 200), (700, 790, 150)]
    f = lines(f, [([(x, b), (x - .02 * s, b - .5 * s), (x - .2 * s, b - .72 * s)], .06 * s) for x, b, s in trees]
              + [([(x - .01 * s, b - .5 * s), (x + .2 * s, b - .74 * s)], .045 * s) for x, b, s in trees], ink)
    for x, b, s in trees:
        f = blob(f, x, b - .78 * s, .5 * s, .1 * s, ink, '#2a0c08', 485 + x, .25)
    return done(f, drift(.6), 481)


def arctic_tundra():
    f = sky((0, '#020810'), (1, '#0a2030'))
    f = aurora(f, 600, 480, '#3aff9a', '#9a50ff', 492)
    f = land(f, ridge_h(720, 90, 300, 493), '#1a2a38', '#0e1824')
    f = land(f, hill_h(790, 24, 600, 494), '#4a6a88', '#0a141c', tex='#8aa8c0', tex_a=.25, tex_s=(200, 10), seed=494,
             shade=lambda x, y, d, c: add(c, rgb('#1a6a4a'), .25 * math.exp(-d / 60)))
    return done(f, split(700, upright(0, 3), drift(.3)), 491, 260, 700)


def neon_city():
    f = sky((0, '#0a0418'), (.45, '#2a0a48'), (.75, '#a0307a'), (.9, '#ff7aa0'))
    f = clouds(f, '#d060b0', 502, '#200830', sy=60, y1=560, amt=.6)
    f = land(f, skyline_h(860, 180, 420, 50, 120, 503), '#3a1858', '#1a0830', shade=windows(504, ['#a080d0', '#ff80c0'], .18))
    f = mist(f, 800, 50, '#d050c0', 505, .5)
    f = land(f, skyline_h(900, 140, 380, 70, 160, 506), '#0a0414', '#030108',
             shade=windows(507, ['#ffd080', '#80e0ff', '#ff80c0', '#fff2d0'], .3))
    f = glow(glow(f, 500, 880, 260, '#ff60c0', .45), 1150, 900, 240, '#40d0ff', .4)
    f = water(f, 900, '#1a0a30', '#05020c', 508, refl=.55)
    return done(f, drift(.3), 501, 60, 300)


def forest_mist():
    f = sky((0, '#030a08'), (.5, '#0e2a20'), (1, '#3a5a48'))
    f = glow(f, 1250, 230, 200, '#d8f0e0', .45)
    f = disc(f, 1250, 230, 30, '#eef8f0')
    for k in range(5):
        t = k / 4
        f = land(f, bumps_h(560 + k * 95, 25 + k * 10, 60 + k * 20, 60 + k * 22, 512 + k), mixh('#3a5a48', '#030a06', t ** .8),
                 mixh('#2a4a38', '#010402', t ** .8), seed=k)
        f = mist(f, 600 + k * 95, 55, '#a8c8b8', 520 + k, .7 - .1 * k)
    return done(f, drift(.9), 511, 120, 500)


def northern_lights():
    f = sky((0, '#020610'), (1, '#0a2028'))
    f = aurora(f, 560, 460, '#3affb0', '#ff50c0', 532)
    f = land(f, ridge_h(620, 220, 340, 533), '#1a2a3a', '#060c12', snow=('#5a7088', 480), seed=533)
    f = water(f, 700, '#0a1820', '#02060a', 534, refl=.6)
    return done(f, split(690, upright(0, 3), drift(.4)), 531, 260, 600)


SCENES = {
    'nebula-drift': nebula_drift, 'crimson-veil': crimson_veil, 'emerald-cloud': emerald_cloud, 'golden-dust': golden_dust,
    'ice-nebula': ice_nebula, 'violet-storm': violet_storm, 'orion': orion, 'milky-way': milky_way, 'andromeda': andromeda,
    'supernova': supernova, 'eclipse': eclipse, 'aurora-veil': aurora_veil, 'northern-lights': northern_lights,
    'sunset-haze': sunset_haze, 'twilight-clouds': twilight_clouds, 'ocean-depths': ocean_depths, 'rose-quartz': rose_quartz,
    'cotton-candy': cotton_candy, 'smoke-ink': smoke_ink, 'lava-flow': lava_flow, 'bioluminescence': bioluminescence,
    'deep-field': deep_field, 'forest-mist': forest_mist, 'ringed-world': ringed_world,
    'alpine-dawn': alpine_dawn, 'misty-pines': misty_pines, 'desert-dunes': desert_dunes, 'ocean-sunset': ocean_sunset,
    'moonlit-sea': moonlit_sea, 'lavender-fields': lavender_fields, 'tropical-lagoon': tropical_lagoon, 'volcano': volcano,
    'glacier-bay': glacier_bay, 'autumn-hills': autumn_hills, 'rainforest-haze': rainforest_haze, 'canyon-dusk': canyon_dusk,
    'snowy-peaks': snowy_peaks, 'cherry-blossom': cherry_blossom, 'storm-plains': storm_plains, 'golden-wheat': golden_wheat,
    'lake-reflection': lake_reflection, 'rolling-meadows': rolling_meadows, 'savanna-sunset': savanna_sunset,
    'arctic-tundra': arctic_tundra, 'neon-city': neon_city,
}


def render(name):
    svg = SCENES[name]()
    return name, svg, paint.strokes, paint.ground, paint.palette


def main():
    from multiprocessing import Pool
    out = pathlib.Path(__file__).parent.parent / 'backgrounds'
    names = sys.argv[1:] or list(SCENES)
    out.mkdir(exist_ok=True)
    bad = []
    pal_file = out / 'palettes.json'
    palettes = json.loads(pal_file.read_text()) if pal_file.exists() else {}
    with Pool() as pool:
        for name, svg, strokes, ground, pal in pool.imap_unordered(render, names):
            palettes[name] = pal
            n = rewritten_len(svg)
            (out / f'{name}.svg').write_text(svg, encoding='utf-8')
            (out / f'{name}.json').write_text(json.dumps(ground, separators=(',', ':')), encoding='utf-8')
            print(f'{name:18} {len(svg):>7} chars, ~{n:>7} rewritten, {strokes} strokes', flush=True)
            if '<image' in svg or n > MAX_REWRITTEN or len(svg) > MAX_RAW:
                bad.append(name)
    pal_file.write_text(json.dumps(dict(sorted(palettes.items())), indent=1) + '\n', encoding='utf-8')
    if bad:
        sys.exit('Too big or not pure vector: ' + ', '.join(bad))


if __name__ == '__main__':
    main()
