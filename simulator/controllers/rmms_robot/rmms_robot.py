"""rmms_robot — "bộ não" dùng chung cho mọi robot RMMS trong Webots.

Robot làm đúng 3 việc:
  1. NGHE   kênh rmms/v1/{robotId}/order   → nhận lệnh đi (dãy điểm)
  2. CHẠY   lần lượt qua từng điểm, tới điểm dừng thì dừng chờ, xong thì về trạm sạc
  3. BÁO    kênh rmms/v1/{robotId}/state   mỗi giây (vị trí, pin, đang làm gì)
            kênh rmms/v1/{robotId}/connection   ONLINE khi bật; mất điện thì Mosquitto tự báo OFFLINE

Lệnh nhận được 2 kiểu:
  - có "path"  (mỗi điểm có nodeId + x + y, điểm dừng có stopSeq) → đi đúng theo path   ← cách đã chốt (backend tính đường,
    tránh đoạn đang khoá); "returnPath" là đường từ điểm cuối về trạm; addStop cũng có thể kèm path/returnPath
  - chỉ có "stops" → robot tự tìm đường trong map/<tầng>.json (khi backend không tìm được đường, và với SKIP)

Robot tự biết mình là ai qua robot.getName() (MED-01, SUP-01...), nên mọi robot dùng chung file này.
"""
import heapq
import json
import math
import os
import queue
import sys
import time
from collections import OrderedDict, deque
from datetime import datetime, timezone

from controller import Robot

try:
    import paho.mqtt.client as mqtt
except ImportError:
    mqtt = None

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))


class _Tee:
    """RMMS_LOG=1 → in ra console Webots VÀ ghi thêm vào simulator/logs/<robot>.log (để xem lại sau)."""
    def __init__(self, name):
        os.makedirs(os.path.join(ROOT, "logs"), exist_ok=True)
        self.f = open(os.path.join(ROOT, "logs", f"{name}.log"), "a", encoding="utf-8", buffering=1)
        self.out = sys.stdout

    def write(self, s):
        self.out.write(s)
        self.f.write(s)

    def flush(self):
        self.out.flush()
MQTT_HOST = os.environ.get("MQTT_HOST", "127.0.0.1")
MQTT_PORT = int(os.environ.get("MQTT_PORT", "1883"))

WHEEL_R, TRACK, MAX_WHEEL = 0.08, 0.42, 20.0
STOP_TOL, PASS_TOL = 0.25, 0.45       # sai số khi tới điểm dừng / điểm đi ngang (m)
DWELL_S = 5.0                         # lệnh KHÔNG có compartments (vd gửi tay) → đứng cứng 5 s như cũ
SLOT_FULL_M = 0.10                    # cảm biến ngăn đo < 0.10 m = có hộp hàng; ngăn trống đo 0.30 m
CLOSE_S = 1.5                         # cảm biến xác nhận xong → chờ 1.5 s (đóng ngăn) rồi mới đi
TIMEOUT_BY_ITEM = {"TH": 180, "VT": 300, "MAU": 120}   # hết giờ chờ (giây) theo loại hàng — Prototype v8.2
GRACE_S = 120                         # điểm GIAO hết giờ → báo Operator; im lặng thêm 2 phút thì robot tự đi tiếp (A1_GRACE)
DEPART_S = 15                         # điểm GIAO: ngăn đã trống mà không ai bấm nút → tự đi sau 15 s (A2)
RETURN_WAIT_S = 60                    # điểm RETURN: chờ người lấy hàng hụt ra tối đa 60 s rồi về trạm
STUCK_S = 60                          # THÊM (11/12): đang chạy mà 60 s không tiến thêm 0.5 m về điểm kế → coi là KẸT
STUCK_PROGRESS_M = 0.5                #   (vd hành lang hẹp hơn thân robot) → báo ERROR/OBSTACLE như vật cản thật
STUCK_RETRY_S = 20                    #   rồi 20 s sau tự thử đi tiếp MỘT lần; vẫn kẹt ở đúng chỗ đó thì chờ người
BATTERY_PER_M = 0.15                  # % pin mỗi mét
BATTERY_LOW, BATTERY_CRITICAL = 15, 10   # % — khớp cấu hình backend (Battery.WarningPercent / CriticalPercent)
RESCUE_BATTERY = 60                   # người tới thay/sạc pin tại chỗ (lệnh RECOVER) → pin lên mức này
CHARGE_PER_S = 1.0                    # % pin mỗi giây khi sạc
FULL_PCT = 95                         # tự sạc (sau chuyến, INIT, lúc rảnh): tới mức này thì sẵn sàng
IDLE_CHARGE_PCT = 70                  # rảnh ở trạm mà pin dưới mức này thì tự sạc: đủ pin cho mọi chuyến và tuyến định kỳ
ORDERED_CHARGE_MIN_S = 5              # lệnh CHARGE: sạc tới 100% và ít nhất 5 s, kể cả khi pin đã đầy
SENSORS = ("ds_front", "ds_front_left", "ds_front_right", "ds_diag_left", "ds_diag_right", "ds_left", "ds_right")
LED = {"IDLE": 1, "MOVING": 2, "AT_STOP": 2, "RETURNING": 2, "CHARGING": 3, "ERROR": 4}


def arg(name, default=""):
    for a in sys.argv[1:]:
        if a.startswith(f"--{name}="):
            return a.split("=", 1)[1]
    return default


def wrap(a):
    return (a + math.pi) % (2 * math.pi) - math.pi


def clamp(v, lo, hi):
    return max(lo, min(hi, v))


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ============================================================ bản đồ (chỉ dùng khi lệnh không có "path")
class FloorMap:
    def __init__(self, floor):
        data = json.load(open(os.path.join(ROOT, "map", f"{floor}.json"), encoding="utf-8"))
        self.xy = {n["id"]: (n["x"], n["y"]) for n in data["nodes"]}
        self.adj = {n: [] for n in self.xy}
        for a, b in data["edges"]:
            d = math.dist(self.xy[a], self.xy[b])
            self.adj[a].append((b, d))
            self.adj[b].append((a, d))

    def nearest(self, x, y):
        return min(self.xy, key=lambda n: math.dist((x, y), self.xy[n]))

    def route(self, start, goal):
        best, prev, heap = {start: 0.0}, {}, [(0.0, start)]
        while heap:
            c, n = heapq.heappop(heap)
            if n == goal:
                break
            for m, d in self.adj[n]:
                if c + d < best.get(m, math.inf):
                    best[m], prev[m] = c + d, n
                    heapq.heappush(heap, (c + d, m))
        if goal not in best:
            raise ValueError(f"không có đường {start} → {goal}")
        path = [goal]
        while path[-1] != start:
            path.append(prev[path[-1]])
        return path[::-1]


# ============================================================ MQTT
class Radio:
    """Nối Mosquitto. Không có broker thì robot vẫn chạy, cứ vài giây thử lại."""

    def __init__(self, rid):
        self.rid = rid
        self.inbox = queue.Queue()
        self.backlog = deque()             # sự kiện chưa gửi được vì mất mạng, có mạng lại thì gửi bù đúng thứ tự
        self.client = None
        if mqtt is None:
            print(f"[{rid}] THIẾU paho-mqtt → chạy: pip install paho-mqtt", flush=True)
            return
        c = (mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"webots-{rid}")
             if hasattr(mqtt, "CallbackAPIVersion") else mqtt.Client(client_id=f"webots-{rid}"))
        c.will_set(f"rmms/v1/{rid}/connection", json.dumps({"robotId": rid, "connection": "OFFLINE"}), qos=1, retain=True)
        c.on_connect = self._on_connect
        c.on_message = lambda cl, u, msg: self.inbox.put(msg.payload)
        if os.environ.get("MQTT_USER"):                 # THÊM (11/12): broker có mật khẩu (dev-up truyền vào)
            c.username_pw_set(os.environ["MQTT_USER"], os.environ.get("MQTT_PASS"))
        c.reconnect_delay_set(1, 5)
        c.connect_async(MQTT_HOST, MQTT_PORT, keepalive=10)
        c.loop_start()
        self.client = c
        self.dark_until = None             # giả lập MẤT KẾT NỐI: tới mốc giờ này mới nối lại

    def go_dark(self, seconds, now):
        """Giả lập mất mạng: ngừng vòng mạng → không gửi state, không ping broker.
        Quá 15 s (1.5 × keepalive) broker tự phát last will OFFLINE — y như robot thật rớt Wi-Fi."""
        if self.client is None:
            return
        self.dark_until = now + seconds
        self.client.loop_stop()

    def check_dark(self, now):
        """Hết thời gian mất mạng → bật lại, paho tự nối lại và _on_connect báo ONLINE + nghe lệnh lại."""
        if self.dark_until is not None and now >= self.dark_until:
            self.dark_until = None
            self.client.loop_start()
            if not self.client.is_connected():
                self.client.reconnect_delay_set(1, 5)
            return True
        return False

    def _on_connect(self, client, userdata, flags, rc, props=None):
        client.subscribe(f"rmms/v1/{self.rid}/order", qos=1)
        client.subscribe(f"rmms/v1/{self.rid}/command", qos=1)   # STOP/RESUME khẩn của backend (Hải, 25/11)
        client.publish(f"rmms/v1/{self.rid}/connection",
                       json.dumps({"robotId": self.rid, "connection": "ONLINE", "ts": now_iso()}), qos=1, retain=True)
        print(f"[{self.rid}] MQTT đã kết nối {MQTT_HOST}:{MQTT_PORT}, đang nghe rmms/v1/{self.rid}/order", flush=True)

    @property
    def online(self):
        return self.client is not None and self.dark_until is None and self.client.is_connected()

    def send_state(self, payload):
        self.flush_events()                # sự kiện cũ đi trước: "đã giao xong" phải tới backend trước "đang rảnh ở trạm"
        if self.online:
            self.client.publish(f"rmms/v1/{self.rid}/state", json.dumps(payload), qos=0)

    def send_event(self, payload):
        """Sự kiện một lần (cảm biến ngăn đổi, hết giờ chờ...) — QoS 1 để backend không bỏ sót.
        Mất mạng thì giữ lại kèm giờ xảy ra, có mạng lại mới gửi (contracts/mqtt.md mục 2b)."""
        self.backlog.append(json.dumps({"robotId": self.rid, "ts": now_iso(), **payload}))
        self.flush_events()

    def flush_events(self):
        while self.online and self.backlog:
            self.client.publish(f"rmms/v1/{self.rid}/event", self.backlog.popleft(), qos=1)


# ============================================================ chạy theo điểm + né vật cản
class Driver:
    """Đi lần lượt qua các điểm. Gặp vật cản thì chậm lại, dừng, xoay, vòng qua."""

    def __init__(self, robot, step):
        self.left, self.right = robot.getDevice("left_wheel_motor"), robot.getDevice("right_wheel_motor")
        for m in (self.left, self.right):
            m.setPosition(float("inf"))
            m.setVelocity(0.0)
        self.ds = {n: robot.getDevice(n) for n in SENSORS}
        for s in self.ds.values():
            s.enable(step)
        self.dt = step / 1000.0
        self.v = self.w = 0.0
        self.rotating = False
        self.avoid, self.turn, self.avoid_t, self.bypass = "CLEAR", -1, 0.0, 0.0

    def ranges(self):
        return {n: (2.0 if math.isnan(s.getValue()) else s.getValue()) for n, s in self.ds.items()}

    def stop(self):
        self.v = self.w = 0.0
        self.left.setVelocity(0.0)
        self.right.setVelocity(0.0)

    def toward(self, x, y, heading, tx, ty, max_v, final, moved):
        """Một bước điều khiển tới (tx, ty). Trả về khoảng cách còn lại."""
        d = math.hypot(tx - x, ty - y)
        err = wrap(math.atan2(ty - y, tx - x) - heading)
        r = self.ranges()
        front = min(r["ds_front"], r["ds_front_left"], r["ds_front_right"])
        diag = min(r["ds_diag_left"], r["ds_diag_right"])
        self.avoid_t += self.dt
        if self.avoid == "TURN":                      # đang xoay tìm hướng trống
            v, w = 0.0, self.turn * 1.0
            if front > 0.8 and diag > 0.4:
                self.avoid, self.bypass = "BYPASS", 0.9
            elif self.avoid_t > 7:
                self.turn, self.avoid_t = -self.turn, 0.0
        elif self.avoid == "BYPASS":                  # đi vòng qua vật cản một đoạn
            v, w = 0.3, 0.0
            self.bypass -= moved
            if front < 0.32 or diag < 0.24:
                self.avoid, self.avoid_t = "TURN", 0.0
            elif self.bypass <= 0:
                self.avoid = "CLEAR"
        else:
            if self.rotating and abs(err) < 0.15:
                self.rotating = False
            elif not self.rotating and abs(err) > 0.55:
                self.rotating = True
            if self.rotating:                         # quay tại chỗ cho đúng hướng
                v, w = 0.0, clamp(2.0 * err, -1.6, 1.6)
                if abs(w) < 0.35:
                    w = math.copysign(0.35, err)
            else:
                v = max_v * max(0.0, math.cos(err))
                v = min(v, max(0.08, 0.8 * d)) if final else min(v, max(0.4, 1.2 * d))
                w = clamp(2.0 * err, -1.6, 1.6)
                if front < 0.32 or diag < 0.24:       # sắp đụng: dừng, chọn bên trống hơn để xoay
                    left = r["ds_diag_left"] + r["ds_left"] + r["ds_front_left"]
                    right = r["ds_diag_right"] + r["ds_right"] + r["ds_front_right"]
                    self.turn = 1 if left > right + 0.3 else -1
                    self.avoid, self.avoid_t, v, w = "TURN", 0.0, 0.0, 0.0
                elif front < 0.9:                     # có vật phía trước: chạy chậm lại
                    v *= clamp((front - 0.32) / 0.58, 0.2, 1.0)
        self._apply(v, w)
        return d

    def _apply(self, v, w):
        dv, dw = 1.0 * self.dt, 5.0 * self.dt
        self.v = v if abs(v) < abs(self.v) else clamp(v, self.v - dv, self.v + dv)
        self.w = clamp(w, self.w - dw, self.w + dw)
        left = (self.v - self.w * TRACK / 2) / WHEEL_R
        right = (self.v + self.w * TRACK / 2) / WHEEL_R
        k = max(1.0, abs(left) / MAX_WHEEL, abs(right) / MAX_WHEEL)
        self.left.setVelocity(left / k)
        self.right.setVelocity(right / k)


# ============================================================ robot
class RmmsRobot:
    def __init__(self):
        self.robot = Robot()
        self.step_ms = int(self.robot.getBasicTimeStep())
        self.dt = self.step_ms / 1000.0
        self.rid = self.robot.getName()
        if os.environ.get("RMMS_LOG"):
            sys.stdout = _Tee(self.rid)
        self.floor, self.home_node = arg("floor", "F2"), arg("home", "")
        self.speed = float(arg("speed", "1.0"))
        self.gps, self.compass = self.robot.getDevice("gps"), self.robot.getDevice("compass")
        self.gps.enable(self.step_ms)
        self.compass.enable(self.step_ms)
        self.led = self.robot.getDevice("status_led")
        self.drive = Driver(self.robot, self.step_ms)
        self.map = FloorMap(self.floor)
        self.radio = Radio(self.rid)

        self.x = self.y = self.th = 0.0
        self.prev = None
        self.speed_now = 0.0
        self.battery = 100.0
        self.status = "IDLE"
        self.order_id = None
        self.path, self.i = [], 0          # path = [(nodeId, x, y, stopSeq|None)]
        self.dwell_left = 0.0
        self.at_stop = None
        self.home_xy = None
        self.next_state = 0.0

        # cảm biến ngăn hàng: thiết bị tên slot_1, slot_2... (build_world.py gắn trên khay)
        self.slots = {}
        for k in range(self.robot.getNumberOfDevices()):
            dev = self.robot.getDeviceByIndex(k)
            if dev.getName().startswith("slot_"):
                dev.enable(self.step_ms)
                self.slots[int(dev.getName()[5:])] = dev
        self.slot_full = {i: False for i in self.slots}
        self.slot_dist = {i: 0.3 for i in self.slots}
        self.slot_votes = {i: 0 for i in self.slots}
        self.task_slot, self.task_item, self.stop_info = {}, {}, {}
        self.old_cargo = {}                # ngăn → việc cũ: hàng của chuyến trước chưa ai lấy ra
        self.return_path = None                         # "returnPath" của lệnh: đường về trạm do backend tính
        self.wait = None                   # đang chờ cảm biến ở điểm dừng (xem start_wait)
        self.error = None                  # sự cố đang có, vd "BATTERY_CRITICAL" (status = ERROR)
        self.before_error = None           # trạng thái trước sự cố, để RECOVER chạy tiếp
        self.held = False                  # đang dừng khẩn do người bấm: chỉ người mới cho chạy lại, hệ thống không tự gỡ
        self.low_warned = False            # đã báo pin yếu chưa (báo 1 lần)
        self.synced = False                # chưa nhận trạng thái đầu (INIT) từ backend, xem contracts/mqtt.md mục 2c
        self.sent_status = None            # trạng thái của tin state gần nhất
        self.done_cmds = OrderedDict()     # commandId → lệnh, 200 cái gần nhất (backend có thể gửi trùng)
        self.obstacle_until = None         # FAULT OBSTACLE N: tới mốc giờ này robot tự vượt được vật cản
        self.force_charge = False          # lệnh CHARGE: về trạm thì sạc, kể cả pin còn cao
        self.ordered_until = None          # đang sạc theo lệnh CHARGE: sạc tới 100% và tới mốc giờ này mới xong
        self.mode = "ACTIVE"               # SUSPENDED / MAINTENANCE: không nhận chuyến mới (contracts/mqtt.md v1.1)
        self.stuck = None                  # THÊM (11/12): theo dõi kẹt [khoá điểm đang tới, khoảng cách tốt nhất, giờ tiến gần nhất, giờ xét gần nhất]
        self.stuck_at = None               # chỗ vừa kẹt và đã tự thử lại; qua được điểm đó thì xoá

    def event(self, payload):
        self.radio.send_event({"orderId": self.order_id, **payload})

    # ---- cảm biến ngăn hàng ------------------------------------------------
    def read_slots(self):
        """Đọc cảm biến từng ngăn. Ngăn nào đổi trạng thái thì in ra + báo backend."""
        for i, dev in self.slots.items():
            v = dev.getValue()
            v = 0.3 if math.isnan(v) else v
            raw = v < SLOT_FULL_M
            self.slot_votes[i] = self.slot_votes[i] + 1 if raw != self.slot_full[i] else 0
            full = raw if self.slot_votes[i] >= 3 else self.slot_full[i]   # chống nhiễu: 3 lần liền mới tin
            if full != self.slot_full[i]:
                self.slot_votes[i] = 0
                print(f"[{self.rid}] CẢM BIẾN ngăn {i}: {'TRỐNG → CÓ HÀNG' if full else 'CÓ HÀNG → TRỐNG'}"
                      f"  (khoảng cách đo được {self.slot_dist[i]:.2f} m → {v:.2f} m)", flush=True)
                self.event({"type": "SLOT", "slot": i, "occupied": full, "distanceM": round(v, 3),
                                       "taskId": self._slot_task(i)})
                self.slot_dist[i] = v                  # số đo lúc trạng thái ổn định gần nhất
                self.old_cargo.pop(i, None)            # ngăn vừa đổi: hàng cũ đã được lấy ra
            self.slot_full[i] = full

    def _slot_task(self, slot):
        if slot in self.old_cargo:
            return self.old_cargo[slot]
        return next((t for t, s in self.task_slot.items() if s == slot), None)

    def start_wait(self, seq):
        """Tới điểm dừng: nếu biết việc nào nằm ngăn nào thì CHỜ CẢM BIẾN, không thì đứng cứng 5 s."""
        stop = self.stop_info.get(seq) or {}
        tasks = [t for t in stop.get("taskIds", []) if self.task_slot.get(t) in self.slots]
        if not tasks:
            self.wait, self.dwell_left = None, DWELL_S
            return f"chờ {DWELL_S:.0f} s (lệnh không có compartments)"
        action = str(stop.get("action", "")).upper()
        load = action.startswith("PICK")
        if action == "RETURN":
            timeout = stop.get("timeoutSec") or RETURN_WAIT_S
        else:
            timeout = stop.get("timeoutSec") or min(
                TIMEOUT_BY_ITEM.get(str(self.task_item.get(t) or "").split("-")[0], 180) for t in tasks)
        # Điểm LẤY không có graceSec: hết giờ thì chờ Operator mãi (A5). Điểm GIAO: graceSec hoặc 2 phút (A1_GRACE).
        grace = stop.get("graceSec") or (None if load else GRACE_S)
        self.wait = {"seq": seq, "load": load, "action": "PICKUP" if load else action if action == "RETURN" else "DELIVER",
                     "tasks": tasks, "slots": [self.task_slot[t] for t in tasks],
                     "phase": "WAITING", "left": float(timeout), "timeout": float(timeout), "confirmedBy": None,
                     "grace": None if grace is None else float(grace), "button": False,
                     "depart": float(stop.get("departSec") or DEPART_S)}
        return (f"chờ y tá {'ĐẶT hàng vào' if load else 'LẤY hàng ra khỏi'} ngăn "
                f"{', '.join(map(str, self.wait['slots']))} (hết giờ sau {timeout:.0f} s)")

    def update_wait(self):
        """Gọi mỗi bước khi đang AT_STOP có chờ cảm biến. Trả True khi được phép đi tiếp."""
        w = self.wait
        # Lấy hàng: ngăn còn hàng cũ thì chưa tính là có hàng, người ở điểm lấy phải bỏ hàng cũ ra trước.
        missing = [t for t in w["tasks"] if self.slot_full[self.task_slot[t]] != w["load"] or w["load"] and self.task_slot[t] in self.old_cargo]
        if w["phase"] == "CLOSING":
            w["left"] -= self.dt
            return w["left"] <= 0
        if w["phase"] == "DEPARTING":                  # A2: ngăn đã trống, chờ nút bấm hoặc tự đi sau departSec
            w["left"] -= self.dt
            if w["button"] or w["left"] <= 0:
                why = "Y tá bấm nút" if w["button"] else f"Không ai bấm nút sau {w['depart']:.0f} s"
                print(f"[{self.rid}] {why} → đóng ngăn, đi tiếp", flush=True)
                self.done_stop(w, "SENSOR", button=w["button"])
            return False
        if not missing or w["confirmedBy"]:
            by = w["confirmedBy"] or "SENSOR"
            # Operator cho đi khi ngăn chưa đúng (người nhận vắng / kho chưa xếp đủ): log phải nói thật ngăn nào còn hàng hoặc còn trống.
            slots = ", ".join(str(self.task_slot[t]) for t in missing)
            if not missing:
                what = "đã lấy đủ hàng" if w["load"] else "đã giao xong, ngăn trống"
            elif w["load"]:
                what = f"đi với phần đã có, ngăn {slots} chưa có hàng"
            else:
                what = f"cho đi tiếp, ngăn {slots} vẫn còn hàng"
            print(f"[{self.rid}] {'CẢM BIẾN xác nhận' if by == 'SENSOR' else 'OPERATOR bấm xác nhận'}: {what}", flush=True)
            if by == "SENSOR" and w["action"] == "DELIVER" and not w["button"]:
                w["phase"], w["left"] = "DEPARTING", w["depart"]
                return False
            self.done_stop(w, by, button=True if by == "SENSOR" and w["action"] == "DELIVER" else None)
            return False
        if w["phase"] == "TIMEOUT" and w["grace"] is None:   # A5: chờ Operator (CONFIRM / EXTEND), không tự đi
            return False
        w["left"] -= self.dt
        if w["left"] > 0:
            return False
        if w["action"] == "RETURN":                    # không ai lấy hàng hụt ra → vẫn về trạm, hàng ở trên robot
            print(f"[{self.rid}] Điểm RETURN {w['seq']}: hết {w['timeout']:.0f} s, còn {missing} → về trạm", flush=True)
            self.done_stop(w, "TIMER")
            return False
        if w["phase"] == "WAITING":                    # hết giờ lần 1 → báo Operator
            kind = "PICKUP_SHORT" if w["load"] else "NOT_RECEIVED"
            after = "chờ Operator" if w["grace"] is None else f"im lặng {w['grace']:.0f} s thì tự đi"
            print(f"[{self.rid}] HẾT GIỜ CHỜ ở điểm {w['seq']}: {kind} {missing} → báo Operator "
                  f"(xác nhận / chờ thêm), {after}", flush=True)
            self.event({"type": kind, "stopSeq": w["seq"], "taskIds": missing})
            w["phase"], w["left"] = "TIMEOUT", w["grace"] or 0.0
            return False
        kind = "PICKUP_FAILED" if w["load"] else "DELIVERY_FAILED"   # hết cả 2 phút → tự đi, hàng mang về
        print(f"[{self.rid}] Không ai xử lý: {kind} {missing} → tự đi tiếp", flush=True)
        self.event({"type": kind, "stopSeq": w["seq"], "taskIds": missing})
        return True

    def done_stop(self, w, by, button=None):
        """Báo STOP_DONE rồi đóng ngăn 1.5 s. button: điểm GIAO có người bấm nút hay robot tự đi (A2)."""
        payload = {"type": "STOP_DONE", "stopSeq": w["seq"], "by": by, "taskIds": w["tasks"], "action": w["action"]}
        if button is not None:
            payload["button"] = button
        self.event(payload)
        w["phase"], w["left"] = "CLOSING", CLOSE_S

    def add_stop(self, o):
        """addStop (lệnh RETURN): thêm điểm dừng vào lệnh đang chạy, vd mang hàng hụt về điểm lấy (A10).
        Nhận khi orderId trùng lệnh đang chạy, kể cả khi robot vừa xong điểm cuối và đang về trạm."""
        add = o["addStop"]
        if not self.order_id or o.get("orderId") != self.order_id:
            print(f"[{self.rid}] Bỏ qua addStop của lệnh {o.get('orderId')} (đang chạy {self.order_id})", flush=True)
            return
        seq = add.get("seq")
        if seq in self.stop_info:
            return
        self.stop_info[seq] = add
        if o.get("path"):                                # backend tính đường từ điểm cuối của lệnh tới điểm mới
            added = self.path_from_order(o)
            if self.status == "RETURNING":
                self.path, self.i = added, 0
            else:
                self.path += added[1:] if self.path and added and added[0][0] == self.path[-1][0] else added
            self.return_path = o.get("returnPath")
        else:
            if self.status == "RETURNING":               # bỏ đường về trạm, đi tới điểm mới trước
                start = self.map.nearest(self.x, self.y)
                self.path, self.i = [], 0
            else:                                        # còn đang ở / tới điểm dừng → nối sau điểm cuối
                start = self.path[-1][0] if self.path and self.path[-1][0] in self.map.xy else self.map.nearest(self.x, self.y)
            nodes = self.map.route(start, add["nodeId"])
            if self.path:                                # điểm đầu của đường mới là điểm cuối đang có
                nodes = nodes[1:] or [add["nodeId"]]
            self.path += [(nid, *self.map.xy[nid], None) for nid in nodes]
            self.path[-1] = (*self.path[-1][:3], seq)
            self.return_path = None
        if self.status == "RETURNING":
            self.status = "MOVING"
        print(f"[{self.rid}] THÊM điểm dừng {seq} {add.get('action')} tại {add['nodeId']} cho {self.order_id} "
              f"(việc {add.get('taskIds', [])})", flush=True)

    def skip_stops(self, o):
        """SKIP: bỏ các điểm dừng stopSeqs của lệnh đang chạy, tìm lại đường qua các điểm còn lại (hết điểm thì về trạm)."""
        seqs = set(o.get("stopSeqs") or [])
        if not self.order_id or o.get("orderId") != self.order_id or not seqs:
            print(f"[{self.rid}] Bỏ qua SKIP của lệnh {o.get('orderId')} (đang chạy {self.order_id})", flush=True)
            return
        left = [p[3] for p in self.path[self.i:] if p[3] is not None and p[3] not in seqs]
        if self.status == "AT_STOP" and self.at_stop in seqs:
            self.status, self.at_stop, self.wait = "MOVING", None, None
        for s in seqs:
            self.stop_info.pop(s, None)
        print(f"[{self.rid}] BỎ điểm dừng {sorted(seqs)} của {self.order_id}", flush=True)
        if self.status == "AT_STOP":                     # đang chờ ở điểm khác: chỉ thay phần đường sau điểm này
            rest = self.path_from_order({"stops": [self.stop_info[s] for s in left if s != self.at_stop and s in self.stop_info]},
                                        start=self.path[self.i][0])
            self.path = self.path[:self.i + 1] + rest
            return
        self.path = self.path_from_order({"stops": [self.stop_info[s] for s in left if s in self.stop_info]})
        self.i = 0
        if not self.path and self.status in ("MOVING", "RETURNING"):
            self.go_home()

    # ---- vị trí ----------------------------------------------------------
    def sense(self):
        gx, gy, _ = self.gps.getValues()
        n = self.compass.getValues()
        if not math.isnan(gx):
            self.x, self.y = gx, gy
            self.th = math.atan2(n[0], n[1])          # la bàn → hướng: 0 = đông, π/2 = bắc
        moved = math.dist(self.prev, (self.x, self.y)) if self.prev else 0.0
        self.prev = (self.x, self.y)
        self.speed_now = 0.8 * self.speed_now + 0.2 * moved / self.dt
        return moved if moved < 1.0 else 0.0

    # ---- lệnh ------------------------------------------------------------
    def path_from_order(self, o, start=None):
        if o.get("path"):                             # backend đã tính đường → đi đúng như vậy
            return [(p.get("nodeId", "?"), float(p["x"]), float(p["y"]), p.get("stopSeq")) for p in o["path"]]
        cur = start or self.map.nearest(self.x, self.y)   # chỉ có điểm dừng → tạm tự tìm đường trong bản đồ
        out = []
        for s in sorted(o.get("stops", []), key=lambda s: s.get("seq", 0)):
            nodes = self.map.route(cur, s["nodeId"])
            for k, nid in enumerate(nodes):
                if out and out[-1][0] == nid:
                    continue
                # Đang đứng sẵn ở đó thì bỏ qua, trừ khi đó chính là điểm dừng.
                if not out and k < len(nodes) - 1 and (nid == start or start is None and math.dist((self.x, self.y), self.map.xy[nid]) < 0.3):
                    continue
                x, y = self.map.xy[nid]
                out.append((nid, x, y, s.get("seq") if k == len(nodes) - 1 else None))
            cur = s["nodeId"]
        return out

    def handle(self, raw):
        try:
            o = json.loads(raw)
        except ValueError:
            print(f"[{self.rid}] Bỏ qua lệnh không phải JSON", flush=True)
            return
        cmd = str(o.get("command", "")).upper()
        cid = o.get("commandId")
        name = cmd or "ORDER"
        if cid:                                         # backend gửi "ít nhất 1 lần" → có thể trùng, bỏ lệnh đã làm
            if cid in self.done_cmds:                   # chỉ báo lại COMMAND_DONE: tin trước có thể đã mất, backend gửi lại
                self.event({"type": "COMMAND_DONE", "command": self.done_cmds[cid], "commandId": cid})
                return
            self.done_cmds[cid] = name
            while len(self.done_cmds) > 200:
                self.done_cmds.popitem(last=False)
        self.do(o, cmd)
        if cid:                                         # mọi lệnh có commandId (cả order) đều trả COMMAND_DONE
            self.event({"type": "COMMAND_DONE", "command": name, "commandId": cid})

    def do(self, o, cmd):
        if cmd == "STOP":                               # DỪNG KHẨN (nút đỏ của Operator): đứng yên, GIỮ lệnh đang dở
            self.held = o.get("by") == "OPERATOR" or (self.held and self.error == "OPERATOR_STOP")
            if self.error != "OPERATOR_STOP":
                self.before_error = self.status if self.status != "ERROR" else self.before_error
                self.status, self.error = "ERROR", "OPERATOR_STOP"
                self.drive.stop()
                print(f"[{self.rid}] DỪNG KHẨN theo lệnh Operator", flush=True)
            return
        if "addStop" in o:                              # lệnh RETURN của backend (topic command)
            self.add_stop(o)
            return
        if cmd == "SKIP":                               # backend bỏ điểm giao (đi một phần): không ghé các điểm này nữa
            self.skip_stops(o)
            return
        if cmd == "CHARGE":                             # về trạm sạc ngay (Operator bấm Sạc, hoặc giao tay xong → về sạc)
            self.path, self.i, self.order_id, self.wait, self.at_stop, self.obstacle_until = [], 0, None, None, None, None
            self.error, self.before_error, self.force_charge = None, None, True
            self.go_home()
            return
        if cmd == "BUTTON":                             # y tá bấm nút trên robot: "đã lấy xong, đi đi" (A2)
            if self.wait and not self.wait["load"]:
                self.wait["button"] = True
            return
        if cmd == "RESUME":                             # bỏ dừng khẩn → chạy tiếp lệnh đang dở (không tự nhận lệnh mới)
            if self.held and self.error == "OPERATOR_STOP" and o.get("by") != "OPERATOR":
                self.obstacle_until = None              # hệ thống coi như hết vật cản, nhưng robot vẫn đứng chờ người
                print(f"[{self.rid}] Đang dừng khẩn do Operator bấm, bỏ qua lệnh chạy tiếp tự động", flush=True)
                return
            if self.error == "OPERATOR_STOP" and self.obstacle_until == math.inf and o.get("by") == "OPERATOR":
                self.obstacle_until = None              # đang chờ người gỡ vật cản: người bấm chạy tiếp là đường đã thông
                self.event({"type": "RECOVERED", "error": "OBSTACLE"})
            if self.error == "OPERATOR_STOP" and self.obstacle_until is not None:   # vật cản trước lúc dừng khẩn vẫn còn đó
                self.error = "OBSTACLE"
                print(f"[{self.rid}] Hết dừng khẩn, còn vật cản: đứng chờ", flush=True)
                return
            if self.error == "OBSTACLE":                # Operator cho chạy tiếp khi vật cản đã được dọn
                self.status, self.error, self.obstacle_until = self.before_error or "IDLE", None, None
                print(f"[{self.rid}] Operator cho chạy tiếp sau vật cản → {self.status}", flush=True)
            if self.error == "OPERATOR_STOP":
                self.status, self.error = self.before_error or "IDLE", None
                print(f"[{self.rid}] Hết dừng khẩn → {self.status}", flush=True)
            return
        if cmd == "SUSPEND":                            # tạm ngưng: làm nốt việc đang có rồi về trạm, không nhận chuyến mới
            self.mode = "SUSPENDED"
            print(f"[{self.rid}] TẠM NGƯNG: không nhận chuyến mới", flush=True)
            return
        if cmd == "MAINTENANCE":                        # bảo trì: dừng tại chỗ, thôi sạc, không nhận chuyến mới
            self.path, self.i, self.order_id, self.wait, self.at_stop, self.obstacle_until = [], 0, None, None, None, None
            self.status, self.error, self.before_error, self.force_charge, self.ordered_until = "IDLE", None, None, False, None
            self.mode = "MAINTENANCE"
            self.drive.stop()
            print(f"[{self.rid}] BẢO TRÌ: đứng yên tại chỗ", flush=True)
            return
        if cmd == "ACTIVATE":                           # kích hoạt lại / đưa về hoạt động: nhận chuyến như thường, xoá lỗi
            if self.status == "ERROR":
                self.path, self.i, self.order_id, self.wait, self.at_stop, self.obstacle_until = [], 0, None, None, None, None
                self.status, self.error, self.before_error = "IDLE", None, None
                self.drive.stop()
            self.mode = "ACTIVE"
            print(f"[{self.rid}] HOẠT ĐỘNG lại", flush=True)
            if self.status == "IDLE" and not self.at_home():   # đang đứng giữa đường: về trạm, không chắn lối robot khác
                self.force_charge = self.battery < IDLE_CHARGE_PCT
                self.go_home()
            return
        if cmd == "INIT":                               # trạng thái đầu theo database; chỉ nhận một lần, khi chưa làm gì
            if not self.synced:
                self.battery = clamp(float(o.get("battery", self.battery)), 0.0, 100.0)
                if str(o.get("status", "")).upper() == "CHARGING" and self.status == "IDLE":
                    self.status = "CHARGING"
                mode = str(o.get("mode", "ACTIVE")).upper()
                self.mode = mode if mode in ("ACTIVE", "SUSPENDED", "MAINTENANCE") else "ACTIVE"
                self.synced = True
                print(f"[{self.rid}] INIT từ backend: pin {self.battery:.0f}%, {self.status}, {self.mode}", flush=True)
                self.send_state()
            return
        if cmd == "CANCEL":                             # huỷ chuyến (cả khi đang dừng khẩn hoặc báo lỗi): đứng yên, hết lỗi
            self.path, self.i, self.order_id, self.wait, self.obstacle_until = [], 0, None, None, None
            self.status, self.error, self.before_error, self.force_charge, self.ordered_until = "IDLE", None, None, False, None
            self.drive.stop()
            print(f"[{self.rid}] Huỷ lệnh, đứng yên", flush=True)
            return
        if cmd == "CONFIRM":                            # Operator bấm "Đã lấy hàng" / "Cho đi tiếp"
            if self.wait:
                self.wait["confirmedBy"] = "OPERATOR"
            return
        if cmd == "FAULT":                              # GIẢ LẬP SỰ CỐ để thử WF-04 (chỉ dùng khi test/demo)
            fault = str(o.get("fault", "")).upper()
            if fault == "BATTERY":                      # pin tụt về mức X — chạy tiếp vài mét là chạm ngưỡng nguy hiểm
                self.battery = float(o.get("value", BATTERY_CRITICAL + 2))
                self.low_warned = False                 # ≤ 15% thì vẫn báo BATTERY_LOW như pin tụt thật (B6)
                print(f"[{self.rid}] GIẢ LẬP: pin tụt còn {self.battery:.0f}%", flush=True)
            elif fault == "OFFLINE":                    # rớt mạng N giây, robot VẪN chạy tiếp lệnh đang có
                sec = float(o.get("seconds", 20))
                print(f"[{self.rid}] GIẢ LẬP: MẤT KẾT NỐI {sec:.0f} s — vẫn chạy lệnh đang có, không báo được về", flush=True)
                self.radio.go_dark(sec, self.robot.getTime())
            elif fault == "OBSTACLE":                   # vật cản chắn đường: đứng yên, báo ERROR/OBSTACLE
                sec = float(o.get("seconds", 0))         # > 0: tự vượt được sau N giây; 0: chờ người (RESUME/RECOVER/CANCEL)
                if self.status != "ERROR":
                    self.before_error = self.status
                self.status, self.error = "ERROR", "OBSTACLE"
                self.obstacle_until = self.robot.getTime() + sec if sec > 0 else math.inf
                self.drive.stop()
                print(f"[{self.rid}] GIẢ LẬP: VẬT CẢN, đứng yên"
                      + (f", tự vượt sau {sec:.0f} s" if sec > 0 else ", chờ người dọn"), flush=True)
            return
        if cmd == "RECOVER":                            # người tới xử lý: thay/sạc pin tại chỗ rồi cho chạy tiếp
            if self.error and self.error != "OPERATOR_STOP":   # dừng khẩn thì phải RESUME, không phải RECOVER
                print(f"[{self.rid}] ĐÃ XỬ LÝ sự cố {self.error} → pin {max(self.battery, RESCUE_BATTERY):.0f}%, "
                      f"chạy tiếp", flush=True)
                self.event({"type": "RECOVERED", "error": self.error})
                if self.error != "OBSTACLE":
                    self.battery = max(self.battery, RESCUE_BATTERY)
                    self.low_warned = False
                self.status, self.error, self.obstacle_until = self.before_error or "IDLE", None, None
            return
        if cmd == "EXTEND":                             # Operator bấm "Chờ thêm"
            if self.wait and self.wait["phase"] == "TIMEOUT":
                self.wait["phase"], self.wait["left"] = "WAITING", float(o.get("seconds", 120))
                self.wait["timeout"] = self.wait["left"]
                print(f"[{self.rid}] Operator cho chờ thêm {self.wait['left']:.0f} s", flush=True)
            return
        if o.get("orderId") and o.get("orderId") == self.order_id:   # gửi lại đúng chuyến đang chạy: không chạy lại từ đầu
            print(f"[{self.rid}] Bỏ qua lệnh {self.order_id} gửi lại", flush=True)
            return
        if self.mode != "ACTIVE":                       # đang tạm ngưng hoặc bảo trì: backend không giao, lệnh lạc thì bỏ
            print(f"[{self.rid}] Đang {self.mode}, bỏ qua lệnh {o.get('orderId')}", flush=True)
            return
        try:
            path = self.path_from_order(o)
        except (KeyError, ValueError) as e:
            print(f"[{self.rid}] Lệnh lỗi: {e}", flush=True)
            self.status = "ERROR"
            return
        if not path:
            print(f"[{self.rid}] Lệnh không có điểm nào", flush=True)
            return
        self.order_id, self.path, self.i, self.at_stop, self.wait = o.get("orderId"), path, 0, None, None
        left = {i: self._slot_task(i) for i, full in self.slot_full.items() if full}
        self.task_slot = {c["taskId"]: int(c["slot"]) for c in o.get("compartments", []) if c.get("taskId")}
        self.old_cargo = {i: t for i, t in left.items() if t is None or self.task_slot.get(t) != i}   # đúng việc, đúng ngăn thì khỏi lấy ra
        self.task_item = {c["taskId"]: c.get("item") for c in o.get("compartments", []) if c.get("taskId")}
        self.stop_info = {s.get("seq"): s for s in o.get("stops", [])}
        self.return_path = o.get("returnPath")
        self.force_charge = False
        if self.error == "OPERATOR_STOP":              # đang dừng khẩn: giữ chuyến mới, đứng yên tới khi được cho chạy tiếp
            self.before_error = "MOVING"
        else:
            self.status = "MOVING"
        self.synced = True                             # đã nhận việc thì không nhận INIT nữa
        kind = "path (backend tính đường)" if o.get("path") else "stops (robot tự tìm đường)"
        print(f"[{self.rid}] NHẬN LỆNH {self.order_id} kiểu {kind}: "
              + " → ".join(p[0] + (f"[dừng {p[3]}]" if p[3] is not None else "") for p in path), flush=True)

    def at_home(self):
        return math.dist((self.x, self.y), self.home_xy) < 0.5

    def go_home(self):
        node = self.home_node or self.map.nearest(*self.home_xy)
        back = self.return_path
        self.return_path = None
        if back and math.dist((self.x, self.y), (float(back[0]["x"]), float(back[0]["y"]))) < 0.5:   # đường về do backend tính
            self.path = [(p.get("nodeId", "?"), float(p["x"]), float(p["y"]), None) for p in back[1:]] + [("HOME", *self.home_xy, None)]
        else:
            nodes = self.map.route(self.map.nearest(self.x, self.y), node)
            self.path = [(n, *self.map.xy[n], None) for n in nodes] + [("HOME", *self.home_xy, None)]
        self.i, self.status = 0, "RETURNING"
        print(f"[{self.rid}] Xong lệnh {self.order_id} → về trạm {node}", flush=True)

    # ---- mỗi bước ------------------------------------------------------------
    def update(self, moved):
        if self.status == "CHARGING":
            self.battery = min(100.0, self.battery + CHARGE_PER_S * self.dt)
            ordered = self.ordered_until is not None
            if (self.battery >= 100 and self.robot.getTime() >= self.ordered_until) if ordered else self.battery >= FULL_PCT:
                self.status, self.ordered_until = "IDLE", None
            self.drive.stop()
            return
        self.battery = max(0.0, self.battery - BATTERY_PER_M * moved)
        if self.status == "ERROR":                       # đang sự cố → đứng yên chờ người (lệnh RECOVER)
            self.drive.stop()
            if self.obstacle_until is not None and self.robot.getTime() >= self.obstacle_until:
                self.obstacle_until = None
                self.event({"type": "RECOVERED", "error": "OBSTACLE"})   # đang dừng khẩn cũng báo, để backend đóng sự cố vật cản
                if self.error == "OBSTACLE":
                    self.status, self.error = self.before_error or "IDLE", None
                print(f"[{self.rid}] Hết vật cản → {self.error or 'chạy tiếp'}", flush=True)
            return
        if self.check_battery():
            return
        if self.status == "IDLE" and self.battery < IDLE_CHARGE_PCT and self.synced and self.mode == "ACTIVE" and self.at_home():
            self.status = "CHARGING"
            print(f"[{self.rid}] Rảnh ở trạm, pin {self.battery:.0f}% → tự sạc", flush=True)
            return
        if self.status == "AT_STOP":
            self.drive.stop()
            if self.wait:                                # chờ cảm biến ngăn hàng
                go = self.update_wait()
            else:                                        # không có thông tin ngăn → đứng cứng 5 s
                self.dwell_left -= self.dt
                go = self.dwell_left <= 0
                if go:
                    stop = self.stop_info.get(self.at_stop) or {}
                    self.event({"type": "STOP_DONE", "stopSeq": self.at_stop, "by": "TIMER",
                                "taskIds": stop.get("taskIds", []), "action": stop.get("action")})
            if go:
                self.status, self.at_stop, self.wait = "MOVING", None, None
                self.i += 1
                self._after_point()
            return
        if self.status not in ("MOVING", "RETURNING") or self.i >= len(self.path):
            self.drive.stop()
            return
        nid, tx, ty, stop = self.path[self.i]
        last = self.i == len(self.path) - 1
        tol = STOP_TOL if (stop is not None or last) else PASS_TOL
        d = self.drive.toward(self.x, self.y, self.th, tx, ty, self.speed, stop is not None or last, moved)
        if self.check_stuck(d):
            return
        if d < tol:
            if stop is not None and self.status == "MOVING":
                self.status, self.at_stop = "AT_STOP", stop
                self.drive.stop()
                print(f"[{self.rid}] TỚI điểm dừng {stop}: {nid} — {self.start_wait(stop)}", flush=True)
                self.send_state()
                return
            self.i += 1
            self._after_point()

    def check_stuck(self, d):
        """THÊM (11/12): robot chỉ né bằng cảm biến, chỗ quá hẹp sẽ xoay mãi mà vẫn báo MOVING.
        Không tiến thêm STUCK_PROGRESS_M về điểm đang tới trong STUCK_S giây → dừng, báo ERROR/OBSTACLE
        (backend mở sự cố "Vật cản trên đường"), STUCK_RETRY_S giây sau tự thử lại (RECOVERED, như FAULT OBSTACLE N).
        Thử lại rồi mà vẫn kẹt trên đường tới đúng điểm đó (vd robot hỏng đứng chắn cửa khoa) thì chờ người, không thử mãi."""
        now = self.robot.getTime()
        key = (self.order_id, self.i, self.status)
        if self.stuck_at != key:
            self.stuck_at = None
        s = self.stuck
        if s is None or s[0] != key or now - s[3] > 1.0:     # điểm mới / vừa dừng-chạy lại → đếm lại từ đầu
            self.stuck = [key, d, now, now]
            return False
        s[3] = now
        if d < s[1] - STUCK_PROGRESS_M:                      # có tiến → ghi mốc mới
            s[1], s[2] = d, now
            return False
        if now - s[2] < STUCK_S:
            return False
        self.stuck = None
        self.before_error = self.status
        self.status, self.error = "ERROR", "OBSTACLE"
        again, self.stuck_at = self.stuck_at == key, key
        self.obstacle_until = math.inf if again else now + STUCK_RETRY_S
        self.drive.stop()
        print(f"[{self.rid}] KẸT: {STUCK_S} s không tiến được về {self.path[self.i][0]} → báo vật cản, "
              + ("đã thử lại rồi nên chờ người" if again else f"thử lại sau {STUCK_RETRY_S} s"), flush=True)
        self.send_state()
        return True

    def check_battery(self):
        """Pin ≤ 15%: báo BATTERY_LOW một lần. Pin ≤ 10% khi đang làm việc: DỪNG TẠI CHỖ, báo BATTERY_CRITICAL
        (hàng vẫn trong ngăn) → backend/Operator quyết: cứu tại chỗ (RECOVER) hay giao việc cho robot khác.
        Trả True nếu vừa dừng vì pin."""
        # Đang về sạc theo lệnh CHARGE thì không dừng vì pin: robot pin thấp vẫn phải tự về được trạm.
        working = self.status in ("MOVING", "AT_STOP") or (self.status == "RETURNING" and not self.force_charge)
        if working and self.battery <= BATTERY_LOW and not self.low_warned:
            self.low_warned = True
            print(f"[{self.rid}] PIN YẾU {self.battery:.0f}% (≤ {BATTERY_LOW}%)", flush=True)
            self.event({"type": "BATTERY_LOW", "battery": int(self.battery), "orderId": self.order_id})
        if working and self.battery <= BATTERY_CRITICAL:
            self.before_error, self.status, self.error = self.status, "ERROR", "BATTERY_CRITICAL"
            self.drive.stop()
            cargo = [{"slot": i, "taskId": self._slot_task(i)} for i in sorted(self.slots) if self.slot_full[i]]
            print(f"[{self.rid}] HẾT PIN GIỮA ĐƯỜNG {self.battery:.0f}% tại ({self.x:.1f}, {self.y:.1f}) → dừng, "
                  f"chờ người. Hàng đang chở: {cargo or 'không'}", flush=True)
            self.event({"type": "BATTERY_CRITICAL", "battery": int(self.battery), "orderId": self.order_id,
                                   "x": round(self.x, 2), "y": round(self.y, 2), "cargo": cargo})
            self.send_state()
            return True
        return False

    def _after_point(self):
        if self.i < len(self.path):
            return
        self.drive.stop()
        if self.status == "RETURNING":
            self.status = "CHARGING" if self.battery < FULL_PCT or self.force_charge else "IDLE"
            self.ordered_until = self.robot.getTime() + ORDERED_CHARGE_MIN_S if self.force_charge else None
            self.order_id, self.force_charge = None, False
            print(f"[{self.rid}] Đã về trạm, {'sạc pin' if self.status == 'CHARGING' else 'sẵn sàng'}", flush=True)
        else:
            self.go_home()

    def send_state(self):
        self.sent_status = (self.status, self.at_stop)
        nxt = self.path[self.i][0] if self.status in ("MOVING", "RETURNING") and self.i < len(self.path) else None
        self.radio.send_state({
            "robotId": self.rid, "ts": now_iso(), "floor": self.floor,
            "x": round(self.x, 2), "y": round(self.y, 2), "theta": round(self.th, 3),
            "battery": int(round(self.battery)), "speed": round(self.speed_now, 2),
            "status": self.status, "orderId": self.order_id, "nextNodeId": nxt, "atStopSeq": self.at_stop,
            "atNodeId": self.path[self.i][0] if self.at_stop is not None and self.i < len(self.path) else None,
            "synced": self.synced,
            "error": self.error,                     # THÊM (24/11): mã sự cố khi status = ERROR, vd BATTERY_CRITICAL
            "stoppedBy": "OPERATOR" if self.held and self.error == "OPERATOR_STOP" else None,   # dừng khẩn do người bấm (v1.4)
            # THÊM (22/11): trạng thái từng ngăn theo cảm biến + đang chờ gì ở điểm dừng
            "compartments": [{"slot": i, "occupied": self.slot_full[i], "taskId": self._slot_task(i)}
                             for i in sorted(self.slots)],
            "wait": None if not self.wait else {
                "stopSeq": self.wait["seq"], "expect": "LOAD" if self.wait["load"] else "UNLOAD",
                "slots": self.wait["slots"], "phase": self.wait["phase"], "leftSec": round(self.wait["left"]), "timeoutSec": round(self.wait["timeout"])},
        })

    def run(self):
        self.robot.step(self.step_ms)
        self.robot.step(self.step_ms)
        self.sense()
        self.home_xy = (self.x, self.y)
        print(f"[{self.rid}] SẴN SÀNG tại {self.home_node} ({self.x:.2f}, {self.y:.2f}) tầng {self.floor}", flush=True)
        while self.robot.step(self.step_ms) != -1:
            moved = self.sense()
            self.read_slots()
            while not self.radio.inbox.empty():
                self.handle(self.radio.inbox.get())
            if self.radio.check_dark(self.robot.getTime()):
                print(f"[{self.rid}] CÓ MẠNG LẠI → nối lại broker, báo ONLINE", flush=True)
            self.update(moved)
            led = LED.get(self.status, 1)
            if self.wait:                                 # trắng = đang chờ hàng; đỏ = hết giờ chờ
                led = 4 if self.wait["phase"] == "TIMEOUT" else 5
            self.led.set(led)
            t = time.monotonic()                          # giờ THẬT: Webots chạy chậm vẫn báo đủ 1 tin/giây
            if t >= self.next_state or self.sent_status != (self.status, self.at_stop):
                self.next_state = t + 1.0
                self.send_state()


if __name__ == "__main__":
    RmmsRobot().run()
