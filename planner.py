"""Project planner: plot polygon -> footprint -> stacked multi-floor plans, plus a site sheet."""
from pydantic import BaseModel, Field
from engine import Room, Spec, generate
from geometry import site, footprint


class Floor(BaseModel):
    name: str = Field(description="e.g. 'Ground Floor', 'First Floor'")
    rooms: list[Room] = Field(description="rooms on this floor; do NOT list stairs, they are added automatically")


class Project(BaseModel):
    title: str = "Residence"
    plot_points: list[list[float]] = Field(default=[], description="plot corners [x, y] in metres in order around the boundary; only for non-rectangular plots")
    plot_w: float | None = Field(default=None, description="rectangular plot width in m")
    plot_d: float | None = Field(default=None, description="rectangular plot depth in m (street to back)")
    street_edge: int | None = Field(default=None, description="index of the boundary edge (corner i to i+1) facing the street; omit for the lowest edge")
    front: float = 3.0
    rear: float = 2.0
    side: float = 1.5
    building_w: float | None = Field(default=None, description="requested building footprint width in m")
    building_d: float | None = Field(default=None, description="requested building footprint depth in m")
    storeys: int = Field(default=1, ge=1, le=4, description="number of floors the user asked for; 1 for single-storey or when not stated")
    floors: list[Floor] = Field(description="one entry per storey, ground floor first; every room appears on exactly one floor")
    entry: str = Field(description="ground-floor room the main door opens into, on the street side")
    rear_door: str | None = Field(default=None, description="ground-floor room that opens onto the rear garden; only if the user asks for a rear or back door")
    stair_area: float = 7.0
    options: int = Field(default=3, ge=1, le=5)
    assumptions: list[str] = Field(default=[], description="assumptions made because the user did not say")


def site_svg(plot, build, fp, roles, title):
    x0, y0, x1, y1 = plot.bounds; S = min(620 / (x1 - x0), 420 / (y1 - y0)); M = 60
    P = lambda x, y: f"{M+(x-x0)*S:.1f},{M+(y-y0)*S:.1f}"
    poly = lambda g, a: f'<polygon points="{" ".join(P(*c) for c in g.exterior.coords)}" {a}/>'
    o = ['<rect width="100%" height="100%" fill="#fff"/>', poly(plot, 'fill="#f4f4f4" stroke="#111" stroke-width="3"')]
    if not build.is_empty: o.append(poly(build, 'fill="none" stroke="#777" stroke-dasharray="8 5"'))
    fx, fy, fw, fh = fp
    o.append(f'<rect x="{M+(fx-x0)*S:.1f}" y="{M+(fy-y0)*S:.1f}" width="{fw*S:.1f}" height="{fh*S:.1f}" fill="#dfeaf3" stroke="#111" stroke-width="2"/>'
             f'<text x="{M+(fx+fw/2-x0)*S:.1f}" y="{M+(fy+fh/2-y0)*S:.1f}" text-anchor="middle" font-size="13" font-weight="700">BUILDING {fw:g} x {fh:g} m</text>')
    c = list(plot.exterior.coords)
    cx, cy = plot.centroid.x, plot.centroid.y
    for i, r in enumerate(roles):
        (ax, ay), (bx, by) = c[i], c[i + 1]
        mx, my = (ax + bx) / 2, (ay + by) / 2; vx, vy = mx - cx, my - cy; nv = (vx * vx + vy * vy) ** .5 or 1
        mx, my = mx + vx / nv * 16 / S, my + vy / nv * 16 / S + 4 / S   # label sits outside the boundary line
        o.append(f'<text x="{M+(mx-x0)*S:.1f}" y="{M+(my-y0)*S:.1f}" font-size="11" text-anchor="middle" fill="#333">{((bx-ax)**2+(by-ay)**2)**.5:.1f} m {r}</text>')
    H = (y1 - y0) * S + 2 * M + 40
    o.append(f'<text x="{M}" y="{H-18}" font-size="14" font-weight="700">{title} - Site plan</text>'
             f'<text x="{M}" y="{H-2}" font-size="11" fill="#444">Dashed line = buildable area after setbacks. Plot rotated so the street is at the bottom; north not shown.</text>')
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {(x1-x0)*S+2*M:.0f} {H:.0f}" font-family="Arial, sans-serif">' + "".join(o) + "</svg>"


def plan_project(p: Project):
    if not p.floors: return {"error": "no floors given"}
    seen, floors, dups = set(), [], []
    kept, extra = p.floors[:p.storeys], p.floors[p.storeys:]
    if extra:  # fewer storeys requested than the model planned: move the surplus rooms down, never drop them
        kept = kept[:-1] + [Floor(name=kept[-1].name, rooms=kept[-1].rooms + [r for fl in extra for r in fl.rooms])]
    for fl in kept:  # a room lives on one floor only
        keep = [r for r in fl.rooms if r.name.lower() not in seen]; dups += [r.name for r in fl.rooms if r.name.lower() in seen]
        seen |= {r.name.lower() for r in keep}
        if keep: floors.append(Floor(name=fl.name, rooms=keep))
    pts = [tuple(c) for c in p.plot_points] if len(p.plot_points) >= 3 else None
    if pts is None:
        if not (p.plot_w and p.plot_d): return {"error": "plot size is missing"}
        pts = [(0, 0), (p.plot_w, 0), (p.plot_w, p.plot_d), (0, p.plot_d)]
    want, base = bool(p.building_w and p.building_d), None
    for m in (1, .75, .5, .25, 0):  # trim side/rear setbacks if a requested footprint needs it
        pl, bd, ro = site(pts, p.front, p.rear * m, p.side * m, p.street_edge)
        if bd.is_empty: continue
        f, ok = footprint(bd, p.building_w, p.building_d)
        if base is None or (ok and want): base = (pl, bd, ro, f, ok, m)
        if ok or not want: break
    if base is None: return {"error": "the setbacks leave no buildable area"}
    plot, build, roles, fp, exact, m = base
    if fp is None or fp[2] < 3 or fp[3] < 3: return {"error": "no usable building footprint fits inside the setbacks"}
    notes = ([f"removed repeated rooms ({', '.join(dups)}); each room belongs to one floor"] if dups else []) + (
        [f"only {p.storeys} floor(s) requested, so rooms planned for {', '.join(f.name for f in extra)} were moved onto the {kept[-1].name}"] if extra else [])
    if want and exact and m < 1: notes.append(f"side and rear setbacks reduced to {p.side*m:g} and {p.rear*m:g} m to fit the requested footprint")
    if want and not exact: notes.append(f"the requested {p.building_w:g} x {p.building_d:g} m footprint does not fit the plot; using {fp[2]:g} x {fp[3]:g} m")
    multi = len(floors) > 1
    stair = Room(name="Stair", type="stair", area=p.stair_area, adjacent_to=[p.entry])
    stair_up = Room(name="Stair", type="stair", area=p.stair_area)

    def spec(fl, rooms, entry, **kw):
        d = dict(options=p.options); d.update(kw)
        return Spec(title=f"{p.title} - {fl.name}", plot_w=fp[2], plot_d=fp[3], front=0, rear=0, side=0, rooms=rooms, entry=entry, **d)

    g0 = generate(spec(floors[0], floors[0].rooms + ([stair] if multi else []), p.entry, rear_door=p.rear_door))
    if "error" in g0: return {"error": g0["error"]}
    sheets = [{"title": "Site plan", "issues": [], "svg": site_svg(plot, build, fp, roles, p.title)}]
    for i, gd in enumerate(g0["designs"]):
        L = chr(65 + i); sheets.append({"title": f"Option {L} - {floors[0].name}", "issues": gd["issues"], "svg": gd["svg"]})
        for fl in floors[1:]:
            u = generate(spec(fl, fl.rooms + [stair_up], "Stair", upper=True, anchors={"Stair": gd["plan"]["Stair"]}, options=1), tries=8000)
            if "error" in u: return {"error": f"{fl.name}: {u['error']}"}
            sheets.append({"title": f"Option {L} - {fl.name}", "issues": u["designs"][0]["issues"], "svg": u["designs"][0]["svg"]})
    hard = sum(i.startswith("[!]") for s in sheets for i in s["issues"])
    return {"sheets": sheets, "notes": notes, "footprint": [fp[2], fp[3]], "hard": hard, "scale": g0["scale_factor"], "floors": len(floors), "rooms": {f.name: [r.name for r in f.rooms] for f in floors}}
