"""Kiểm tra AI Scheduler.   Chạy:  python -m unittest discover -s ai-scheduler/tests -v"""
import itertools
import random
import sys
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]
from planner import plan  # noqa: E402
from test_tester import worse  # noqa: E402

NOW = "2026-11-21T08:00:00Z"
# Hành lang thẳng: A —10m— B —10m— C —10m— D   (khoảng cách = |vị trí a − vị trí b|)
POS = {"A": 0, "B": 10, "C": 20, "D": 30, "E": 40}
DIST = {a: {b: abs(pa - pb) for b, pb in POS.items() if b != a} for a, pa in POS.items()}


def bot(rid, node="A", type_="MED_CART", battery=100, slots=4, speed=1.0):
    return {"robotId": rid, "type": type_, "node": node, "battery": battery, "slots": slots, "speed": speed}


def task(tid, pickup, dropoff, sec, prio="NORMAL", type_="MED_CART"):
    return {"taskId": tid, "priority": prio, "robotType": type_, "pickup": pickup, "dropoff": dropoff,
            "createdAt": NOW, "deadline": f"2026-11-21T08:{sec // 60:02d}:{sec % 60:02d}Z"}


def run(robots, tasks, **cfg):
    return plan({"now": NOW, "robots": robots, "tasks": tasks, "distances": DIST,
                 "config": {"serviceSeconds": 0, **cfg}})


def owner(out, tid):
    return next(p["robotId"] for p in out["plans"] if tid in p["taskIds"])


class Rules(unittest.TestCase):
    def test_dung_loai_robot(self):
        out = run([bot("MED-01"), bot("SUP-01", type_="SUPPLY_CART")],
                  [task("T1", "A", "B", 300, type_="SUPPLY_CART")])
        self.assertEqual(owner(out, "T1"), "SUP-01")

    def test_khong_co_robot_loai_do(self):
        out = run([bot("MED-01")], [task("T1", "A", "B", 300, type_="WASTE_CART")])
        self.assertEqual([u["taskId"] for u in out["unassigned"]], ["T1"])

    def test_pin_yeu_bi_loai(self):
        out = run([bot("MED-01", battery=15), bot("MED-02", node="E")], [task("T1", "A", "B", 300)])
        self.assertEqual(owner(out, "T1"), "MED-02")
        self.assertEqual(out["skippedRobots"][0]["robotId"], "MED-01")

    def test_lay_truoc_giao_sau(self):
        out = run([bot("MED-01", node="D")], [task("T1", "B", "A", 300)])
        actions = [s["action"] for s in out["plans"][0]["stops"]]
        self.assertEqual(actions, ["PICKUP", "DELIVER"])

    def test_khong_qua_so_ngan(self):
        # 1 ngăn, 2 việc cùng lấy ở A → không được ôm cả 2 cùng lúc
        out = run([bot("MED-01", slots=1)], [task("T1", "A", "C", 600), task("T2", "A", "D", 600)])
        load, worst = 0, 0
        for s in out["plans"][0]["stops"]:
            load += len(s["taskIds"]) if s["action"] == "PICKUP" else -len(s["taskIds"])
            worst = max(worst, load)
        self.assertLessEqual(worst, 1)

    def test_gom_don_cung_duong(self):
        # 2 việc cùng lấy ở A, giao ở C và D, hạn rộng → 1 robot gom cả 2 (đỡ chạy)
        out = run([bot("MED-01"), bot("MED-02")], [task("T1", "A", "C", 600), task("T2", "A", "D", 600)])
        self.assertEqual(owner(out, "T1"), owner(out, "T2"))
        self.assertEqual(sorted(out["plans"][0]["stops"][0]["taskIds"]), ["T1", "T2"])   # lấy cùng lúc → 1 điểm dừng

    def test_mot_diem_lay_moi_chuyen(self):
        # luật backend: 1 chuyến chỉ lấy ở 1 điểm, lấy hết rồi mới giao
        out = run([bot("MED-01")], [task("T1", "A", "C", 600), task("T2", "B", "D", 600)], onePickupPerTrip=True)
        self.assertEqual(len(out["plans"]), 1)
        self.assertEqual(len(out["unassigned"]), 1)
        stops = out["plans"][0]["stops"]
        self.assertEqual([s["action"] for s in stops], ["PICKUP", "DELIVER"])

    def test_viec_gap_duoc_giao_truoc(self):
        out = run([bot("MED-01", slots=4)],
                  [task("THUONG", "A", "D", 40), task("GAP", "A", "D", 40, prio="URGENT")], serviceSeconds=5)
        eta = {e["taskId"]: e["etaSec"] for e in out["explain"]}
        self.assertLessEqual(eta["GAP"], eta["THUONG"])


class EngineRules(unittest.TestCase):
    """Cách chấm của frontend (engine.js): trọng số 6/3/1, GRACE 60 s, so 2 tầng, về nhà, việc chờ có giờ giao ước."""

    def test_mac_dinh_giong_frontend(self):
        from planner import DEFAULTS
        self.assertEqual(DEFAULTS["priorityWeight"], {"URGENT": 6.0, "HIGH": 3.0, "NORMAL": 1.0})
        self.assertEqual((DEFAULTS["graceSeconds"], DEFAULTS["beta"], DEFAULTS["serviceSeconds"]), (60.0, 0.005, 60.0))
        self.assertTrue(DEFAULTS["onePickupPerTrip"])

    def test_so_hai_tang(self):
        from planner import Cost
        self.assertTrue(Cost(0.0, 1000.0).better(Cost(0.01, 0.0)))   # bớt trễ quan trọng hơn mọi quãng đường
        self.assertTrue(Cost(1.0, 5.0).better(Cost(1.0, 6.0)))
        self.assertFalse(Cost(1.0, 5.0).better(Cost(1.0, 5.0)))
        self.assertTrue(Cost(9.0, 9.0, urgent_left=0).better(Cost(0.0, 0.0, urgent_left=1)))   # khẩn đi trước, rồi mới tới trễ

    def test_grace_va_trong_so(self):
        # giao ở E lúc 40 s (đi) + 30 s (lấy) + 30 s (giao) = 100 s; hạn 0 s + GRACE 60 s → trễ 40 s
        for prio, weight in (("NORMAL", 1), ("HIGH", 3), ("URGENT", 6)):
            out = run([bot("R1")], [task("T1", "A", "E", 0, prio=prio)], serviceSeconds=30)
            self.assertAlmostEqual(out["score"]["final"]["late"], weight * 40 / 60, places=3)
        out = run([bot("R1")], [task("T1", "A", "B", 0)], serviceSeconds=0)   # giao lúc 10 s < 60 s → kịp
        self.assertEqual((out["score"]["final"]["late"], out["explain"][0]["lateSec"]), (0, 0))

    def test_quang_duong_tinh_ca_ve_nha(self):
        out = run([bot("R1")], [task("T1", "B", "C", 600)])
        self.assertEqual(out["plans"][0]["distanceM"], 40)        # A→B 10 + B→C 10 + C→A 20
        self.assertEqual(out["plans"][0]["finishInSec"], 40)

    def test_mot_diem_lay_la_mac_dinh(self):
        out = run([bot("R1")], [task("T1", "A", "C", 600), task("T2", "B", "D", 600)])
        self.assertEqual(len(out["plans"]), 1)
        self.assertEqual(len({s["nodeId"] for s in out["plans"][0]["stops"] if s["action"] == "PICKUP"}), 1)

    def test_thu_tu_giao_la_tot_nhat(self):
        from planner import Planner
        rng = random.Random(4)
        for _ in range(40):
            tasks = [task(f"T{i}", "A", rng.choice("BCDE"), rng.randint(20, 120), prio=rng.choice(["URGENT", "HIGH", "NORMAL"]))
                     for i in range(rng.randint(2, 4))]
            req = {"now": NOW, "robots": [bot("R1")], "tasks": tasks, "distances": DIST, "config": {"serviceSeconds": 5}}
            out, p = plan(req), Planner(req)
            ids = [t["taskId"] for t in tasks]
            best = min((p.evaluate("R1", [(x, "P") for x in sorted(ids)] + [(x, "D") for x in order]).cost
                        for order in itertools.permutations(ids)), key=lambda c: (round(c.late, 6), c.sum))
            self.assertEqual(out["plans"][0]["cost"], best.out())

    def test_viec_cho_co_gio_giao_uoc(self):
        # 1 ngăn: T1 khẩn đi trước, T2 chờ R1 về nhà (20 s) rồi chạy A→C (20 s) → giao lúc 40 s
        tasks = [task("T1", "A", "B", 5, prio="URGENT"), task("T2", "A", "C", 1000)]
        out = run([bot("R1", slots=1)], tasks)
        ex = {e["taskId"]: e for e in out["explain"]}
        self.assertEqual((ex["T1"]["robotId"], ex["T2"]["robotId"], ex["T2"]["etaSec"]), ("R1", None, 40))
        self.assertEqual([u["taskId"] for u in out["unassigned"]], ["T2"])
        # robot bận rảnh sau 5 s thì T2 ước giao sớm hơn: 5 + 20 = 25 s
        busy = [{**bot("R9"), "availableAt": "2026-11-21T08:00:05Z"}]
        out = plan({"now": NOW, "robots": [bot("R1", slots=1)], "busyRobots": busy, "tasks": tasks, "distances": DIST,
                    "config": {"serviceSeconds": 0}})
        self.assertEqual({e["taskId"]: e["etaSec"] for e in out["explain"]}["T2"], 25)

    def test_khong_co_robot_cung_loai_thi_cho_2_gio(self):
        out = run([bot("R1")], [task("T1", "A", "B", 600, type_="SUPPLY_CART")])
        self.assertEqual(out["explain"][0]["etaSec"], 7200)


class UrgentFirst(unittest.TestCase):
    """BR-09: còn robot chở được thì đơn khẩn đi ngay chuyến này, đơn thường nhường chỗ."""

    def test_khan_khong_han_khong_bi_don_thuong_co_han_day_ra(self):
        # xe 4 ngăn, 5 đơn thường sắp tới hạn + 1 đơn khẩn không ghi hạn → trước đây đơn khẩn phải chờ
        normal = [task(f"T{i}", "A", "B", 70) for i in range(5)]
        urgent = {**task("KHAN", "A", "E", 0, prio="URGENT"), "deadline": None}
        out = run([bot("R1")], [*normal, urgent], serviceSeconds=30)
        self.assertEqual(owner(out, "KHAN"), "R1")
        self.assertEqual((out["score"]["urgentWaiting"], len(out["unassigned"])), (0, 2))

    def test_khan_nhieu_hon_so_ngan(self):
        out = run([bot("R1", slots=2)], [task(f"K{i}", "A", "C", 600, prio="URGENT") for i in range(3)] + [task("T", "A", "B", 10)])
        self.assertEqual((out["score"]["urgentWaiting"], sorted(u["taskId"] for u in out["unassigned"])[-1]), (1, "T"))

    def test_100_bo_ngau_nhien_khan_chi_cho_khi_het_cho(self):
        rng = random.Random(9)
        for k in range(100):
            slots = rng.choice([1, 2, 4])
            tasks = [{**task(f"T{i}", "A", rng.choice("BCDE"), rng.randint(20, 400), prio=rng.choice(["URGENT", "HIGH", "NORMAL"])),
                      **({"deadline": None} if rng.random() < 0.5 else {})} for i in range(rng.randint(3, 9))]
            out = run([bot("R1", slots=slots)], tasks, serviceSeconds=5)
            n = sum(t["priority"] == "URGENT" for t in tasks)
            with self.subTest(case=k):
                self.assertEqual(out["score"]["urgentWaiting"], max(0, n - slots))


class Replace(unittest.TestCase):
    def test_viec_dang_cho_len_xe_thay_viec_it_gap_hon(self):
        # xe 1 ngăn. Bản nháp xếp CAO sau vì không ghi hạn, xe đã có THUONG; giao CAO trước rẻ hơn (trọng số 3) mà THUONG vẫn kịp.
        out = run([bot("R1", slots=1)], [task("THUONG", "A", "E", 900), {**task("CAO", "A", "E", 0, prio="HIGH"), "deadline": None}])
        self.assertEqual(owner(out, "CAO"), "R1")
        self.assertEqual(out["meta"]["replace"], 1)


class Queue(unittest.TestCase):
    """Điểm lấy hàng phục vụ 1 robot một lúc: robot tới sau phải xếp hàng."""

    def _two_robots_one_each(self, one_at_a_time):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from planner import Plan, Planner
        req = {"now": NOW, "robots": [bot("R1"), bot("R2")], "distances": DIST,
               "tasks": [task("T1", "B", "C", 600), task("T2", "B", "D", 600)],
               "config": {"serviceSeconds": 30, "pickupOneAtATime": one_at_a_time}}
        p = Planner(req)
        plan = Plan({"R1": [("T1", "P"), ("T1", "D")], "R2": [("T2", "P"), ("T2", "D")]})
        return p.plan_evals(plan)[1]

    def test_robot_toi_sau_phai_cho(self):
        ev = self._two_robots_one_each(True)
        self.assertEqual(sorted(round(e.wait_s) for e in ev.values()), [0, 30])   # 1 robot chờ đúng 30 s lấy hàng

    def test_tat_luat_thi_khong_cho(self):
        ev = self._two_robots_one_each(False)
        self.assertEqual([e.wait_s for e in ev.values()], [0.0, 0.0])

    def test_ai_biet_tranh_xep_hang(self):
        # quầy lấy hàng chậm (120 s): 2 việc cùng quầy, giao 2 phòng cạnh nhau → AI để 1 robot gom cả 2 thay vì 2 robot chen nhau
        out = run([bot("R1"), bot("R2")], [task("T1", "A", "C", 900), task("T2", "A", "D", 900)], serviceSeconds=120,
                  pickupOneAtATime=True)
        self.assertEqual(len(out["plans"]), 1)
        self.assertEqual(out["score"]["finalQueueWaitSec"], 0)


class Improvement(unittest.TestCase):
    def test_ai_khong_bao_gio_te_hon_ban_nhap(self):
        rng = random.Random(7)
        for _ in range(150):
            robots = [bot(f"R{i}", node=rng.choice(list(POS)), slots=rng.choice([1, 2, 4]))
                      for i in range(rng.randint(1, 3))]
            tasks = [task(f"T{i}", rng.choice(list(POS)), rng.choice(list(POS)), rng.randint(10, 120),
                          prio=rng.choice(["URGENT", "NORMAL"])) for i in range(rng.randint(1, 7))]
            s = run(robots, tasks, serviceSeconds=3)["score"]
            self.assertFalse(worse(s))

    def test_ket_qua_on_dinh(self):
        robots = [bot("R1"), bot("R2", node="E")]
        tasks = [task(f"T{i}", "A", list(POS)[i % 5], 60 + i * 7) for i in range(6)]
        self.assertEqual(run(robots, tasks)["plans"], run(robots, tasks)["plans"])

    def test_kich_ban_demo_f2(self):
        """Kịch bản trong demo/: không việc nào trễ; SUP-01 chỉ có 3 ngăn (BR-11) nên 1 việc THƯỜNG của kho chờ lượt sau, 2 việc khẩn đi hết."""
        root = Path(__file__).resolve().parents[2]
        sys.path.insert(0, str(root / "demo"))
        import json
        from floor_graph import FloorGraph
        sc = json.loads((root / "demo" / "scenarios" / "f2_gio_cao_diem.json").read_text(encoding="utf-8"))
        g = FloorGraph("F2")
        robots = [bot("MED-01", "F2-CS-PH"), bot("MED-02", "F2-CS-PH"),
                  bot("SUP-01", "F2-CS-ST", type_="SUPPLY_CART", slots=3, speed=0.7)]
        tasks = [task(t["taskId"], t["pickup"], t["dropoff"], t["deadlineInSec"], t["priority"], t["robotType"])
                 for t in sc["tasks"]]
        nodes = [r["node"] for r in robots] + [t["pickup"] for t in tasks] + [t["dropoff"] for t in tasks]
        out = plan({"now": NOW, "robots": robots, "tasks": tasks, "distances": g.distances(nodes),
                    "config": sc["config"]})
        self.assertEqual(out["score"]["lateTasks"], 0)
        self.assertEqual([u["taskId"] for u in out["unassigned"]], ["NV-02"])
        self.assertTrue(all(len(p["taskIds"]) <= 3 for p in out["plans"] if p["robotId"] == "SUP-01"))


if __name__ == "__main__":
    unittest.main()
