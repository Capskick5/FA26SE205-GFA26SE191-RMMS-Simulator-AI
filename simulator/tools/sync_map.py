"""Đồng bộ bản đồ Webots với bản đồ ĐANG DÙNG trên backend — backend là nguồn duy nhất.

    python tools/sync_map.py F2 F3                            # gọi backend http://localhost:5224 (đăng nhập Admin12345)
    python tools/sync_map.py F4 --api http://localhost:5224 --user Admin12345
    python tools/sync_map.py F2 --file map_F2.json            # file đã lưu từ GET /api/v1/floors/F2/map

Mật khẩu: biến môi trường RMMS_PASSWORD; không có thì hỏi khi chạy (không lưu ở đâu).

Làm 3 việc cho mỗi tầng:
  1. lấy bản đồ đã publish (điểm, đoạn nối, phòng, trạm sạc) + robot của tầng từ backend
  2. ghi map/<TẦNG>.json theo định dạng Simulator (mét, y hướng bắc)
  3. chạy build_world.py → worlds/rmms_<TẦNG>.wbt

Backend không lưu cửa phòng và hình hành lang, nên script tự suy ra:
  - cửa phòng: chỗ đoạn nối "điểm dừng trong phòng → điểm J:" cắt tường phòng
  - hành lang: các đoạn nối giữa hai điểm WAYPOINT, nới ra hai bên tới sát tường phòng (tối đa 2 m mỗi bên)
KHÔNG sửa tay map/*.json hay worlds/*.wbt: đổi bản đồ trên backend rồi chạy lại lệnh này.
"""
import argparse
import getpass
import json
import math
import os
import subprocess
import sys
import urllib.error
import urllib.request

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
PX_PER_M = 10.0          # FrontendMapScale.PixelsPerMeter của backend
DOOR_W = 2.0             # bề rộng cửa phòng (m)
HALF_MAX = 2.0           # nửa bề rộng hành lang tối đa (m)
HALF_MIN = 0.6           # nửa bề rộng hành lang tối thiểu (m)
STATION_KINDS = ("CHARGER", "CLEAN_STATION")
DEFAULT_TYPES = {
    "MED_CART": {"name": "Xe thuốc", "slots": 4, "slot_kg": 5.0, "speed": 1.0, "payload": 20.0},
    "SUPPLY_CART": {"name": "Xe vật tư", "slots": 3, "slot_kg": 10.0, "speed": 0.7, "payload": 30.0},
    "WASTE_CART": {"name": "Xe gom rác", "slots": 0, "slot_kg": 0, "speed": 0.7, "payload": 40.0},
    "CLEAN_BOT": {"name": "Robot lau hành lang", "slots": 0, "slot_kg": 0, "speed": 0.5, "payload": 12.0},
}


# ---------------------------------------------------------------- gọi backend
class Api:
    def __init__(self, base, user, password):
        self.base, self.token = base.rstrip("/"), None
        status, body = self.call("POST", "/api/v1/auth/login", {"username": user, "password": password})
        if status != 200:
            sys.exit(f"Đăng nhập {user} thất bại ({status}). Kiểm tra backend đang chạy ở {self.base} và mật khẩu.")
        self.token = body["accessToken"]

    def call(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, json.loads(r.read().decode("utf-8") or "null")
        except urllib.error.HTTPError as e:
            return e.code, None
        except urllib.error.URLError as e:
            sys.exit(f"Không gọi được backend {self.base}: {e.reason}. Bật backend trước (dev-up.ps1).")

    def get(self, path):
        status, body = self.call("GET", path)
        if status != 200:
            raise RuntimeError(f"GET {path} → {status}")
        return body


# ---------------------------------------------------------------- hình học
def to_m(x_px, y_px, height):
    """Toạ độ FE (px, y hướng xuống) → mét (y hướng bắc), đúng nghịch đảo FrontendMapScale."""
    return round(x_px / PX_PER_M, 3), round(height - y_px / PX_PER_M, 3)


def inside(rect, x, y, pad=0.0):
    x0, y0, x1, y1 = rect
    return x0 - pad <= x <= x1 + pad and y0 - pad <= y <= y1 + pad


def door_of(rect, a, b):
    """Cửa = chỗ đoạn a (trong phòng) → b (ngoài phòng) cắt tường. Trả về (cạnh, x, y)."""
    x0, y0, x1, y1 = rect
    (ax, ay), (bx, by) = a, b
    best = None
    for side, t in (("S", (y0 - ay) / (by - ay) if by != ay else None), ("N", (y1 - ay) / (by - ay) if by != ay else None),
                    ("W", (x0 - ax) / (bx - ax) if bx != ax else None), ("E", (x1 - ax) / (bx - ax) if bx != ax else None)):
        if t is None or not 0 <= t <= 1:
            continue
        x, y = ax + (bx - ax) * t, ay + (by - ay) * t
        if side in "SN" and x0 - 1e-6 <= x <= x1 + 1e-6 or side in "WE" and y0 - 1e-6 <= y <= y1 + 1e-6:
            if best is None or t < best[0]:
                best = (t, side, x, y)
    if best is None:
        return None
    _, side, x, y = best
    half = DOOR_W / 2 + 0.3                                  # cửa không sát góc phòng
    if side in "SN":
        x = min(max(x, x0 + half), x1 - half) if x1 - x0 > 2 * half else (x0 + x1) / 2
    else:
        y = min(max(y, y0 + half), y1 - half) if y1 - y0 > 2 * half else (y0 + y1) / 2
    return side, round(x, 3), round(y, 3)


def nearest_side(rect, b):
    """Dự phòng khi phòng không có đoạn nối ra ngoài: mở cửa ở cạnh gần điểm b nhất."""
    x0, y0, x1, y1 = rect
    bx, by = b
    cx, cy = min(max(bx, x0), x1), min(max(by, y0), y1)
    side = min((("S", abs(cy - y0)), ("N", abs(cy - y1)), ("W", abs(cx - x0)), ("E", abs(cx - x1))), key=lambda s: s[1])[0]
    return door_of(rect, ((x0 + x1) / 2, (y0 + y1) / 2), {"S": (cx, y0 - 1), "N": (cx, y1 + 1), "W": (x0 - 1, cy), "E": (x1 + 1, cy)}[side])


def corridor_lines(segments):
    """Gộp các đoạn WAYPOINT–WAYPOINT thẳng hàng thành đường hành lang: ('H', y, x_from, x_to) / ('V', x, y_from, y_to)."""
    groups = {}
    skipped = 0
    for (ax, ay), (bx, by) in segments:
        if abs(ay - by) < 1e-3:
            groups.setdefault(("H", round(ay, 2)), []).append(sorted((ax, bx)))
        elif abs(ax - bx) < 1e-3:
            groups.setdefault(("V", round(ax, 2)), []).append(sorted((ay, by)))
        else:
            skipped += 1                                       # đoạn chéo: không tô sàn, robot vẫn đi được
    lines = []
    for (axis, c), spans in groups.items():
        spans.sort()
        cur = list(spans[0])
        for s0, s1 in spans[1:]:
            if s0 <= cur[1] + 1e-3:
                cur[1] = max(cur[1], s1)
            else:
                lines.append((axis, c, cur[0], cur[1]))
                cur = [s0, s1]
        lines.append((axis, c, cur[0], cur[1]))
    return lines, skipped


def corridor_rect(line, rooms, size):
    """Nới đường hành lang ra hai bên tới sát tường phòng gần nhất (tối đa HALF_MAX)."""
    axis, c, s0, s1 = line
    lo = hi = HALF_MAX
    for x0, y0, x1, y1 in rooms:
        if axis == "H":
            if x1 <= s0 or x0 >= s1:
                continue
            if y0 >= c:
                hi = min(hi, y0 - c)
            elif y1 <= c:
                lo = min(lo, c - y1)
        else:
            if y1 <= s0 or y0 >= s1:
                continue
            if x0 >= c:
                hi = min(hi, x0 - c)
            elif x1 <= c:
                lo = min(lo, c - x1)
    lo, hi = max(lo, HALF_MIN), max(hi, HALF_MIN)
    W, H = size
    if axis == "H":
        return [round(max(0, s0), 3), round(max(0, c - lo), 3), round(min(W, s1), 3), round(min(H, c + hi), 3)]
    return [round(max(0, c - lo), 3), round(max(0, s0), 3), round(min(W, c + hi), 3), round(min(H, s1), 3)]


# ---------------------------------------------------------------- chuyển đổi
def convert(floor, api_map, api_robots, api_types, old):
    W, H = api_map["sizeM"]
    nodes = {n["code"]: {"id": n["code"], "x": to_m(n["x"], n["y"], H)[0], "y": to_m(n["x"], n["y"], H)[1],
                         "type": str(n["type"]).upper()} for n in api_map["nodes"]}
    edges = [[e["from"], e["to"]] for e in api_map["edges"] if e["from"] in nodes and e["to"] in nodes]
    adj = {k: [] for k in nodes}
    for a, b in edges:
        adj[a].append(b)
        adj[b].append(a)
    xy = lambda code: (nodes[code]["x"], nodes[code]["y"])
    warnings = []

    locations, room_rects = [], []
    for loc in api_map["locations"]:
        if loc.get("x") is None or loc["code"] not in nodes:
            continue                                            # vị trí chưa gắn điểm trên bản đồ này
        x, y = xy(loc["code"])
        item = {"code": loc["code"], "name": loc["name"], "kind": loc["kind"], "x": x, "y": y}
        room = loc.get("room")
        if room:
            rx, ry_top = to_m(room["x"], room["y"], H)
            rect = [rx, round(ry_top - room["h"] / PX_PER_M, 3), round(rx + room["w"] / PX_PER_M, 3), ry_top]
            outside = [n for n in adj[loc["code"]] if not inside(rect, *xy(n))]
            door = door_of(rect, (x, y), xy(outside[0])) if outside else None
            if len(outside) > 1:
                warnings.append(f"{loc['code']}: {len(outside)} lối ra, chỉ mở cửa về phía {outside[0]}")
            if door is None:
                anchor = xy(outside[0]) if outside else (x, y - 1)
                door = nearest_side(rect, anchor)
                warnings.append(f"{loc['code']}: không suy được cửa từ đoạn nối, mở cửa cạnh {door[0]}")
            side, dx, dy = door
            item.update(rect=rect, door={"side": side, "x": dx, "y": dy, "width": DOOR_W})
            room_rects.append(rect)
        if loc["kind"] in STATION_KINDS:
            item["ports"] = loc.get("ports") or 1
            out = [n for n in adj[loc["code"]]]
            if out:                                             # robot đỗ quay mặt về điểm đi ra đầu tiên
                tx, ty = xy(out[0])
                item["heading"] = round(math.atan2(ty - y, tx - x), 4)
        locations.append(item)

    for item in locations:                                      # trạm nằm ngoài mọi phòng = trạm ở hành lang
        if item["kind"] in STATION_KINDS:
            item["in_corridor"] = not any(inside(r, item["x"], item["y"]) for r in room_rects)

    segs = [(xy(a), xy(b)) for a, b in edges if nodes[a]["type"] == "WAYPOINT" and nodes[b]["type"] == "WAYPOINT"]
    lines, skipped = corridor_lines(segs)
    if skipped:
        warnings.append(f"{skipped} đoạn hành lang chéo: không tô sàn (robot vẫn đi được)")
    lines.sort(key=lambda l: -(l[3] - l[2]))                     # đường dài nhất đứng đầu = hành lang chính
    corridors = [{"code": f"{floor}-HL{i + 1}", "name": "Hành lang chính" if i == 0 else "Hành lang",
                  "rect": corridor_rect(line, room_rects, (W, H))} for i, line in enumerate(lines)]

    types = {k: dict(v) for k, v in DEFAULT_TYPES.items()}
    types.update((old or {}).get("robot_types", {}))
    for t in api_types:
        types[t["code"]] = {"name": t["name"], "slots": t.get("slots") or 0, "slot_kg": float(t.get("slotKg") or 0),
                            "speed": float(t.get("speed") or types.get(t["code"], {}).get("speed", 0.7)),
                            "payload": float(t.get("payload") or 0)}

    homes = {l["code"] for l in locations if l["kind"] in STATION_KINDS}
    robots, seen = [], set()
    for r in api_robots:                                        # robot đã đăng ký trên web
        if r.get("floor") == floor and r.get("home") in homes and r["id"] not in seen:
            robots.append({"id": r["id"], "type": r["type"], "home": r["home"]})
            seen.add(r["id"])
    for r in (old or {}).get("robots", []):                     # giữ robot đặt sẵn trong world (chưa đăng ký trên web)
        if r["id"] not in seen and r["home"] in homes:
            robots.append(r)
            seen.add(r["id"])
        elif r["id"] not in seen:
            warnings.append(f"bỏ robot {r['id']}: trạm nhà {r['home']} không còn trên bản đồ")

    out = {
        "floor": floor,
        "source": f"Sinh từ backend (bản đồ đã publish, version {api_map.get('version')}) bằng tools/sync_map.py — đừng sửa tay.",
        "units": "m",
        "coordinates": "x hướng đông, y hướng bắc; gốc (0,0) = góc trái-dưới tầng; 10 px FE = 1 m",
        "mapVersion": api_map.get("version"),
        "size": [W, H],
        "corridors": corridors,
        "locations": locations,
        "nodes": [{"id": n["id"], "x": n["x"], "y": n["y"], "real": n["type"] != "WAYPOINT"} for n in nodes.values()],
        "edges": edges,
        "robot_types": types,
        "robots": robots,
    }
    return out, warnings


def summary(floor, new, old):
    ids = lambda d: {n["id"] for n in (d or {}).get("nodes", [])}
    added, removed = sorted(ids(new) - ids(old)), sorted(ids(old) - ids(new))
    rooms = sum(1 for l in new["locations"] if "rect" in l)
    print(f"{floor}: version {new['mapVersion']} · {len(new['nodes'])} điểm · {len(new['edges'])} đoạn · {rooms} phòng · "
          f"{len(new['corridors'])} đường hành lang · {len(new['robots'])} robot")
    if old:
        print(f"   so với file cũ: +{len(added)} điểm, -{len(removed)} điểm"
              + (f" (thêm {', '.join(added[:8])}{'…' if len(added) > 8 else ''})" if added else "")
              + (f" (bỏ {', '.join(removed[:8])}{'…' if len(removed) > 8 else ''})" if removed else ""))


def main():
    ap = argparse.ArgumentParser(description="Đồng bộ map/<TẦNG>.json + world Webots từ bản đồ đã publish trên backend.")
    ap.add_argument("floors", nargs="+", help="mã tầng, vd F2 F3")
    ap.add_argument("--api", default=os.environ.get("RMMS_API", "http://localhost:5224"))
    ap.add_argument("--user", default=os.environ.get("RMMS_USER", "Admin12345"))
    ap.add_argument("--file", help="đọc bản đồ từ file JSON (kết quả GET /api/v1/floors/<TẦNG>/map) thay vì gọi backend")
    ap.add_argument("--no-world", action="store_true", help="chỉ ghi map/<TẦNG>.json, không chạy build_world.py")
    args = ap.parse_args()
    if args.file and len(args.floors) != 1:
        sys.exit("--file chỉ dùng cho một tầng.")

    api = None
    if not args.file:
        password = os.environ.get("RMMS_PASSWORD") or getpass.getpass(f"Mật khẩu {args.user}: ")
        api = Api(args.api, args.user, password)
    robots = api.get("/api/v1/robots").get("robots", []) if api else []
    types = api.get("/api/v1/robot-types").get("items", []) if api else []

    for floor in args.floors:
        if api:
            status, api_map = api.call("GET", f"/api/v1/floors/{floor}/map")
            if status != 200:
                print(f"{floor}: backend trả {status} (tầng không có hoặc chưa publish bản đồ) → bỏ qua.")
                continue
        else:
            api_map = json.load(open(args.file, encoding="utf-8"))
        path = os.path.join(ROOT, "map", f"{floor}.json")
        old = json.load(open(path, encoding="utf-8")) if os.path.exists(path) else None
        new, warnings = convert(floor, api_map, robots, types, old)
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(new, fh, ensure_ascii=False, indent=1)
            fh.write("\n")
        summary(floor, new, old)
        for w in warnings:
            print(f"   ! {w}")
        if not args.no_world:
            subprocess.run([sys.executable, os.path.join(ROOT, "tools", "build_world.py"), floor], check=True)


if __name__ == "__main__":
    main()
