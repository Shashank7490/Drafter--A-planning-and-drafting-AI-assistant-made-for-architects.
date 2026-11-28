"""Plot geometry: per-edge setbacks and the best rectangular footprint inside a simple plot polygon.
Exact for convex plots; concave (L-shaped) plots are approximated. Rooms stay rectilinear."""
import math
from shapely import affinity
from shapely.geometry import LineString, Polygon, box


def site(pts, front, rear, side, street_edge=None):
    """-> (plot polygon rotated so the street edge is horizontal at the bottom, buildable polygon, edge roles)."""
    n = len(pts); mid = lambda i: ((pts[i][0] + pts[(i + 1) % n][0]) / 2, (pts[i][1] + pts[(i + 1) % n][1]) / 2)
    fi = street_edge if street_edge is not None else max(range(n), key=lambda i: mid(i)[1])
    p, q = pts[fi], pts[(fi + 1) % n]
    poly = affinity.rotate(Polygon(pts), -math.degrees(math.atan2(q[1] - p[1], q[0] - p[0])), origin=p)
    if poly.representative_point().y > p[1]: poly = affinity.rotate(poly, 180, origin=p)
    x0, y0, _, _ = poly.bounds; poly = affinity.translate(poly, -x0, -y0)
    c2 = list(poly.exterior.coords); fy = c2[fi][1]
    ri = max((i for i in range(n) if i != fi), key=lambda i: abs((c2[i][1] + c2[i + 1][1]) / 2 - fy))
    roles = ["SIDE"] * n; roles[fi] = "FRONT"; roles[ri] = "REAR"
    sb = [{"FRONT": front, "REAR": rear, "SIDE": side}[r] for r in roles]
    build, c, big = poly, poly.representative_point(), 1000
    for i in range(n):  # keep only the half-plane inside each edge, offset by that edge's setback
        (ax, ay), (bx, by) = c2[i], c2[i + 1]; L = math.hypot(bx - ax, by - ay); ux, uy = (bx - ax) / L, (by - ay) / L
        nx, ny = -uy, ux
        if (c.x - ax) * nx + (c.y - ay) * ny < 0: nx, ny = -nx, -ny
        a = (ax + nx * sb[i] - ux * big, ay + ny * sb[i] - uy * big); b = (bx + nx * sb[i] + ux * big, by + ny * sb[i] + uy * big)
        build = build.intersection(Polygon([a, b, (b[0] + nx * big, b[1] + ny * big), (a[0] + nx * big, a[1] + ny * big)]))
    if build.geom_type != "Polygon" and not build.is_empty:
        build = max((g for g in getattr(build, "geoms", []) if g.geom_type == "Polygon"), key=lambda g: g.area, default=Polygon())
    return poly, build, roles


def footprint(build, bw=None, bd=None, step=.25):
    """-> ((x, y, w, d), exact). Requested size if it fits (front-most, centred), else the largest inscribed rectangle."""
    x0, y0, x1, y1 = build.bounds; g = build.buffer(1e-6); best = None
    if bw and bd:
        for j in range(max(0, int((y1 - y0 - bd) / step)) + 1):
            for i in range(max(0, int((x1 - x0 - bw) / step)) + 1):
                x, y = x0 + i * step, y0 + j * step
                if g.contains(box(x, y, x + bw, y + bd)):
                    k = (y + bd, -abs(x + bw / 2 - (x0 + x1) / 2))
                    if best is None or k > best[0]: best = (k, (x, y, bw, bd))
        if best: return tuple(round(v, 2) for v in best[1]), True
    xs = [x0 + i * .5 for i in range(int((x1 - x0) / .5) + 1)]; iv = []
    for x in xs:
        s = build.intersection(LineString([(x, y0 - 1), (x, y1 + 1)]))
        segs = [z for z in ([s] if s.geom_type == "LineString" else list(getattr(s, "geoms", []))) if z.geom_type == "LineString" and not z.is_empty]
        iv.append((lambda b: (b[1], b[3]))(max(segs, key=lambda z: z.length).bounds) if segs else None)
    for i in range(len(xs)):
        lo, hi = -1e9, 1e9
        for j in range(i, len(xs)):
            if iv[j] is None: break
            lo, hi = max(lo, iv[j][0]), min(hi, iv[j][1])
            if hi - lo <= 0: break
            a = (xs[j] - xs[i]) * (hi - lo)
            if best is None or a > best[0]: best = (a, (xs[i], lo, xs[j] - xs[i], hi - lo))
    if not best: return None, False
    x, y, w, h = best[1]; cx, cy = math.ceil(x * 10 - 1e-9) / 10, math.ceil(y * 10 - 1e-9) / 10   # snap inward to 0.1 m
    return (cx, cy, math.floor((x + w - cx) * 10 + 1e-9) / 10, math.floor((y + h - cy) * 10 + 1e-9) / 10), False
