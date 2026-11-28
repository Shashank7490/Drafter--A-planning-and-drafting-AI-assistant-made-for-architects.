"""Engine benchmark: how often do the generated plans pass the rule checks? (No LLM involved.)
Run from the project folder:  python eval/benchmark.py"""
import os, sys, time, statistics
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from engine import Room, RULES
from planner import Floor, Project, plan_project


def R(n, t, a, adj=()): return Room(name=n, type=t, area=a, adjacent_to=list(adj))


def single(bhk):
    r = [R("Living", "living", 16), R("Dining", "dining", 8), R("Kitchen", "kitchen", 8, ["Dining"]), R("Master Bedroom", "master_bedroom", 12),
         R("Master Bath", "bathroom", 3.5, ["Master Bedroom"]), R("Bedroom 2", "bedroom", 10), R("Common Bath", "bathroom", 3.5)]
    if bhk == 3: r += [R("Bedroom 3", "bedroom", 10), R("Utility", "utility", 3, ["Kitchen"])]
    return [Floor(name="Ground Floor", rooms=r)]


def double(three):
    g = [R("Living", "living", 18), R("Dining", "dining", 10), R("Kitchen", "kitchen", 9, ["Dining"]), R("Guest Toilet", "toilet", 2.5)]
    f = [R("Master Bedroom", "master_bedroom", 13), R("Master Bath", "bathroom", 4, ["Master Bedroom"]), R("Bedroom 2", "bedroom", 11), R("Common Bath", "bathroom", 4)]
    if three: f.insert(3, R("Bedroom 3", "bedroom", 11))
    return [Floor(name="Ground Floor", rooms=g), Floor(name="First Floor", rooms=f)]


CASES = []
for bw, bd in ((9, 8), (10, 8), (10, 9), (11, 9)): CASES.append((f"2BHK 1-storey {bw}x{bd}", single(2), dict(building_w=bw, building_d=bd, plot_w=bw + 4, plot_d=bd + 6), 1))
for bw, bd in ((11, 9), (12, 10), (12, 11), (13, 10)): CASES.append((f"3BHK 1-storey {bw}x{bd}", single(3), dict(building_w=bw, building_d=bd, plot_w=bw + 4, plot_d=bd + 6), 1))
for bw, bd in ((8, 7), (9, 8), (10, 8), (10, 9)): CASES.append((f"2-storey 2BR {bw}x{bd}", double(False), dict(building_w=bw, building_d=bd, plot_w=bw + 4, plot_d=bd + 6), 2))
for bw, bd in ((9, 8), (10, 9), (11, 9), (12, 10)): CASES.append((f"2-storey 3BR {bw}x{bd}", double(True), dict(building_w=bw, building_d=bd, plot_w=bw + 4, plot_d=bd + 6), 2))
for name, pts in (("trapezoid", [[0, 0], [20, 0], [16, 14], [4, 14]]), ("wide trapezoid", [[0, 0], [24, 0], [19, 16], [5, 16]]), ("skewed quad", [[0, 0], [18, 2], [16, 16], [2, 14]])):
    CASES.append((f"2-storey 3BR {name} plot", double(True), dict(plot_points=pts), 2))

opts = clean = hard_free = errors = 0; times = []
print(f"{'case':36s} options  hard-free  clean  seconds")
for label, floors, kw, storeys in CASES:
    t = time.time(); r = plan_project(Project(title=label, floors=floors, entry="Living", storeys=storeys, **kw)); dt = time.time() - t; times.append(dt)
    if "error" in r: errors += 1; print(f"{label:36s} ERROR {r['error']}"); continue
    by = {}
    for s in r["sheets"][1:]: by.setdefault(s["title"].split(" - ")[0], []).extend(s["issues"])
    n = len(by); h = sum(not any(i.startswith("[!]") for i in v) for v in by.values()); c = sum(not v for v in by.values())
    opts += n; hard_free += h; clean += c; print(f"{label:36s} {n:^7d} {h:^10d} {c:^6d} {dt:6.1f}")
print(f"\n{len(CASES)} scenarios, {opts} plan options generated, {errors} scenario errors")
print(f"options with zero failed checks: {hard_free}/{opts} = {100*hard_free/max(opts,1):.0f}%")
print(f"options with no notes at all:    {clean}/{opts} = {100*clean/max(opts,1):.0f}%")
print(f"time per scenario: median {statistics.median(times):.1f}s, max {max(times):.1f}s (this machine)")
print(f"room types with rules: {len(RULES)}")
