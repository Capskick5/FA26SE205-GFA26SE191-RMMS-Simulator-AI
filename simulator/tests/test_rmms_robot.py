"""Kiểm tra bộ não robot (rmms_robot.py) KHÔNG cần Webots và Mosquitto: thư viện `controller` và `paho` được thay bằng bản giả
(bánh xe và GPS hoàn hảo, đường trống; broker chỉ ghi lại tin đã gửi). Giờ tính theo bước mô phỏng nên chạy rất nhanh.

Chạy: python -m unittest discover -s simulator/tests -v"""
import contextlib
import importlib
import io
import json
import math
import os
import sys
import time
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
STEP_MS = 32
HOME = "F2-CS-PH"
MAP = json.load(open(os.path.join(HERE, "..", "map", "F2.json"), encoding="utf-8"))
XY = {n["id"]: (n["x"], n["y"]) for n in MAP["nodes"]}


class Device:
    """Một thiết bị Webots giả: động cơ, GPS, la bàn, cảm biến khoảng cách, cảm biến ngăn."""
    def __init__(self, robot, name):
        self.robot, self.name = robot, name

    def getName(self):
        return self.name

    def setVelocity(self, value):
        self.robot.wheel[self.name] = value

    def getValue(self):
        if self.name.startswith("slot_"):
            return 0.02 if self.robot.full[int(self.name[5:])] else 0.30
        return 2.0

    def getValues(self):
        r = self.robot
        return [r.x, r.y, 0.1] if self.name == "gps" else [math.sin(r.th), math.cos(r.th), 0.0]

    enable = setPosition = set = lambda self, value: None


class FakeRobot:
    """Thay cho Webots. `script` là kịch bản của bài test: mỗi `yield` là một bước 32 ms, hết kịch bản thì robot tắt."""
    script = None

    def __init__(self):
        (self.x, self.y), self.th, self.t = XY[HOME], 0.0, 0.0
        self.wheel = {"left_wheel_motor": 0.0, "right_wheel_motor": 0.0}
        self.full = {1: False, 2: False, 3: False, 4: False}
        self.blocked = False             # True: có vật chắn, bánh quay mà robot không nhích được
        names = [*self.wheel, "gps", "compass", "status_led", *(f"slot_{i}" for i in self.full)]
        names += ["ds_" + k for k in ("front", "front_left", "front_right", "diag_left", "diag_right", "left", "right")]
        self.devices = {n: Device(self, n) for n in names}

    def getBasicTimeStep(self):
        return STEP_MS

    def getName(self):
        return "MED-01"

    def getDevice(self, name):
        return self.devices[name]

    def getNumberOfDevices(self):
        return len(self.devices)

    def getDeviceByIndex(self, i):
        return list(self.devices.values())[i]

    def getTime(self):
        return self.t

    def step(self, ms):
        dt = ms / 1000
        left, right = self.wheel["left_wheel_motor"] * 0.08, self.wheel["right_wheel_motor"] * 0.08
        self.th += (right - left) / 0.42 * dt
        if not self.blocked:
            self.x += (left + right) / 2 * math.cos(self.th) * dt
            self.y += (left + right) / 2 * math.sin(self.th) * dt
        self.t += dt
        return next(self.script, -1)


class FakeClient:
    """Thay cho paho. `up`: đang có mạng hay không; `sent`: tin robot đã gửi được, theo thứ tự."""
    def __init__(self, *args, **kwargs):
        self.up, self.sent = True, []

    def is_connected(self):
        return self.up

    def publish(self, topic, payload, qos=0, retain=False):
        assert self.up, "robot gửi tin khi đang mất mạng: tin sẽ mất"
        self.sent.append((topic.rsplit("/", 1)[1], json.loads(payload)))

    will_set = reconnect_delay_set = connect_async = loop_start = loop_stop = subscribe = lambda self, *args, **kwargs: None


def load_controller(name="rmms_robot", **webots):
    """Nạp simulator/controllers/<name>/<name>.py với thư viện giả. webots: lớp thay cho lớp cùng tên của Webots."""
    names = ("controller", "paho", "paho.mqtt", "paho.mqtt.client")
    fake = {n: types.ModuleType(n) for n in names}
    vars(fake["controller"]).update(webots or {"Robot": FakeRobot})
    fake["paho.mqtt.client"].Client = FakeClient
    fake["paho"].mqtt, fake["paho.mqtt"].client = fake["paho.mqtt"], fake["paho.mqtt.client"]
    before = {n: sys.modules[n] for n in names if n in sys.modules}
    folder = os.path.join(HERE, "..", "controllers", name)
    sys.modules.update(fake)
    sys.path.insert(0, folder)
    try:
        return importlib.import_module(name)
    finally:
        sys.path.remove(folder)
        for n in names:
            del sys.modules[n]
        sys.modules.update(before)


rmms_robot = load_controller()


class RobotCase(unittest.TestCase):
    def play(self, script, **init):
        """Bật robot ở trạm, gửi INIT của backend rồi chạy kịch bản."""
        argv, sys.argv = sys.argv, ["rmms_robot.py", "--floor=F2", f"--home={HOME}", "--speed=1.0"]
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                self.bot = rmms_robot.RmmsRobot()
                self.web, self.net = self.bot.robot, self.bot.radio.client
                self.send(command="INIT", commandId="init", **{"battery": 90, "status": "IDLE", "mode": "ACTIVE", **init})
                self.web.script = iter(script())
                rmms_robot.time = types.SimpleNamespace(monotonic=lambda: self.web.t)    # nhịp 1 tin/giây theo giờ mô phỏng
                self.bot.run()
        finally:
            sys.argv, rmms_robot.time = argv, time

    def send(self, **message):
        self.bot.radio.inbox.put(json.dumps(message))

    def until(self, done, seconds, what):
        """Chờ tới khi `done()` đúng; quá `seconds` giây mô phỏng thì bài test hỏng."""
        end = self.web.t + seconds
        while not done():
            self.assertLess(self.web.t, end, f"chờ {seconds} s mà chưa thấy: {what} (robot đang {self.bot.status}, pin {self.bot.battery:.0f}%)")
            yield 0

    def seconds(self, seconds):
        end = self.web.t + seconds
        while self.web.t < end:
            yield 0

    def events(self):
        return [m for kind, m in self.net.sent if kind == "event"]

    def states(self):
        return [m for kind, m in self.net.sent if kind == "state"]

    def order(self, code="CH-100", task="NV-1"):
        """Chuyến một việc: lấy ở kho thuốc, giao ở khoa A."""
        self.send(orderId=code, commandId=code, stops=[
            {"seq": 1, "nodeId": "F2-PHARM", "action": "PICKUP", "taskIds": [task], "timeoutSec": 60},
            {"seq": 2, "nodeId": "F2-WARD-A", "action": "DELIVER", "taskIds": [task], "timeoutSec": 60, "departSec": 3}],
            compartments=[{"slot": 1, "taskId": task, "item": "TH-PARA", "qty": 1}])


class Offline(RobotCase):
    """Mất mạng lúc giao hàng: tin 'đã giao xong' phải tới backend khi có mạng lại, đúng thứ tự, đúng giờ xảy ra."""

    def test_giao_xong_luc_mat_mang_thi_gui_bu(self):
        def script():
            self.order()
            yield from self.until(lambda: self.bot.at_stop == 1, 60, "tới kho thuốc")
            self.web.full[1] = True
            yield from self.until(lambda: self.bot.at_stop == 2, 120, "tới khoa A")
            self.net.up = False                          # rớt mạng ngay trước khi y tá lấy hàng
            before = len(self.net.sent)
            self.web.full[1] = False
            yield from self.until(lambda: self.bot.status in ("IDLE", "CHARGING"), 180, "về tới trạm")
            self.assertEqual(before, len(self.net.sent))
            self.assertEqual(2, len(self.bot.radio.backlog))
            self.net.up = True
            yield from self.seconds(2)
            self.late = self.net.sent[before:]

        self.play(script)
        self.assertEqual(["event", "event", "state"], [kind for kind, _ in self.late[:3]])
        slot, done, state = (message for _, message in self.late[:3])
        self.assertEqual(("SLOT", False, "CH-100"), (slot["type"], slot["occupied"], slot["orderId"]))
        self.assertEqual(("STOP_DONE", 2, "SENSOR", "CH-100"), (done["type"], done["stopSeq"], done["by"], done["orderId"]))
        self.assertIn(state["status"], ("IDLE", "CHARGING"))
        self.assertIsNone(state["orderId"])
        self.assertFalse(self.bot.radio.backlog)

    def test_co_mang_thi_gui_ngay_khong_gui_hai_lan(self):
        def script():
            self.order()
            yield from self.until(lambda: self.bot.at_stop == 1, 60, "tới kho thuốc")
            self.web.full[1] = True
            yield from self.until(lambda: self.bot.at_stop == 2, 120, "tới khoa A")
            self.web.full[1] = False
            yield from self.until(lambda: self.bot.status in ("IDLE", "CHARGING"), 180, "về tới trạm")
            yield from self.seconds(2)

        self.play(script)
        self.assertEqual(["COMMAND_DONE", "COMMAND_DONE", "SLOT", "STOP_DONE", "SLOT", "STOP_DONE"], [e["type"] for e in self.events()])


class OldCargo(RobotCase):
    """Hàng của chuyến trước còn trong ngăn: cảm biến thấy "có hàng" nhưng đó không phải hàng của chuyến mới."""

    def left_over(self):
        """Chuyến CH-100 bị huỷ khi robot đã lấy NV-1."""
        self.order()
        yield from self.until(lambda: self.bot.at_stop == 1, 60, "tới kho thuốc")
        self.web.full[1] = True
        yield from self.until(lambda: self.bot.status == "MOVING", 5, "rời kho thuốc")
        self.send(command="CANCEL", commandId="cancel")
        yield from self.until(lambda: self.bot.order_id is None, 1, "huỷ chuyến")

    def cargo(self):
        return self.states()[-1]["compartments"][0]

    def test_hang_cu_khong_tinh_la_da_lay_hang_moi(self):
        def script():
            yield from self.left_over()
            self.order("CH-101", "NV-2")
            yield from self.until(lambda: self.bot.at_stop == 1, 60, "tới kho thuốc")
            yield from self.seconds(10)
            self.assertEqual(1, self.bot.at_stop, "robot chở hàng cũ đi")
            self.assertEqual((True, "NV-1"), (self.cargo()["occupied"], self.cargo()["taskId"]))
            self.web.full[1] = False                                  # người ở kho lấy hàng cũ ra rồi đặt hàng mới
            yield from self.seconds(2)
            self.assertEqual(1, self.bot.at_stop)
            self.web.full[1] = True
            yield from self.until(lambda: self.bot.status == "MOVING", 5, "đi giao")
            yield from self.seconds(2)
            self.assertEqual((True, "NV-2"), (self.cargo()["occupied"], self.cargo()["taskId"]))

        self.play(script)
        self.assertEqual([("NV-1", True), ("NV-1", False), ("NV-2", True)], [(e["taskId"], e["occupied"]) for e in self.events() if e["type"] == "SLOT"])
        self.assertEqual([["NV-1"], ["NV-2"]], [e["taskIds"] for e in self.events() if e["type"] == "STOP_DONE"])

    def test_dung_hang_do_giao_lai_thi_khong_phai_lay_ra(self):
        def script():
            yield from self.left_over()
            self.order("CH-101")
            yield from self.until(lambda: self.bot.at_stop == 2, 90, "tới khoa A với hàng đang có")

        self.play(script)


class Blocked(RobotCase):
    """Có vật chắn thật: robot tự thử lại một lần, vẫn kẹt ở đúng chỗ đó thì đứng chờ người thay vì thử mãi."""

    def test_ket_lan_hai_o_cung_cho_thi_cho_nguoi(self):
        def script():
            self.order()
            yield from self.seconds(3)
            self.web.blocked = True
            yield from self.until(lambda: self.bot.error == "OBSTACLE", 70, "báo vật cản")
            yield from self.until(lambda: self.bot.status == "MOVING", 25, "tự thử lại")
            yield from self.until(lambda: self.bot.error == "OBSTACLE", 70, "báo vật cản lần hai")
            yield from self.seconds(120)
            self.assertEqual("OBSTACLE", self.bot.error)
            self.web.blocked = False
            self.send(command="RESUME", commandId="resume", by="OPERATOR")
            yield from self.until(lambda: self.bot.at_stop == 1, 60, "đường thông thì chạy tiếp tới kho thuốc")

        self.play(script)
        self.assertEqual(1, sum(e["type"] == "RECOVERED" for e in self.events()))

    def test_dang_cho_nguoi_ma_bi_dung_khan_thi_mot_lan_chay_tiep_la_du(self):
        def script():
            self.order()
            yield from self.seconds(3)
            self.web.blocked = True
            yield from self.until(lambda: self.bot.obstacle_until == math.inf, 160, "kẹt lần hai, chờ người")
            self.send(command="STOP", commandId="stop", by="OPERATOR")
            yield from self.until(lambda: self.bot.error == "OPERATOR_STOP", 1, "dừng khẩn")
            self.web.blocked = False
            self.send(command="RESUME", commandId="resume", by="OPERATOR")
            yield from self.until(lambda: self.bot.at_stop == 1, 60, "chạy tiếp tới kho thuốc")

        self.play(script)


class SelfCharge(RobotCase):
    """Rảnh ở trạm mà pin thấp thì tự sạc: backend không giao chuyến dài hơn pin, nên robot không được đứng yên với pin thấp."""

    def test_ranh_o_tram_pin_thap_thi_tu_sac(self):
        def script():
            yield from self.until(lambda: self.bot.status == "CHARGING", 2, "tự sạc")
            yield from self.until(lambda: self.bot.status == "IDLE", 90, "sạc xong")
            self.assertGreaterEqual(self.bot.battery, 95)

        self.play(script, battery=24)

    def test_pin_du_thi_dung_yen(self):
        def script():
            yield from self.seconds(5)
            self.assertEqual("IDLE", self.bot.status)

        self.play(script, battery=70)

    def test_dang_bao_tri_thi_khong_tu_sac(self):
        def script():
            yield from self.seconds(5)
            self.assertEqual("IDLE", self.bot.status)
            self.send(command="ACTIVATE", commandId="on")
            yield from self.until(lambda: self.bot.status == "CHARGING", 2, "đưa về hoạt động thì sạc")

        self.play(script, battery=24, mode="MAINTENANCE")

    def test_dua_ve_hoat_dong_giua_hanh_lang_thi_ve_tram_sac(self):
        def script():
            self.order()
            yield from self.until(lambda: self.bot.at_stop == 1, 60, "tới kho thuốc")
            self.send(command="CANCEL", commandId="cancel")          # sự cố đã xử lý xong, robot vào bảo trì
            self.send(command="FAULT", fault="BATTERY", value=12)
            yield from self.seconds(5)
            self.assertEqual("IDLE", self.bot.status)                # chưa ai cho chạy thì đứng yên
            self.send(command="ACTIVATE", commandId="on")
            yield from self.until(lambda: self.bot.status == "RETURNING", 2, "về trạm")
            yield from self.until(lambda: self.bot.status == "CHARGING", 60, "sạc ở trạm")

        self.play(script)


class BackToService(RobotCase):
    def test_dua_ve_hoat_dong_giua_duong_thi_ve_tram_ke_ca_khi_du_pin(self):
        def script():
            self.order()
            yield from self.until(lambda: self.bot.at_stop == 1, 60, "tới kho thuốc")
            self.send(command="MAINTENANCE", commandId="off")
            yield from self.seconds(5)
            self.assertFalse(self.bot.at_home())
            self.send(command="ACTIVATE", commandId="on")
            yield from self.until(lambda: self.bot.status == "RETURNING", 2, "về trạm, không đứng chắn lối")
            yield from self.until(lambda: self.bot.at_home() and self.bot.status == "IDLE", 90, "sẵn sàng ở trạm")

        self.play(script)


class EmergencyStop(RobotCase):
    """Nút Dừng khẩn trên web: robot đứng yên, giữ chuyến, và chỉ người mới cho chạy lại được."""

    def stop(self, code="stop", **more):
        self.send(command="STOP", commandId=code, **more)
        yield from self.until(lambda: self.bot.error == "OPERATOR_STOP", 1, "dừng khẩn")

    def stands_still(self, seconds):
        at = (self.web.x, self.web.y)
        yield from self.seconds(seconds)
        self.assertLess(math.dist(at, (self.web.x, self.web.y)), 0.01, "robot nhúc nhích khi đang dừng khẩn")
        self.assertEqual(("ERROR", "OPERATOR_STOP"), (self.bot.status, self.bot.error))

    def test_dung_khan_giua_duong_roi_chay_tiep_van_giao_xong(self):
        def script():
            self.order()
            yield from self.until(lambda: self.bot.at_stop == 1, 60, "tới kho thuốc")
            self.web.full[1] = True
            yield from self.until(lambda: self.bot.status == "MOVING", 10, "rời kho thuốc")
            yield from self.seconds(3)
            yield from self.stop(by="OPERATOR")
            yield from self.stands_still(10)
            self.assertEqual("CH-100", self.bot.order_id)
            self.send(command="RESUME", commandId="go", by="OPERATOR")
            yield from self.until(lambda: self.bot.at_stop == 2, 120, "chạy tiếp tới khoa A")
            self.web.full[1] = False
            yield from self.until(lambda: self.bot.status in ("IDLE", "CHARGING"), 180, "về tới trạm")

        self.play(script)
        self.assertEqual([1, 2], [e["stopSeq"] for e in self.events() if e["type"] == "STOP_DONE"])

    def test_he_thong_khong_tu_go_duoc_dung_khan_cua_nguoi(self):
        def script():
            self.order()
            yield from self.seconds(3)
            yield from self.stop("s1")                               # hệ thống dừng, người bấm dừng thêm
            self.send(command="STOP", commandId="s2", by="OPERATOR")
            yield from self.seconds(1)
            self.send(command="RESUME", commandId="auto")            # RESUME tự động sau khi hết vật cản
            yield from self.stands_still(5)
            self.send(command="RESUME", commandId="go", by="OPERATOR")
            yield from self.until(lambda: self.bot.at_stop == 1, 60, "chạy tiếp")
            yield from self.stop("s3")                               # chỉ hệ thống dừng: hệ thống cho chạy tiếp được
            self.send(command="RESUME", commandId="auto2")
            yield from self.until(lambda: self.bot.status == "AT_STOP", 1, "chờ xếp hàng tiếp")

        self.play(script)

    def test_dang_dung_khan_ma_nhan_chuyen_moi_thi_van_dung_yen(self):
        def script():
            yield from self.stop(by="OPERATOR")
            self.order()
            yield from self.until(lambda: self.bot.order_id == "CH-100", 1, "nhận chuyến")
            yield from self.stands_still(10)
            self.send(command="RESUME", commandId="go", by="OPERATOR")
            yield from self.until(lambda: self.bot.at_stop == 1, 60, "tới kho thuốc")

        self.play(script)
        self.assertIn({"type": "COMMAND_DONE", "command": "ORDER", "commandId": "CH-100"},
                      [{k: e.get(k) for k in ("type", "command", "commandId")} for e in self.events()])

    def test_dung_khan_luc_cho_lay_hang_thi_dong_ho_cho_dung_lai(self):
        def script():
            self.order()
            yield from self.until(lambda: self.bot.at_stop == 1, 60, "tới kho thuốc")
            self.web.full[1] = True
            yield from self.until(lambda: self.bot.at_stop == 2, 120, "tới khoa A")
            yield from self.stop(by="OPERATOR")
            left = self.bot.wait["left"]
            yield from self.stands_still(90)                         # lâu hơn cả thời gian chờ 60 giây của khoa
            self.assertAlmostEqual(left, self.bot.wait["left"], delta=0.1)
            self.send(command="RESUME", commandId="go", by="OPERATOR")
            yield from self.seconds(1)
            self.web.full[1] = False
            yield from self.until(lambda: self.bot.status in ("IDLE", "CHARGING"), 180, "về tới trạm")

        self.play(script)
        self.assertNotIn("NOT_RECEIVED", [e["type"] for e in self.events()])

    def blocked(self, seconds):
        self.order()
        yield from self.seconds(3)
        self.send(command="FAULT", fault="OBSTACLE", seconds=seconds, commandId="box")
        yield from self.until(lambda: self.bot.error == "OBSTACLE", 1, "gặp vật cản")
        yield from self.stop(by="OPERATOR")

    def recovered(self):
        return [e["error"] for e in self.events() if e["type"] == "RECOVERED"]

    def test_vat_can_het_luc_dang_dung_khan_thi_bao_backend_nhung_van_dung_yen(self):
        def script():
            yield from self.blocked(6)
            yield from self.stands_still(20)
            self.assertEqual(["OBSTACLE"], self.recovered())         # không báo thì backend tưởng robot không tự gỡ được
            self.send(command="RESUME", commandId="auto")            # backend đóng sự cố vật cản
            yield from self.stands_still(5)
            self.send(command="RESUME", commandId="go", by="OPERATOR")
            yield from self.until(lambda: self.bot.at_stop == 1, 60, "chạy tiếp tới kho thuốc")

        self.play(script)
        self.assertEqual(["OBSTACLE"], self.recovered())

    def test_cho_chay_tiep_ma_vat_can_con_do_thi_doi_het_vat_can(self):
        def script():
            yield from self.blocked(15)
            yield from self.stands_still(3)
            at = (self.web.x, self.web.y)
            self.send(command="RESUME", commandId="go", by="OPERATOR")
            yield from self.seconds(5)
            self.assertEqual(("ERROR", "OBSTACLE"), (self.bot.status, self.bot.error))
            self.assertLess(math.dist(at, (self.web.x, self.web.y)), 0.01)
            yield from self.until(lambda: self.bot.at_stop == 1, 60, "hết vật cản, tới kho thuốc")

        self.play(script)
        self.assertEqual(["OBSTACLE"], self.recovered())

    def test_tin_trang_thai_noi_ro_nguoi_hay_he_thong_dung(self):
        def script():
            self.order()
            yield from self.seconds(3)
            yield from self.stop("s1")
            self.bot.send_state()
            self.send(command="STOP", commandId="s2", by="OPERATOR")
            yield from self.seconds(1)
            self.bot.send_state()
            self.send(command="RESUME", commandId="go", by="OPERATOR")
            yield from self.seconds(1)
            self.bot.send_state()

        self.play(script)
        seen = [(s["error"], s["stoppedBy"]) for s in self.states()]
        self.assertEqual([("OPERATOR_STOP", None), ("OPERATOR_STOP", "OPERATOR"), (None, None)],
                         [s for k, s in enumerate(seen) if k == 0 or s != seen[k - 1]][1:])


if __name__ == "__main__":
    unittest.main()
