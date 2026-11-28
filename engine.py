"""Deterministic floor-plan engine. The LLM never draws: it only supplies a Spec.
Geometry, rule checks and SVG are produced here, so every plan is dimensionally exact."""
import random
from html import escape
from pydantic import BaseModel, Field

DESIGNS: list = []  # filled by the agent tool, read by the API

# type: (min area m2, min width m, max aspect ratio, habitable, wet) -- starter values, verify local code
RULES = {
 "living": (12, 3.0, 2.0, 1, 0), "dining": (8, 2.4, 2.0, 1, 0), "kitchen": (5, 1.8, 2.3, 1, 1),
 "bedroom": (9.5, 2.7, 1.8, 1, 0), "master_bedroom": (12, 3.0, 1.8, 1, 0), "study": (7, 2.1, 2.0, 1, 0),
 "bathroom": (3, 1.2, 2.3, 0, 1), "toilet": (1.8, 1.0, 2.6, 0, 1), "utility": (3, 1.2, 2.6, 0, 1),
 "pooja": (2, 1.2, 2.0, 0, 0), "store": (3, 1.2, 2.6, 0, 0), "garage": (15, 2.7, 2.3, 0, 0),
 "hall": (6, 1.0, 20.0, 0, 0), "laundry": (1.8, 1.0, 2.6, 0, 1), "closet": (1.2, 0.8, 3.0, 0, 0), "stair": (5, 1.8, 3.2, 0, 0), "office": (10, 2.4, 2.0, 1, 0), "meeting": (12, 3.0, 2.0, 1, 0),
 "reception": (9, 2.4, 2.3, 1, 0), "shop": (15, 3.0, 2.5, 1, 0),
}
DEF = (6, 2.0, 2.5, 1, 0)
TRANSIT = {"living", "dining", "hall", "reception", "stair"}   # rooms people may walk through
SERVICE = {"bathroom", "toilet", "store", "utility", "pooja", "laundry"}


class Room(BaseModel):
    name: str = Field(description="unique name, e.g. 'Master Bedroom'")
    type: str = Field(description="one of: " + ", ".join(RULES) + " (or any other label)")
    area: float = Field(gt=0, description="target area in m2")
    adjacent_to: list[str] = Field(default=[], description="names of rooms it must share a wall with")


class Spec(BaseModel):
    title: str = "Residence"
    plot_w: float = Field(description="plot width in m (left-right); the street side is the bottom of the drawing")
    plot_d: float = Field(description="plot depth in m (street to back)")
    front: float = 3.0
    rear: float = 2.0
    side: float = 1.5
    rooms: list[Room]
    entry: str = Field(description="name of the room the main door opens into, on the street side")
    options: int = Field(default=3, ge=1, le=5)
    building_w: float | None = Field(default=None, description="requested building footprint width in m, if the user gave one")
    building_d: float | None = Field(default=None, description="requested building footprint depth in m, if the user gave one")
    assumptions: list[str] = Field(default=[], description="assumptions made because the user did not say")
    rear_door: str | None = None                          # room with a door to the rear garden
    upper: bool = False                                   # upper storey: entry is the stair, no street door
    anchors: dict[str, list[float]] = {}                  # room -> [x, y, w, h] to line up with the floor below


def env(s):  # building footprint x, y, w, h: front-aligned, centred side to side
    bx, by, bw, bh = s.side, s.rear, s.plot_w - 2 * s.side, s.plot_d - s.rear - s.front
    w, h = min(s.building_w or bw, bw), min(s.building_d or bh, bh)
    return bx + (bw - w) / 2, by + bh - h, w, h


def edge(a, b, eps=0.06):
    """Shared wall of two rects -> (kind, pos, lo, hi, side) or None; side=+1 if b is right/below a."""
    for sg, (p, q) in ((1, (a, b)), (-1, (b, a))):
        (px, py, pw, ph), (qx, qy, qw, qh) = p, q
        if abs(px + pw - qx) < eps:
            lo, hi = max(py, qy), min(py + ph, qy + qh)
            if hi - lo > eps: return ("v", qx, lo, hi, sg)
        if abs(py + ph - qy) < eps:
            lo, hi = max(px, qx), min(px + pw, qx + qw)
            if hi - lo > eps: return ("h", qy, lo, hi, sg)
    return None


def cut(rs, x, y, w, h, rng, out, force=None):  # random slicing floor plan: areas are respected exactly
    if len(rs) == 1:
        out[rs[0][0]] = (x, y, w, h); return
    tot = sum(a for _, a in rs); target = tot * rng.uniform(0.35, 0.65); c = 0; k = 1
    for j in range(1, len(rs)):
        c += rs[j - 1][1]; k = j
        if c >= target: break
    A, B = rs[:k], rs[k:]; f = sum(a for _, a in A) / tot
    if force == "v" or (force is None and (w >= h) == (rng.random() < 0.85)):
        d = round(w * f, 1); cut(A, x, y, d, h, rng, out, force); cut(B, x + d, y, w - d, h, rng, out, force)
    else:
        d = round(h * f, 1); cut(A, x, y, w, d, rng, out, force); cut(B, x, y + d, w, h - d, rng, out, force)


def front_band(areas, E, entry, rng):
    """Ground floor: the entry room sits in a full-width front band, so it always faces the street."""
    ex, ey, ew, eh = E; amap = dict(areas); tot = sum(amap.values())
    rest = [a for a in areas if a[0] != entry]; rng.shuffle(rest)
    band, cur, want = [(entry, amap[entry])], amap[entry], rng.uniform(.25, .5) * tot
    for r in rest[:]:
        if cur >= want: break
        band.append(r); rest.remove(r); cur += r[1]
    d = round(eh * cur / tot, 1); out = {}; rng.shuffle(band)
    cut(band, ex, ey + eh - d, ew, d, rng, out, "v")
    if rest: cut(rest, ex, ey, ew, eh - d, rng, out)
    return out


def carve(plan, host, members, amap, rng):
    """Cut attached rooms (en-suite bath, utility) out of their host room, so they are always adjacent to it."""
    x, y, w, h = plan[host]
    for m in members:
        best = None
        for along_w in (True, False):
            L = w if along_w else h; t = round(amap[m] / L, 1); asp = max(L, t) / min(L, t)
            if t >= 1.2 and t <= (h if along_w else w) - 2.0 and (best is None or asp < best[0]): best = (asp, along_w, t)
        if not best: return False
        _, along_w, t = best; end = rng.random() < .5
        if along_w: plan[m] = (x, y + h - t if end else y, w, t); y = y if end else y + t; h -= t
        else: plan[m] = (x + w - t if end else x, y, t, h); x = x if end else x + t; w -= t
    plan[host] = (x, y, w, h)
    return True


def corridor(areas, E, pin, rng, cw=1.2):
    """Upper-floor layout: the stair is fixed on an outer wall, a hall corridor runs along it, every room opens onto the corridor."""
    ex, ey, ew, eh = E; n, (px, py, pw, ph) = pin; t = .08
    sides = [k for k, c in (("S", abs(py + ph - ey - eh) < t), ("N", abs(py - ey) < t), ("W", abs(px - ex) < t), ("E", abs(px + pw - ex - ew) < t)) if c]
    if not sides: return None
    s = rng.choice(sides)
    if s in "SN":
        hy = py - cw if s == "S" else py + ph
        main = (ex, ey, ew, hy - ey) if s == "S" else (ex, hy + cw, ew, ey + eh - hy - cw); th = main[3]
        hall = (ex, hy, ew, cw); fat = (ex, ey, ew, py - ey) if s == "S" else (ex, py + ph, ew, ey + eh - py - ph)
        regs = [main + ("v",), (ex, py, px - ex, ph, "v"), (px + pw, py, ex + ew - px - pw, ph, "v")]
    else:
        hx = px + pw if s == "W" else px - cw
        main = (hx + cw, ey, ex + ew - hx - cw, eh) if s == "W" else (ex, ey, hx - ex, eh); th = main[2]
        hall = (hx, ey, cw, eh); fat = (px + pw, ey, ex + ew - px - pw, eh) if s == "W" else (ex, ey, px - ex, eh)
        regs = [main + ("h",), (px, ey, pw, py - ey, "h"), (px, py + ph, pw, ey + eh - py - ph, "h")]
    if th < 1.8: hall, regs = fat, regs[1:]   # a thin leftover band becomes part of the hall
    regs = [r for r in regs if min(r[2], r[3]) >= .9]
    rest = [a for a in areas if a[0] not in (n, "Hall")]
    if not regs or len(rest) < len(regs): return None
    if not rest: return None
    cap = [r[2] * r[3] for r in regs]; buckets = [[] for _ in regs]
    for r in sorted(rest, key=lambda r: -r[1] * rng.uniform(.7, 1.3)):   # worst-fit decreasing: big rooms go to big regions
        i = max(range(len(regs)), key=lambda i: cap[i]); buckets[i].append(r); cap[i] -= r[1]
    out = {n: (px, py, pw, ph), "Hall": hall}; k = 1
    for rg, b in zip(regs, buckets):
        if b: cut(b, *rg[:4], rng, out, rg[4])
        elif rg[2] * rg[3] <= 9: out["Store" if k == 1 else f"Store {k}"] = rg[:4]; k += 1   # a small leftover pocket becomes storage
        else: return None
    return out


def pinned(areas, E, pin, rng):
    """Layout with one room fixed (e.g. the stair, stacked over the floor below); the rest fill the strips around it."""
    ex, ey, ew, eh = E; n, (px, py, pw, ph) = pin
    strips = [z for z in ((ex, ey, px - ex, eh), (px + pw, ey, ex + ew - px - pw, eh), (px, ey, pw, py - ey), (px, py + ph, pw, ey + eh - py - ph)) if z[2] > .9 and z[3] > .9]
    rest = [a for a in areas if a[0] != n]
    if not strips or len(rest) < len(strips): return None
    cap = [z[2] * z[3] for z in strips]; buckets = [[] for _ in strips]
    order = sorted(rest, key=lambda r: -r[1] * rng.uniform(.7, 1.3)); si = sorted(range(len(strips)), key=lambda i: -cap[i])
    for r, i in zip(order, si): buckets[i].append(r); cap[i] -= r[1]   # every strip gets a room
    for r in order[len(si):]:
        i = max(range(len(strips)), key=lambda i: cap[i]); buckets[i].append(r); cap[i] -= r[1]
    out = {n: (px, py, pw, ph)}
    for z, b in zip(strips, buckets): cut(b, *z, rng, out)
    return out


def connect(s, plan, rooms):
    """Door graph grown from the entry; only transit rooms (and an en-suite's parent) can be walked through."""
    reached, ds = {s.entry}, []
    for phase in (0, 1):   # service rooms attach last, so an en-suite gets its door from its bedroom, not the hall
      moved = True
      while moved:
        moved = False
        for n in plan:
            if n in reached or (phase == 0 and rooms[n].type in SERVICE): continue
            best = None
            for m in list(reached):
                ok = rooms[m].type in TRANSIT or m == s.entry or (rooms[n].type in SERVICE and m in rooms[n].adjacent_to)
                e = edge(plan[n], plan[m]) if ok else None
                if e and e[3] - e[2] >= 1.0:
                    pref = 2 * (m in rooms[n].adjacent_to or n in rooms[m].adjacent_to) + (rooms[m].type == "hall")
                    if best is None or pref > best[0]: best = (pref, m, e)
            if best: reached.add(n); ds.append((n, best[1], best[2])); moved = True
    return ds, [n for n in plan if n not in reached]


def exterior(p, E):
    (x, y, w, h), (ex, ey, ew, eh) = p, E
    return x <= ex + .05 or y <= ey + .05 or x + w >= ex + ew - .05 or y + h >= ey + eh - .05


def evaluate(s, plan, rooms, E):
    ex, ey, ew, eh = E; iss = []; pen = 0.0
    def bad(msg, p):
        nonlocal pen; pen += p; iss.append(("[!] " if p >= 10 else "") + msg)
    for n, (x, y, w, h) in plan.items():
        ma, mw, mx, hab, wet = RULES.get(rooms[n].type, DEF)
        if w * h < ma * .95: bad(f"{n}: {w*h:.1f} m2 is under the {ma} m2 minimum", 10)
        if min(w, h) < mw - .05: bad(f"{n}: narrow side {min(w,h):.1f} m is under {mw} m", 10)
        asp = max(w, h) / max(min(w, h), .01)
        if asp > mx: bad(f"{n}: proportions {asp:.1f}:1 exceed {mx}:1", 4 * (asp - mx) + 1)
        if rooms[n].type == "stair" and not exterior(plan[n], E): bad(f"{n}: not on an exterior wall", 8)
        if hab and not exterior(plan[n], E): bad(f"{n}: no exterior wall for light and ventilation", 10)
    ent = plan[s.entry]
    if s.rear_door in plan and plan[s.rear_door][1] > ey + .05: bad(f"{s.rear_door}: does not reach the rear wall for the garden door", 10)
    if not s.upper and ent[1] + ent[3] < ey + eh - .05: bad(f"entry room {s.entry} does not face the street", 15)
    for n, r in s.anchors.items():
        if n in plan:
            d = sum(abs(a - b) for a, b in zip(plan[n], r)); pen += 6 * d
            if d > 1.0: iss.append(f"{n}: not stacked over the floor below (offset {d:.1f} m)")
    ds, lost = connect(s, plan, rooms)
    for n in lost: bad(f"{n}: reachable only through a private or service room", 25)
    for n, r in rooms.items():
        for m in r.adjacent_to:
            e = m in plan and edge(plan[n], plan[m])
            if not e or e[3] - e[2] < .9: bad(f"{n} is not next to {m} as requested", 12 if rooms[n].type in SERVICE else 6)   # an en-suite that is not attached is a failure
    names = list(plan)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            if edge(plan[a], plan[b]):
                ta, tb = rooms[a].type, rooms[b].type
                if "kitchen" in (ta, tb) and ({ta, tb} & {"bathroom", "toilet"}): bad(f"{a} opens against {b} (hygiene)", 6)
                if RULES.get(ta, DEF)[4] and RULES.get(tb, DEF)[4]: pen -= 1.0   # clustered plumbing
    return pen, iss, ds


def cells(p, E):
    ex, ey, ew, eh = E
    return {n: (min(2, int((x + w / 2 - ex) / ew * 3)), min(2, int((y + h / 2 - ey) / eh * 3))) for n, (x, y, w, h) in p.items()}


def generate(s: Spec, tries=25000, seed=7):
    rooms = {}
    for r in s.rooms:
        r.type = r.type.lower().replace(" ", "_"); rooms[r.name] = r
    if s.entry not in rooms: return {"error": f"entry '{s.entry}' is not one of the rooms"}
    if s.anchors:  # upper floor: the corridor layout supplies its own hall
        for nm in [k for k, r in rooms.items() if r.type == "hall"]: del rooms[nm]
        rooms["Hall"] = Room(name="Hall", type="hall", area=6.5)
    total = sum(r.area for r in rooms.values())
    if not s.anchors and (len(rooms) >= 7 or (s.upper and len(rooms) >= 4)) and "hall" not in {r.type for r in rooms.values()}:
        h = max(6.5, round(total * .08, 1)); rooms["Hall"] = Room(name="Hall", type="hall", area=h); total += h
    notes = []
    if s.building_w and s.building_w > s.plot_w - 2 * s.side + .01:
        s.side = round(max(0, (s.plot_w - s.building_w) / 2), 2); notes.append(f"side setbacks reduced to {s.side:g} m to fit the {s.building_w:g} m footprint")
    if s.building_d and s.building_d > s.plot_d - s.front - s.rear + .01:
        s.rear = round(max(0, s.plot_d - s.front - s.building_d), 2); notes.append(f"rear setback reduced to {s.rear:g} m to fit the {s.building_d:g} m footprint")
    E = env(s); ex, ey, ew, eh = E
    if ew <= 0 or eh <= 0: return {"error": "setbacks leave no buildable area"}
    if total > ew * eh:
        return {"error": f"programme needs {total:.0f} m2 but the building footprint is {ew*eh:.0f} m2 ({ew:.1f} x {eh:.1f} m); reduce rooms or areas"}
    fx = sum(r.area for r in rooms.values() if r.type == "stair")   # stairs keep their real size
    k = (ew * eh - fx) / max(total - fx, .1); areas = [(n, r.area if r.type == "stair" else r.area * k) for n, r in rooms.items()]
    amap = dict(areas); groups = {}   # attached rooms are laid out inside their host room
    for n, r in rooms.items():
        if r.type in ("bathroom", "toilet", "utility", "laundry"):
            h = next((m for m in r.adjacent_to if m in rooms and m != s.entry and rooms[m].type not in SERVICE and rooms[m].type != "hall"), None)
            if h: groups.setdefault(h, []).append(n)
    inner = {n for ms in groups.values() for n in ms}
    layout = [(n, a + sum(amap[m] for m in groups.get(n, []))) for n, a in areas if n not in inner]
    rng = random.Random(seed); cands = []
    for _ in range(tries):
        plan = {}
        if s.anchors:
            pin = next(iter(s.anchors.items())); plan = corridor(layout, E, pin, rng) or pinned(layout, E, pin, rng)
            if plan is None: continue
        else:
            order = layout[:]; rng.shuffle(order)
            if s.upper: cut(order, ex, ey, ew, eh, rng, plan)
            else: plan = front_band(layout, E, s.entry, rng)
        if not all(carve(plan, h, ms, amap, rng) for h, ms in groups.items()): continue
        for nm in plan:
            if nm not in rooms: rooms[nm] = Room(name=nm, type="store", area=1)
        pen, iss, ds = evaluate(s, plan, rooms, E)
        cands.append((pen, plan, iss, ds))
    if not cands: return {"error": "could not line the stair up with the floor below; simplify this floor"}
    cands.sort(key=lambda c: c[0]); picks = []
    for relax in (3, 2, 1):  # prefer clearly different layouts
        for c in cands:
            if len(picks) >= s.options: break
            if not any(c is p for p in picks) and all(
                    sum(a != b for a, b in zip(*[[cells(q[1], E)[n] for n in c[1]] for q in (c, p)])) >= relax for p in picks):
                picks.append(c)
    out = []
    for i, (pen, plan, iss, ds) in enumerate(picks, 1):
        t = f"Option {chr(64 + i)}"
        out.append({"title": t, "penalty": round(pen, 1), "issues": iss, "plan": {n: [round(v, 2) for v in r] for n, r in plan.items()},
                    "rooms": [{"name": n, "w": round(w, 1), "d": round(h, 1), "area": round(w * h, 1)} for n, (x, y, w, h) in plan.items()],
                    "svg": render(s, plan, rooms, ds, t)})
    return {"designs": out, "buildable": [round(ew, 1), round(eh, 1)], "scale_factor": round(k, 2), "notes": notes}


def render(s, plan, rooms, ds, title, S=40, M=70):
    W, D = s.plot_w, s.plot_d; ex, ey, ew, eh = env(s)
    X = lambda v: round(M + v * S, 1)
    o = [f'<rect width="100%" height="100%" fill="#fff"/><rect x="{X(0)}" y="{X(0)}" width="{W*S}" height="{D*S}" fill="none" stroke="#777" stroke-dasharray="8 5"/>']
    for n, (x, y, w, h) in plan.items():
        wet = RULES.get(rooms[n].type, DEF)[4]
        o.append(f'<rect x="{X(x)}" y="{X(y)}" width="{w*S}" height="{h*S}" fill="{"#eaf0f4" if wet else "#fff"}" stroke="#111" stroke-width="4.6"/>')
    o.append(f'<rect x="{X(ex)}" y="{X(ey)}" width="{ew*S}" height="{eh*S}" fill="none" stroke="#111" stroke-width="9.2"/>')

    def gap(kind, pos, lo, hi, t):
        o.append(f'<rect x="{X(pos)-t/2}" y="{X(lo)}" width="{t}" height="{(hi-lo)*S}" fill="#fff"/>' if kind == "v"
                 else f'<rect x="{X(lo)}" y="{X(pos)-t/2}" width="{(hi-lo)*S}" height="{t}" fill="#fff"/>')

    def door(kind, pos, c, dw, sg):  # sg = swing direction (+1 right/down)
        lo = c - dw / 2; r = dw * S; gap(kind, pos, lo, lo + dw, 12)
        if kind == "v":
            hx, hy = X(pos), X(lo)
            d = f"M{hx} {hy} L{hx+sg*r} {hy} A{r} {r} 0 0 {1 if sg>0 else 0} {hx} {hy+r}"
        else:
            hx, hy = X(lo), X(pos)
            d = f"M{hx} {hy} L{hx} {hy+sg*r} A{r} {r} 0 0 {0 if sg>0 else 1} {hx+r} {hy}"
        o.append(f'<path d="{d}" fill="none" stroke="#111" stroke-width="1.2"/>')

    def window(kind, pos, c, ww):
        lo = c - ww / 2; gap(kind, pos, lo, lo + ww, 11)
        for d in (-3.5, 0, 3.5):
            o.append(f'<line x1="{X(pos)+d}" y1="{X(lo)}" x2="{X(pos)+d}" y2="{X(lo+ww)}" stroke="#111"/>' if kind == "v"
                     else f'<line x1="{X(lo)}" y1="{X(pos)+d}" x2="{X(lo+ww)}" y2="{X(pos)+d}" stroke="#111"/>')

    for n, m, e in ds:  # internal doors swing into the room being entered (n)
        kind, pos, lo, hi, sg = e
        door(kind, pos, (lo + hi) / 2, .75 if rooms[n].type in ("bathroom", "toilet") else .9, -sg)
    front = ey + eh
    for n, (x, y, w, h) in plan.items():
        t = rooms[n].type; wet = RULES.get(t, DEF)[4]; sides = []
        if x <= ex + .05: sides.append(("v", ex, y, y + h))
        if x + w >= ex + ew - .05: sides.append(("v", ex + ew, y, y + h))
        if y <= ey + .05: sides.append(("h", ey, x, x + w))
        if y + h >= front - .05: sides.append(("h", front, x, x + w))
        if n == s.entry:
            if len(sides) > 1: sides = [z for z in sides if not (z[0] == "h" and abs(z[1] - front) < .05)]
            if y + h >= front - .05 and not s.upper: door("h", front, x + w * .3, 1.0, -1)
        if n == s.rear_door and y <= ey + .05: door("h", ey, x + w * .75, .9, 1)
        if t in ("hall", "store") or not sides: continue
        kind, pos, lo, hi = max(sides, key=lambda z: z[3] - z[2])
        if hi - lo >= 1.0:
            fr = n == s.entry and kind == "h" and abs(pos - front) < .05
            window(kind, pos, lo + (hi - lo) * (.75 if fr else (.3 if (n == s.rear_door and kind == "h" and abs(pos - ey) < .05) else .5)), min(.6 if wet else 1.8, (hi - lo) * .5))
    sides = {n: set() for n in plan}   # walls that carry a door: keep fixtures off them
    for a, b, e in ds:
        for r in (a, b):
            rx, ry = plan[r][:2]
            sides[r].add(("W" if abs(e[1] - rx) < .06 else "E") if e[0] == "v" else ("N" if abs(e[1] - ry) < .06 else "S"))
    if not s.upper: sides[s.entry].add("S")
    if s.rear_door in sides: sides[s.rear_door].add("N")

    def put(n, sd, s0, a, d, kind):
        x, y, w, h = plan[n]; t = .12
        fx, fy, fw, fh = {"N": (x + s0, y + t, a, d), "S": (x + s0, y + h - d - t, a, d), "W": (x + t, y + s0, d, a), "E": (x + w - d - t, y + s0, d, a)}[sd]
        px, py, pw, ph = X(fx), X(fy), fw * S, fh * S; cx, cy, m = px + pw / 2, py + ph / 2, min(pw, ph)
        g = f'<rect x="{px}" y="{py}" width="{pw:.1f}" height="{ph:.1f}" fill="{"#eee" if kind in ("counter", "sinkc", "hobc") else "#fff"}" stroke="#444"/>'
        if kind == "toilet": g += f'<ellipse cx="{cx:.1f}" cy="{cy:.1f}" rx="{pw/2.5:.1f}" ry="{ph/2.5:.1f}" fill="none" stroke="#444"/>'
        elif kind in ("basin", "sinkc"): g += f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{m/3:.1f}" fill="none" stroke="#444"/>'
        elif kind == "shower": g += f'<line x1="{px}" y1="{py}" x2="{px+pw:.1f}" y2="{py+ph:.1f}" stroke="#444"/><circle cx="{cx:.1f}" cy="{cy:.1f}" r="{m/6:.1f}" fill="#444"/>'
        elif kind == "hobc": g += "".join(f'<circle cx="{px+pw*i:.1f}" cy="{py+ph*j:.1f}" r="{m/6:.1f}" fill="none" stroke="#444"/>' for i in (.3, .7) for j in (.3, .7))
        elif kind == "washer": g += f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{m/2.6:.1f}" fill="none" stroke="#444"/>'
        o.append(g)

    KIT = {"kitchen": [("fridge", .65, .65), ("sinkc", 1.2, .6), ("hobc", .9, .6), ("counter", .9, .6)],
           "bathroom": [("shower", .9, .9), ("toilet", .4, .65), ("basin", .5, .4)],
           "toilet": [("toilet", .4, .65), ("basin", .5, .4)], "laundry": [("washer", .6, .6)], "utility": [("washer", .6, .6)]}
    for n, (x, y, w, h) in plan.items():
        q = list(KIT.get(rooms[n].type, []))
        for L, sd in sorted(((w if c in "NS" else h, c) for c in "NSEW" if c not in sides[n]), reverse=True):
            pos = .1
            while q and pos + q[0][1] <= L - .05:
                k, a, d = q.pop(0); put(n, sd, pos, a, d, k); pos += a + .1

    par = {a: (b, e) for a, b, e in ds}   # main circulation path: entry -> stair (or deepest room)
    def depth(r):
        k = 0
        while r in par: r = par[r][0]; k += 1
        return k
    tgt = "Stair" if ("Stair" in plan and not s.upper) else max((r for r in plan if r in par and rooms[r].type not in SERVICE), key=lambda r: ("bedroom" in rooms[r].type, depth(r)), default=None)
    if tgt in par:
        chain = [tgt]
        while chain[-1] in par: chain.append(par[chain[-1]][0])
        chain.reverse(); cen = lambda r: (X(plan[r][0] + plan[r][2] / 2), X(plan[r][1] + plan[r][3] / 2))
        pts = [] if s.upper else [(X(plan[s.entry][0] + plan[s.entry][2] * .3), X(front + .6))]
        pts.append(cen(chain[0]))
        for r in chain[1:]:
            k, p0, lo, hi, _ = par[r][1]; pts += [(X(p0), X((lo + hi) / 2)) if k == "v" else (X((lo + hi) / 2), X(p0)), cen(r)]
        o.append(f'<polyline points="{" ".join(f"{a},{b}" for a, b in pts)}" fill="none" stroke="#d1495b" stroke-width="2" stroke-dasharray="7 5" marker-end="url(#ar)"/>')
    for n, (x, y, w, h) in plan.items():
        if rooms[n].type == "stair":
            for k in range(1, int(max(w, h) / .28)):
                o.append(f'<line x1="{X(x+k*.28)}" y1="{X(y)}" x2="{X(x+k*.28)}" y2="{X(y+h)}" stroke="#555" stroke-width=".8"/>' if w >= h
                         else f'<line x1="{X(x)}" y1="{X(y+k*.28)}" x2="{X(x+w)}" y2="{X(y+k*.28)}" stroke="#555" stroke-width=".8"/>')
        lab = n
        if w * S * .92 / (len(lab) * .72) < 7.5: lab = lab.replace("Bathroom", "Bath").replace("Bedroom", "Bed")   # short labels for narrow rooms
        dim = f"{w:.1f} x {h:.1f} m ({w*h:.1f} m2)"
        if w * S * .92 / (len(dim) * .56) + 1 < 7.5: dim = f"{w*h:.1f} m2"
        fs = round(max(7, min(11, w * S * .92 / (len(lab) * .72), w * S * .92 / (len(dim) * .56) + 1)), 1)
        o.append(f'<text x="{X(x+w/2)}" y="{X(y+h/2)-2}" text-anchor="middle" font-size="{fs}" font-weight="700" fill="#111">{escape(lab.upper())}</text>'
                 f'<text x="{X(x+w/2)}" y="{X(y+h/2)+fs+1}" text-anchor="middle" font-size="{fs-1}" fill="#444">{dim}</text>')
    ty = M - 30
    o.append(f'<path d="M{X(0)} {ty} H{X(W)} M{X(0)} {ty-5} v10 M{X(W)} {ty-5} v10 M{M-30} {X(0)} V{X(D)} M{M-35} {X(0)} h10 M{M-35} {X(D)} h10" stroke="#333" fill="none"/>'
             f'<text x="{X(W/2)}" y="{ty-7}" text-anchor="middle" font-size="12">{W:g} m</text>'
             f'<text transform="translate({M-36},{X(D/2)}) rotate(-90)" text-anchor="middle" font-size="12">{D:g} m</text>'
             f'<g transform="translate({X(W)+35},{M+10})"><path d="M0 -22 L9 12 L0 5 L-9 12 Z" fill="#111"/><text y="30" text-anchor="middle" font-size="12">N</text></g>'
             f'<text x="{X(W/2)}" y="{X(D)+18}" text-anchor="middle" font-size="11" fill="#555">STREET SIDE</text>'
             f'<text x="{M}" y="{X(D)+44}" font-size="14" font-weight="700">{escape(s.title)} - {title}</text>'
             f'<text x="{M}" y="{X(D)+62}" font-size="11" fill="#444">Building {ew:.1f} x {eh:.1f} m ({ew*eh:.0f} m2). Concept plan, metres, north up.</text>'
             f'<path d="M{X(W)-80} {X(D)+48} h80 M{X(W)-80} {X(D)+44} v8 M{X(W)-40} {X(D)+44} v8 M{X(W)} {X(D)+44} v8" stroke="#111" fill="none"/><text x="{X(W)}" y="{X(D)+66}" text-anchor="end" font-size="10">0 - 1 - 2 m</text>'
             f'<text x="{M}" y="{X(D)+76}" font-size="10" fill="#d1495b">- - - main circulation path</text>')
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W*S+2*M} {D*S+M+80}" font-family="Arial, sans-serif"><defs><marker id="ar" markerWidth="8" markerHeight="8" refX="6" refY="3" orient="auto"><path d="M0 0 L6 3 L0 6 z" fill="#d1495b"/></marker></defs>' + "".join(o) + "</svg>"
