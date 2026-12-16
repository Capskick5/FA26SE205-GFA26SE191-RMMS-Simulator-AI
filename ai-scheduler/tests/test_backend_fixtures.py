"""Chạy AI trên request mà BACKEND THẬT đã gửi (tests/fixtures/backend/*.json) — bắt lệch định dạng giữa hai bên."""
import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE)]
from planner import plan  # noqa: E402
from test_tester import check_invariants  # noqa: E402

FIXTURES = sorted((HERE / "fixtures" / "backend").glob("*.json"))


class BackendRequests(unittest.TestCase):
    def test_co_it_nhat_mot_mau(self):
        self.assertTrue(FIXTURES, "thiếu request mẫu trong tests/fixtures/backend/")

    def test_doc_duoc_va_ke_hoach_hop_le(self):
        for path in FIXTURES:
            with self.subTest(file=path.name):
                req = json.loads(path.read_text(encoding="utf-8"))
                out = plan(req)                         # lỗi định dạng → ValueError ở đây (server trả 400)
                check_invariants(self, req, out)        # mỗi việc đúng một lần, đúng loại robot, đủ ngăn, có đường…
                done = {t for p in out["plans"] for t in p["taskIds"]} | {u["taskId"] for u in out["unassigned"]}
                self.assertEqual(done, {t["taskId"] for t in req["tasks"]})


if __name__ == "__main__":
    unittest.main()
