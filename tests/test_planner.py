import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from planner import Project, Floor, plan_project
from engine import Room
from geometry import site, footprint
from shapely.geometry import box


def two_floor(**kw):
    g = Floor(name="Ground Floor", rooms=[Room(name="Living", type="living", area=20), Room(name="Dining", type="dining", area=10),
              Room(name="Kitchen", type="kitchen", area=9, adjacent_to=["Dining"]), Room(name="Toilet", type="toilet", area=2.5)])
    f = Floor(name="First Floor", rooms=[Room(name="Master", type="master_bedroom", area=14), Room(name="Bedroom 2", type="bedroom", area=11),
              Room(name="Bath", type="bathroom", area=4)])
    kw.setdefault("storeys", 2)
    return Project(title="Test", floors=[g, f], entry="Living", **kw)


def test_rectangular_two_floors():
    r = plan_project(two_floor(plot_w=12, plot_d=20, building_w=10, building_d=11))
    assert "error" not in r, r
    assert len(r["sheets"]) == 1 + 3 * 2 and r["footprint"] == [10, 11]


def test_trapezoid_footprint_inside_buildable():
    pts = [(0, 0), (20, 0), (16, 14), (4, 14)]
    poly, build, roles = site(pts, 3, 2, 1.5)
    fp, _ = footprint(build)
    assert fp and build.buffer(1e-6).contains(box(fp[0], fp[1], fp[0] + fp[2], fp[1] + fp[3]))
    assert "FRONT" in roles and "REAR" in roles


def test_oversize_request_falls_back():
    r = plan_project(two_floor(plot_w=10, plot_d=14, building_w=11, building_d=12))
    assert "error" not in r and r["notes"]


def test_storeys_and_duplicates():
    p = two_floor(plot_w=15, plot_d=22, storeys=1)
    r = plan_project(p); assert r["floors"] == 1 and len(r["sheets"]) == 4
    p = two_floor(plot_w=15, plot_d=22, storeys=2); p.floors[1].rooms.append(Room(name="Kitchen", type="kitchen", area=8))
    r = plan_project(p); assert r["floors"] == 2 and any("repeated" in n for n in r["notes"])


def test_single_storey_keeps_all_rooms():
    r = plan_project(two_floor(plot_w=15, plot_d=22, storeys=1))
    assert r["floors"] == 1 and "MASTER" in r["sheets"][1]["svg"] and any("moved onto" in n for n in r["notes"])


def test_upper_floor_connected_and_stacked():
    r = plan_project(two_floor(plot_w=12, plot_d=20, building_w=10, building_d=11, storeys=2))
    ups = [s for s in r["sheets"] if "First" in s["title"]]
    assert all(not any("not stacked" in i or "reachable" in i for i in s["issues"]) for s in ups), [s["issues"] for s in ups]


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"): f(); print("ok", n)
