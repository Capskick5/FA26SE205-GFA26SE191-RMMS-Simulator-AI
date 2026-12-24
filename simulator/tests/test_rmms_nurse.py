"""Kiểm tra "y tá giả" (rmms_nurse.py) KHÔNG cần Webots và Mosquitto: đặt hộp hàng vào ngăn, lấy ra, và dọn hàng còn sót.

Chạy: python -m unittest discover -s simulator/tests -v"""
import contextlib
import io
import json
import re
import unittest

from test_rmms_robot import FakeClient, load_controller


class Node:
    """Nút Webots giả: trường nào cũng là chính nó, hộp hàng thêm vào hay xoá đi thì ghi ở `world.nodes`."""
    def __init__(self, world, name):
        self.world, self.name = world, name

    def importMFNodeFromString(self, _, text):
        name = re.search(r"DEF (\S+)", text)[1]
        self.world.nodes[name] = Node(self.world, name)

    def remove(self):
        del self.world.nodes[self.name]

    getField = lambda self, name: self
    getSFVec3f = getPosition = lambda self: [0.0, 0.0, 0.2]
    getOrientation = lambda self: [1, 0, 0, 0, 1, 0, 0, 0, 1]
    getSFRotation = lambda self: [0, 0, 1, 0]
    getVelocity = lambda self: [0.0] * 6
    setSFVec3f = setSFRotation = lambda self, value: None


class FakeSupervisor:
    script = None

    def __init__(self):
        self.t = 0.0
        self.nodes = {n: Node(self, n) for n in ("MED_01", *(f"MED_01.SLOT_{i}" for i in (1, 2, 3, 4)))}

    def getBasicTimeStep(self):
        return 32

    def getTime(self):
        return self.t

    def getRoot(self):
        return Node(self, "ROOT")

    def getFromDef(self, name):
        return self.nodes.get(name)

    def step(self, ms):
        self.t += ms / 1000
        return next(self.script, -1)


rmms_nurse = load_controller("rmms_nurse", Supervisor=FakeSupervisor)


class NurseCase(unittest.TestCase):
    def play(self, script):
        with contextlib.redirect_stdout(io.StringIO()):
            self.nurse = rmms_nurse.Nurse()
            self.nurse.button, self.world = "always", self.nurse.sv
            self.world.script = iter(script())
            self.nurse.run()

    def hear(self, kind, **message):
        self.nurse.inbox.put((f"rmms/v1/MED-01/{kind}", json.dumps(message)))

    def order(self, code, task):
        self.hear("order", orderId=code, compartments=[{"slot": 1, "taskId": task, "item": "TH-PARA", "qty": 1}], stops=[
            {"seq": 1, "action": "PICKUP", "taskIds": [task]}, {"seq": 2, "action": "DELIVER", "taskIds": [task]}])

    def at_stop(self, code, seq):
        self.hear("state", status="AT_STOP", orderId=code, atStopSeq=seq)

    def box(self):
        return "ITEM_MED_01_1" in self.world.nodes

    def until(self, box, seconds):
        """Chờ tới khi ngăn 1 có hộp (True) hoặc trống (False)."""
        end = self.world.t + seconds
        while self.box() != box:
            self.assertLess(self.world.t, end, f"chờ {seconds} s mà ngăn 1 vẫn {'trống' if box else 'có hộp'}")
            yield 0

    def seconds(self, seconds):
        end = self.world.t + seconds
        while self.world.t < end:
            yield 0

    def test_dat_hang_o_diem_lay_va_lay_ra_o_diem_giao(self):
        def script():
            self.order("CH-1", "NV-1")
            self.at_stop("CH-1", 1)
            yield from self.until(True, 6)
            self.at_stop("CH-1", 2)
            yield from self.until(False, 6)
            yield from self.seconds(2)

        self.play(script)
        self.assertEqual([("command", {"command": "BUTTON", "robotId": "MED-01"})], self.nurse.client.sent)

    def test_robot_het_chuyen_ma_con_hang_thi_co_nguoi_toi_lay(self):
        def script():
            self.order("CH-1", "NV-1")
            self.at_stop("CH-1", 1)
            yield from self.until(True, 6)
            start = self.world.t
            while self.box() and self.world.t < start + 30:
                self.hear("state", status="IDLE", orderId=None)      # chuyến bị huỷ, robot báo mỗi giây
                yield from self.seconds(1)
            self.assertAlmostEqual(rmms_nurse.LEFT_S, self.world.t - start, delta=1.5)

        self.play(script)
        self.assertFalse(self.box())

    def test_hang_cu_duoc_bo_ra_truoc_khi_dat_hang_moi(self):
        def script():
            self.order("CH-1", "NV-1")
            self.at_stop("CH-1", 1)
            yield from self.until(True, 6)
            self.hear("state", status="IDLE", orderId=None)      # có người sắp tới dọn, nhưng robot nhận chuyến mới trước
            yield from self.seconds(1)
            self.order("CH-2", "NV-2")
            self.at_stop("CH-2", 1)
            yield from self.until(False, 6)
            yield from self.seconds(0.5)
            self.assertFalse(self.box(), "cảm biến phải kịp thấy ngăn trống")
            yield from self.until(True, 2)
            yield from self.seconds(20)

        self.play(script)
        self.assertTrue(self.box(), "hàng mới không bị dọn theo hàng cũ")


if __name__ == "__main__":
    unittest.main()
