"""planner — "bộ não" chia việc của RMMS: Chia nháp rồi sửa dần (greedy insertion + local search).

Đầu vào : danh sách nhiệm vụ (lấy ở đâu, giao ở đâu, ưu tiên, giờ hẹn)
          + robot rảnh hoặc sắp rảnh (ở đâu, loại gì, pin bao nhiêu, lúc nào đi được) + robot bận (khi nào rảnh)
          + bảng khoảng cách giữa các điểm (backend tính bằng Dijkstra trên bản đồ)
Đầu ra  : mỗi robot chạy những điểm nào, theo thứ tự nào, kèm lý do.
Backend hỏi lại mỗi khi có đơn mới hay robot sắp về (luồng liền mạch): việc chưa tới lượt thì cứ để chờ, lần sau xét lại.

4 bước:
  1. LỌC      robot rảnh hoặc sắp rảnh, đủ pin
  2. NHÁP     xếp việc phải đi trước, rồi hạn sớm trước; lần lượt nhét từng việc vào chỗ làm kế hoạch tốt nhất (hoặc để chờ)
  3. SỬA DẦN  thử CHUYỂN 1 việc sang robot khác hoặc về hàng chờ, thử ĐỔI CHÉO 2 việc, thử cho việc đang chờ
              THAY CHỖ một việc đã xếp; tốt hơn thì giữ
  4. TRẢ      kế hoạch + điểm bản nháp so với bản đã sửa

Cách chấm: so 3 tầng, tầng trên bằng nhau mới xét tầng dưới
  (0) số việc PHẢI ĐI mà bị để lại: việc KHẨN (BR-09) và việc Operator đã chọn robot — ít hơn là tốt hơn
  (1) trễ = Σ trọng số × phút trễ quá (hạn + GRACE)                    — tầng (1), (2) như engine.js của frontend
  (2) tổng = Σ trọng số × phút tới lúc giao + β × tổng mét
Robot đi từ nhà → điểm lấy → các khoa → về nhà. Việc chưa có robot cũng được ước giờ giao (lượt sau).
Việc hẹn giờ không được giao trước `earliest`: chưa tới lúc thì để chờ, robot làm việc khác nếu còn kịp quay về.
Chỉ dùng thư viện chuẩn của Python — không mạng, không API ngoài, không train.
"""
from __future__ import annotations

import heapq
import itertools
import math
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone

# ------------------------------------------------------------------ cấu hình mặc định = cấu hình frontend (backend gửi đè được)
DEFAULTS = {
    "priorityWeight": {"URGENT": 6.0, "NORMAL": 1.0},  # 1 phút trễ việc khẩn = 6 phút trễ việc thường
    "graceSeconds": 60.0,                               # giao trong vòng 60 s sau hạn vẫn tính là kịp
    "beta": 0.005,                                      # β: 1 mét chạy nặng bằng 0.005 phút-trọng-số
    "serviceSeconds": 60.0,                             # đứng ở mỗi điểm dừng bao lâu
    "speedFactor": 1.0,                                 # tốc độ thực tế / tốc độ ghi trên giấy
    "onePickupPerTrip": True,                           # BR-10: mỗi chuyến lấy hàng ở 1 điểm, lấy hết rồi mới giao
    "pickupOneAtATime": False,                          # True = điểm lấy hàng phục vụ 1 robot một lúc, robot tới sau xếp hàng
    "minBattery": 20.0,                                 # dưới mức này robot không nhận việc
    "reserveBattery": 10.0,                             # chạy xong chuyến vẫn phải còn ít nhất chừng này
    "batteryPerMeter": 0.0,                             # % pin mỗi mét; 0 = không kiểm pin cả chuyến (như frontend)
    "nextRoundSeconds": 600.0,                          # robot rảnh mà không được giao: việc chờ đợi lượt điều phối sau
    "askAgainSeconds": 15.0,                            # việc hẹn giờ để lại thì sớm nhất cũng đi ở lần hỏi kế tiếp
    "noRobotSeconds": 7200.0,                           # không có robot nào chở được: coi như giao sau 2 giờ
    "timeLimitSeconds": 1.0,                            # bước 3 chạy tối đa bao lâu
    "maxRounds": 30,                                    # bước 3 chạy tối đa bao nhiêu vòng
}
EPS = 1e-6
FULL_SEARCH = 5        # chuyến tới 5 việc: thử mọi thứ tự giao (như bestSeq của engine.js)
PRIORITY_TEXT = {"URGENT": "khẩn"}


# ------------------------------------------------------------------ dữ liệu
@dataclass(frozen=True)
class Cost:
    """Điểm của kế hoạch, so 3 tầng: việc phải đi mà bị để lại, rồi trễ, rồi tổng."""
    late: float
    sum: float
    must_left: float = 0       # số việc KHẨN hoặc việc Operator đã chọn robot phải để lại lượt sau

    def __add__(self, other: "Cost") -> "Cost":
        return Cost(self.late + other.late, self.sum + other.sum, self.must_left + other.must_left)

    def better(self, other: "Cost") -> bool:
        if self.must_left != other.must_left:
            return self.must_left < other.must_left
        return self.late < other.late - EPS or (abs(self.late - other.late) <= EPS and self.sum < other.sum - EPS)

    def text(self) -> str:
        return (f"{self.must_left} việc phải đi bị để lại, " if self.must_left else "") + f"trễ {self.late:.2f}, tổng {self.sum:.2f}"

    def out(self) -> dict:
        return {"late": round(self.late, 3), "sum": round(self.sum, 3)}


ZERO, INF = Cost(0.0, 0.0), Cost(math.inf, math.inf, math.inf)


@dataclass
class Task:
    id: str
    priority: str
    robot_type: str
    pickup: str
    dropoff: str
    slots: int
    deadline_s: float | None   # còn bao nhiêu giây nữa là tới hạn (âm = đã quá hạn); None = không có hạn
    weight: float              # trọng số ưu tiên
    earliest_s: float | None = None   # việc hẹn giờ: không được giao trước lúc này; None = giao lúc nào cũng được
    only: str | None = None    # Operator đã chọn robot này

    @property
    def must(self) -> bool:
        return self.priority == "URGENT" or self.only is not None


@dataclass
class Bot:
    id: str
    type: str
    node: str                  # nhà của robot: xuất phát và quay về đây
    battery: float
    speed: float               # m/s
    capacity: int              # số ngăn
    available_s: float = 0.0   # còn bao lâu nữa đi được (0 = đi được ngay)


@dataclass
class Plan:
    """Kế hoạch: mỗi robot một dãy sự kiện (taskId, 'P' lấy | 'D' giao). Việc không có trong dãy nào là việc chờ."""
    routes: dict[str, list[tuple[str, str]]] = field(default_factory=dict)
    unassigned: dict[str, str] = field(default_factory=dict)   # taskId → lý do (điền khi đóng gói kết quả)

    def copy(self) -> "Plan":
        return Plan({r: list(ev) for r, ev in self.routes.items()}, dict(self.unassigned))


@dataclass
class RouteEval:
    cost: Cost
    meters: float              # kể cả đoạn về nhà
    finish_s: float            # lúc về tới nhà
    deliver_s: dict[str, float]
    wait_s: float = 0.0        # thời gian xếp hàng chờ ở điểm lấy hàng (robot khác đang lấy)


class _Turn:
    """Lịch của một robot sau kế hoạch này: lúc rảnh, và các khoảng đã giữ cho việc hẹn giờ."""
    def __init__(self, free: float, bot: Bot, ready: float):
        self.free, self.bot, self.ready, self.booked = free, bot, ready, []

    def fit(self, length: float, wish: float | None) -> float:
        """Lúc sớm nhất robot đi được `length` giây liền; `wish`: việc hẹn giờ không đi trước lúc này."""
        start = self.free if wish is None else max(self.ready, wish)
        for a, b in self.booked:
            if start + length <= a + EPS:
                break
            start = max(start, b)
        return start

    def take(self, start: float, end: float):
        if not self.booked and start <= self.free + EPS:
            self.free = self.ready = max(self.free, end)
        else:
            self.booked = sorted([*self.booked, (start, end)])


class Planner:
    def __init__(self, req: dict):
        self.cfg = {**DEFAULTS, **(req.get("config") or {})}
        self.dist = req.get("distances") or {}
        now = _parse_time(req.get("now")) or datetime.now(timezone.utc)
        tasks, robots, busy = req.get("tasks", []), req.get("robots", []), req.get("busyRobots") or []
        for name, rows, key in (("taskId", tasks, "taskId"), ("robotId", robots, "robotId")):
            ids = [r[key] for r in rows]
            if len(ids) != len(set(ids)):           # trùng mã → việc bị gộp mất âm thầm (tester bắt được) → từ chối luôn
                raise ValueError(f"{name} bị trùng: {sorted({i for i in ids if ids.count(i) > 1})}")
        self.tasks = {t["taskId"]: self._task(t, now) for t in tasks}
        self.bots = {r["robotId"]: self._bot(r, now) for r in robots}
        self.busy = sorted((self._bot(r, now) for r in busy), key=lambda b: b.id)
        known = {*self.bots, *(b.id for b in self.busy)}
        for t in self.tasks.values():
            if t.only not in known:                 # robot được chọn đã hỏng hay nghỉ: để robot khác chở
                t.only = None
        if self.cfg["speedFactor"] <= 0 or any(b.speed <= 0 for b in [*self.bots.values(), *self.busy]):
            raise ValueError("speed và speedFactor phải > 0")
        self.skipped_bots: dict[str, str] = {}
        self._eval_cache: dict[tuple, RouteEval | None] = {}
        self._seq_cache: dict[tuple, list | None] = {}
        self._plan_cache: dict[tuple, tuple[Cost, dict, dict]] = {}
        self.docks = {t.pickup for t in self.tasks.values()}   # các điểm lấy hàng
        self.trace: list[dict] = []        # nhật ký "AI nghĩ gì" từng bước — chỉ để xem, không ảnh hưởng kết quả
        self.tries = 0                     # đã thử bao nhiêu phương án

    def _log(self, step: str, text: str):
        self.trace.append({"step": step, "text": text})

    def _route_str(self, events) -> str:
        return " → ".join(f"{'lấy' if k == 'P' else 'giao'} {t}@"
                          f"{(self.tasks[t].pickup if k == 'P' else self.tasks[t].dropoff).split('-', 1)[-1]}"
                          for t, k in events) or "(rảnh)"

    # ---------- đọc đầu vào
    def _task(self, t: dict, now: datetime) -> Task:
        prio = str(t.get("priority") or "NORMAL").upper()
        deadline, earliest = _parse_time(t.get("deadline")), _parse_time(t.get("earliest"))
        return Task(
            id=t["taskId"], priority=prio, robot_type=t["robotType"],
            pickup=t["pickup"], dropoff=t["dropoff"], slots=int(t.get("slots", 1)),
            deadline_s=None if deadline is None else (deadline - now).total_seconds(),
            weight=float(self.cfg["priorityWeight"].get(prio, 1.0)),
            earliest_s=None if earliest is None or earliest <= now else (earliest - now).total_seconds(),
            only=t.get("robotId") or None,
        )

    def _bot(self, r: dict, now: datetime) -> Bot:
        free = _parse_time(r.get("availableAt"))
        return Bot(id=r["robotId"], type=r["type"], node=r["node"], battery=float(r.get("battery", 100)),
                   speed=float(r.get("speed", 1.0)), capacity=max(1, int(r.get("slots", 1))),
                   available_s=0.0 if free is None else max(0.0, (free - now).total_seconds()))

    def d(self, a: str, b: str) -> float:
        if a == b:
            return 0.0
        v = self.dist.get(a, {}).get(b)
        if v is None:
            v = self.dist.get(b, {}).get(a)
        return math.inf if v is None else float(v)

    def travel(self, bot: Bot, a: str, b: str) -> float:
        return self.d(a, b) / (bot.speed * self.cfg["speedFactor"])

    def _cost(self, deliver: dict[str, float], meters: float) -> Cost:
        late = total = 0.0
        for k, t in deliver.items():
            task = self.tasks[k]
            if task.deadline_s is not None:
                late += task.weight * max(0.0, t - (task.deadline_s + self.cfg["graceSeconds"])) / 60.0
            total += task.weight * t / 60.0
        return Cost(late, total + self.cfg["beta"] * meters)

    # ---------- chấm điểm một chuyến của một robot
    def evaluate(self, bot_id: str, events: list[tuple[str, str]]) -> RouteEval | None:
        """Mô phỏng robot chạy dãy sự kiện rồi về nhà. Trả None nếu không làm được (quá ngăn, hết pin, không có đường, giao sớm
        hơn khung hẹn)."""
        key = (bot_id, tuple(events))
        if key in self._eval_cache:
            return self._eval_cache[key]
        bot, cfg = self.bots[bot_id], self.cfg
        t, meters, load, here = bot.available_s, 0.0, 0, bot.node
        deliver: dict[str, float] = {}
        result: RouteEval | None = None
        one_pickup, first_pickup, delivered_any = cfg["onePickupPerTrip"], None, False
        started = False                    # robot đứng sẵn ở quầy vẫn phải mất thời gian lấy hàng (tester bắt được)
        for task_id, kind in events:
            task = self.tasks[task_id]
            node = task.pickup if kind == "P" else task.dropoff
            if one_pickup:                 # BR-10: lấy hết ở 1 điểm rồi mới đi giao
                if kind == "P" and (delivered_any or (first_pickup and node != first_pickup)):
                    break
                first_pickup = first_pickup or (node if kind == "P" else None)
                delivered_any = delivered_any or kind == "D"
            step = self.d(here, node)
            if math.isinf(step):
                break
            if node != here or not started:   # cùng chỗ với điểm trước thì không tốn thêm thời gian đứng
                t += step / (bot.speed * cfg["speedFactor"]) + cfg["serviceSeconds"]
            started = True
            meters += step
            here = node
            load += task.slots if kind == "P" else -task.slots
            if load > bot.capacity:
                break
            if kind == "D":
                if task.earliest_s is not None and t < task.earliest_s - EPS:
                    break
                deliver[task_id] = t
        else:
            home = self.d(here, bot.node)
            meters += home
            if not math.isinf(home) and bot.battery - meters * cfg["batteryPerMeter"] >= cfg["reserveBattery"]:
                result = RouteEval(self._cost(deliver, meters), meters, t + home / (bot.speed * cfg["speedFactor"]), deliver)
        self._eval_cache[key] = result
        return result

    def best_sequence(self, bot_id: str, task_ids) -> list[tuple[str, str]] | None:
        """Một điểm lấy mỗi chuyến: lấy hết rồi giao theo thứ tự tốt nhất (bestSeq: tới 5 việc thì thử mọi thứ tự)."""
        ids = sorted(task_ids)
        key = (bot_id, tuple(ids))
        if key in self._seq_cache:
            return self._seq_cache[key]
        pickups = [(x, "P") for x in ids]
        if len(ids) <= FULL_SEARCH:
            orders = itertools.permutations(ids)
        else:
            orders = [sorted(ids, key=lambda x: (_deadline(self.tasks[x]), -self.tasks[x].weight, x))]
        best, best_cost = None, INF
        for order in orders:
            events = pickups + [(x, "D") for x in order]
            self.tries += 1
            e = self.evaluate(bot_id, events)
            if e is not None and (best is None or e.cost.better(best_cost)):
                best, best_cost = events, e.cost
        self._seq_cache[key] = best
        return best

    def total_cost(self, plan: Plan) -> Cost:
        return self.plan_evals(plan)[0]

    def plan_evals(self, plan: Plan) -> tuple[Cost, dict[str, RouteEval], dict[str, tuple[float, str | None]]]:
        """Chấm CẢ KẾ HOẠCH (evaluate của engine.js).
        Trả (điểm, {robot: kết quả chuyến}, {việc chờ: (giờ giao ước, robot dự kiến)}). Có chuyến không làm được → INF."""
        key = tuple(sorted((b, tuple(ev)) for b, ev in plan.routes.items() if ev))
        if key in self._plan_cache:
            return self._plan_cache[key]
        evals = {}
        for b, ev in key:
            e = self.evaluate(b, list(ev))
            if e is None:
                self._plan_cache[key] = (INF, {}, {})
                return self._plan_cache[key]
            evals[b] = e
        if self.cfg["pickupOneAtATime"] and len(evals) >= 2:
            evals = self._queue_at_docks(key, evals)
        waiting, wait_cost = self._waiting(plan, evals)
        total = sum((e.cost for e in evals.values()), ZERO) + wait_cost
        self._plan_cache[key] = (total, evals, waiting)
        return self._plan_cache[key]

    def _queue_at_docks(self, key, evals: dict[str, RouteEval]) -> dict[str, RouteEval]:
        """Hai robot tới cùng một điểm lấy hàng → robot tới sau xếp hàng chờ robot trước lấy xong."""
        cfg = self.cfg
        visits: dict[str, list[dict]] = {}
        for b, ev in key:
            bot, here, vs = self.bots[b], self.bots[b].node, []
            for task_id, kind in ev:
                task = self.tasks[task_id]
                node = task.pickup if kind == "P" else task.dropoff
                if node != here or not vs:
                    vs.append({"node": node, "travel": self.travel(bot, here, node), "pickup": False, "drops": []})
                    here = node
                if kind == "P":
                    vs[-1]["pickup"] = True
                else:
                    vs[-1]["drops"].append(task_id)
            visits[b] = vs

        # mô phỏng theo thời gian: lần ghé nào tới trước thì xử lý trước (công bằng: ai tới trước lấy trước)
        free_at: dict[str, float] = {}
        state = {b: {"deliver": {}, "wait": 0.0, "finish": 0.0} for b in visits}
        heap = [(self.bots[b].available_s + visits[b][0]["travel"], b, 0) for b in visits]
        heapq.heapify(heap)
        while heap:
            arrive, b, i = heapq.heappop(heap)
            v, st = visits[b][i], state[b]
            start = arrive
            if v["pickup"] and v["node"] in self.docks:
                start = max(arrive, free_at.get(v["node"], 0.0))
                free_at[v["node"]] = start + cfg["serviceSeconds"]
                st["wait"] += start - arrive
            done = start + cfg["serviceSeconds"]
            for task_id in v["drops"]:
                st["deliver"][task_id] = done
            st["finish"] = done
            if i + 1 < len(visits[b]):
                heapq.heappush(heap, (done + visits[b][i + 1]["travel"], b, i + 1))

        out = {}
        for b, e in evals.items():
            st, bot = state[b], self.bots[b]
            back = st["finish"] + self.travel(bot, visits[b][-1]["node"], bot.node)
            out[b] = RouteEval(self._cost(st["deliver"], e.meters), e.meters, back, st["deliver"], st["wait"])
        return out

    def _waiting(self, plan: Plan, evals: dict[str, RouteEval]) -> tuple[dict[str, tuple[float, str | None]], Cost]:
        """Việc chưa có robot: ước giờ giao theo lượt rảnh của robot cùng loại (robot bận → robot rảnh không được giao
        → robot vừa chạy xong chuyến), mỗi lượt chở 1 việc. Không có robot nào → noRobotSeconds.
        Việc hẹn giờ giữ chỗ đúng khung giờ của nó, việc khác chen vào khoảng trống trước đó."""
        cfg = self.cfg
        assigned = {x for ev in plan.routes.values() for x, _ in ev}
        waiting = [t for t in self.tasks.values() if t.id not in assigned]
        if not waiting:
            return {}, ZERO
        pool: dict[str, list[_Turn]] = {}
        for bot in self.busy:
            pool.setdefault(bot.type, []).append(_Turn(bot.available_s, bot, bot.available_s))
        for b in sorted(plan.routes):
            bot = self.bots[b]
            free = evals[b].finish_s if b in evals else max(cfg["nextRoundSeconds"], bot.available_s)
            pool.setdefault(bot.type, []).append(_Turn(free, bot, evals[b].finish_s if b in evals else bot.available_s + cfg["askAgainSeconds"]))
        out, deliver, meters = {}, {}, 0.0
        for task in sorted(waiting, key=lambda t: (-t.weight, _deadline(t), t.id)):
            done, who = cfg["noRobotSeconds"], None
            best = None
            for turn in sorted(pool.get(task.robot_type, []), key=lambda s: s.free):
                bot = turn.bot
                if task.only is not None and bot.id != task.only:
                    continue
                go_m = self.d(bot.node, task.pickup) + self.d(task.pickup, task.dropoff)
                back_m = self.d(task.dropoff, bot.node)
                if math.isinf(go_m + back_m):   # robot không có đường tới thì xét robot rảnh kế tiếp
                    continue
                pace = bot.speed * cfg["speedFactor"]
                go, back = go_m / pace + 2 * cfg["serviceSeconds"], back_m / pace
                start = turn.fit(go + back, None if task.earliest_s is None else task.earliest_s - go)
                if best is None or start + go < best[0] - EPS:
                    best = (start + go, turn, start, start + go + back, go_m + back_m)
                if task.earliest_s is None and not turn.booked:   # như engine.js: robot rảnh sớm nhất
                    break
            if best is not None:
                done, turn, start, end, run_m = best
                turn.take(start, end)
                who = turn.bot.id
                meters += run_m        # việc chờ rồi cũng phải có xe chở: không tính mét thì AI để xe rảnh đứng không (lỗi số 12)
            out[task.id] = (done, who)
            deliver[task.id] = done
        return out, self._cost(deliver, meters) + Cost(0.0, 0.0, sum(t.must for t in waiting))

    # ---------- tìm chỗ nhét tốt nhất cho một việc
    def best_insertion(self, plan: Plan, task_id: str, only: str | None = None):
        """Thử mọi robot cùng loại × mọi chỗ đặt việc. Trả (điểm kế hoạch, robot, dãy_mới) tốt nhất; không có → (INF, None, None)."""
        task = self.tasks[task_id]
        best = (INF, None, None)
        for bot_id in sorted(plan.routes):
            if only and bot_id != only:
                continue
            if self.bots[bot_id].type != task.robot_type or task.only not in (None, bot_id):
                continue
            ev = plan.routes[bot_id]
            trial = Plan(dict(plan.routes))
            for cand in self._candidates(bot_id, ev, task_id):
                trial.routes[bot_id] = cand
                total = self.total_cost(trial)
                if total.better(best[0]):
                    best = (total, bot_id, cand)
        return best

    def _candidates(self, bot_id: str, ev: list, task_id: str):
        if self.cfg["onePickupPerTrip"]:
            cand = self.best_sequence(bot_id, {x for x, _ in ev} | {task_id})
            if cand is not None:
                yield cand
            return
        for i in range(len(ev) + 1):
            for j in range(i, len(ev) + 1):
                cand = ev[:i] + [(task_id, "P")] + ev[i:j] + [(task_id, "D")] + ev[j:]
                self.tries += 1
                if self.evaluate(bot_id, cand) is not None:     # quá ngăn / hết pin / không có đường
                    yield cand

    def _without(self, plan: Plan, task_id: str) -> Plan | None:
        """Kế hoạch bớt một việc. None: bớt việc đó thì các việc còn lại của chuyến bị giao sớm hơn giờ hẹn."""
        trial = plan.copy()
        owner = self._owner(plan, task_id)
        if owner is not None:
            rest = {x for x, _ in plan.routes[owner] if x != task_id}
            if self.cfg["onePickupPerTrip"] and rest:
                seq = self.best_sequence(owner, rest)
                if seq is None:
                    return None
                trial.routes[owner] = seq
            else:
                trial.routes[owner] = [e for e in plan.routes[owner] if e[0] != task_id]
        return trial

    # ---------- bước 1: lọc
    def step1_filter(self) -> Plan:
        plan = Plan()
        for b in sorted(self.bots.values(), key=lambda b: b.id):
            if b.battery < self.cfg["minBattery"]:
                self.skipped_bots[b.id] = f"pin {b.battery:.0f}% < {self.cfg['minBattery']:.0f}%"
                self._log("1-LỌC", f"loại {b.id}: {self.skipped_bots[b.id]}")
            else:
                plan.routes[b.id] = []
                self._log("1-LỌC", f"giữ {b.id} ({b.type}, ở {b.node}, pin {b.battery:.0f}%, {b.capacity} ngăn)")
        return plan

    # ---------- bước 2: chia nháp
    def step2_greedy(self, plan: Plan) -> Plan:
        order = sorted(self.tasks.values(), key=lambda t: (not t.must, _deadline(t), -t.weight, t.id))
        for task in order:
            before, current = self.tries, self.total_cost(plan)
            total, bot_id, cand = self.best_insertion(plan, task.id)
            if bot_id is None or not total.better(current):
                self._log("2-NHÁP", f"{task.id}: để chờ lượt sau ({current.text()})")
            else:
                plan.routes[bot_id] = cand
                self._log("2-NHÁP", f"{task.id} ({task.priority}, hạn {_deadline_text(task)}): thử "
                                    f"{self.tries - before} chỗ → tốt nhất là {bot_id} ({total.text()}). "
                                    f"{bot_id}: {self._route_str(cand)}")
        self._log("2-NHÁP", f"XONG bản nháp: {self.total_cost(plan).text()}")
        return plan

    def _why_unassigned(self, task: Task, plan: Plan) -> str:
        same_type = [b for b in self.bots.values() if b.type == task.robot_type and task.only in (None, b.id)]
        if not same_type and task.only is not None:
            return f"chờ {task.only} (Operator đã chọn)"
        if not same_type:
            return f"không có robot loại {task.robot_type} đang rảnh → chờ lượt chia sau"
        ready = [b for b in same_type if b.id in plan.routes]
        if not ready:
            return "robot cùng loại đều không đủ pin"
        # đi riêng một chuyến thì cần bao nhiêu pin (kể cả đường về)
        need = {b.id: (self.d(b.node, task.pickup) + self.d(task.pickup, task.dropoff) + self.d(task.dropoff, b.node))
                * self.cfg["batteryPerMeter"] + self.cfg["reserveBattery"] for b in ready}
        if self.cfg["batteryPerMeter"] > 0 and all(b.battery < need[b.id] < math.inf for b in ready):
            return f"robot cùng loại không đủ pin cho cả chuyến đi lẫn về (cần ít nhất {math.ceil(min(need.values()))}%)"
        if task.earliest_s is not None and self.best_insertion(Plan({b.id: [] for b in ready}), task.id)[1] is None:
            return "chưa tới giờ hẹn: đi bây giờ thì giao quá sớm"
        if self.best_insertion(plan, task.id)[1] is None:
            return "không xếp được vào chuyến nào: hết ngăn, khác điểm lấy hàng (BR-10) hoặc không có đường"
        return "chờ lượt sau: xếp vào chuyến bây giờ làm việc gấp hơn bị trễ hoặc giao muộn hơn"

    # ---------- bước 3: sửa dần
    def step3_improve(self, plan: Plan) -> tuple[Plan, dict]:
        stats = {"relocate": 0, "swap": 0, "replace": 0, "rounds": 0, "timeUp": False}
        stop_at = time.perf_counter() + float(self.cfg["timeLimitSeconds"])
        improved = True
        while improved and stats["rounds"] < int(self.cfg["maxRounds"]):
            improved = False
            stats["rounds"] += 1
            if time.perf_counter() > stop_at:
                stats["timeUp"] = True
                break
            # (a) CHUYỂN: nhấc 1 việc ra, đặt vào chỗ tốt nhất (robot khác, vị trí khác, hoặc về hàng chờ)
            for task_id in sorted(self.tasks):
                if time.perf_counter() > stop_at:          # hết giờ giữa vòng → dừng ngay (tester bắt được: 1 vòng có thể > 4 s)
                    stats["timeUp"] = True
                    break
                owner, current = self._owner(plan, task_id), self.total_cost(plan)
                trial = self._without(plan, task_id)
                if trial is None:
                    continue
                total, bot_id, cand = self.best_insertion(trial, task_id)
                if owner is not None and self.total_cost(trial).better(total):
                    total, bot_id, cand = self.total_cost(trial), None, None
                if not total.better(current):
                    continue
                if bot_id is None:
                    move = f"ĐỂ {task_id} chờ lượt sau (bỏ khỏi {owner})"
                else:
                    trial.routes[bot_id] = cand
                    move = (f"DỜI {task_id} sang vị trí khác trong chuyến {owner}" if bot_id == owner
                            else f"CHUYỂN {task_id}: {owner or 'hàng chờ'} → {bot_id}")
                self._log("3-SỬA", f"{move}. {current.text()} → {total.text()} (tốt hơn → GIỮ)")
                plan = trial
                stats["relocate"] += 1
                improved = True
            # (b) ĐỔI CHÉO: việc x của robot A ↔ việc y của robot B
            assigned = self._assigned(plan)
            for a_idx, x in enumerate(assigned):
                if time.perf_counter() > stop_at:
                    stats["timeUp"] = True
                    break
                for y in assigned[a_idx + 1:]:
                    ra, rb = self._owner(plan, x), self._owner(plan, y)
                    if ra == rb or self.tasks[x].robot_type != self.tasks[y].robot_type:
                        continue
                    before = self.total_cost(plan)
                    trial = self._without(plan, x)
                    trial = None if trial is None else self._without(trial, y)
                    if trial is None:
                        continue
                    _, b1, c1 = self.best_insertion(trial, x, only=rb)
                    if b1 is None:
                        continue
                    trial.routes[rb] = c1
                    _, b2, c2 = self.best_insertion(trial, y, only=ra)
                    if b2 is None:
                        continue
                    trial.routes[ra] = c2
                    after = self.total_cost(trial)
                    if after.better(before):
                        self._log("3-SỬA", f"ĐỔI CHÉO {x} ({ra}) ↔ {y} ({rb}). {before.text()} → {after.text()} (tốt hơn → GIỮ)")
                        plan = trial
                        stats["swap"] += 1
                        improved = True
            # (c) THAY CHỖ: việc w đang chờ lên xe thay việc x; x thử sang chỗ khác, không có chỗ tốt thì x chờ
            for w in sorted(set(self.tasks) - set(self._assigned(plan))):
                if time.perf_counter() > stop_at:
                    stats["timeUp"] = True
                    break
                before = self.total_cost(plan)
                best, swapped, out_id = before, None, None
                for x in self._assigned(plan):
                    if self.tasks[x].robot_type != self.tasks[w].robot_type:
                        continue
                    trial = self._without(plan, x)
                    if trial is None:
                        continue
                    after, bot_id, cand = self.best_insertion(trial, w, only=self._owner(plan, x))
                    if bot_id is None:
                        continue
                    trial.routes[bot_id] = cand
                    moved, other, cand = self.best_insertion(trial, x)
                    if other is not None and moved.better(after):
                        trial.routes[other] = cand
                        after = moved
                    if after.better(best):
                        best, swapped, out_id = after, trial, x
                if swapped is not None:
                    self._log("3-SỬA", f"THAY CHỖ: {w} (đang chờ) lên xe thay {out_id}. {before.text()} → {best.text()} (tốt hơn → GIỮ)")
                    plan = swapped
                    stats["replace"] += 1
                    improved = True
        self._log("3-SỬA", f"DỪNG sau {stats['rounds']} vòng: {self.total_cost(plan).text()}")
        return plan, stats

    def _assigned(self, plan: Plan) -> list[str]:
        return sorted({e[0] for ev in plan.routes.values() for e in ev})

    @staticmethod
    def _owner(plan: Plan, task_id: str) -> str | None:
        return next((r for r, ev in plan.routes.items() if any(e[0] == task_id for e in ev)), None)

    # ---------- chạy cả 4 bước
    def solve(self, improve: bool = True) -> dict:
        t0 = time.perf_counter()
        draft = self.step2_greedy(self.step1_filter())
        draft_cost = self.total_cost(draft)
        final, stats = (self.step3_improve(draft.copy()) if improve else (draft, {}))
        final_cost = self.total_cost(final)
        return self._output(draft, draft_cost, final, final_cost, stats, time.perf_counter() - t0, improve)

    # ---------- bước 4: đóng gói kết quả
    def _output(self, draft, draft_cost, plan, cost, stats, elapsed, improved) -> dict:
        plans, explain = [], []
        _, evals, waiting = self.plan_evals(plan)
        for bot_id in sorted(plan.routes):
            ev = plan.routes[bot_id]
            if not ev:
                continue
            e = evals[bot_id]
            plans.append({
                "robotId": bot_id,
                "stops": self._stops(ev),
                "taskIds": sorted({x[0] for x in ev}),
                "distanceM": round(e.meters, 1),
                "finishInSec": round(e.finish_s),
                "queueWaitSec": round(e.wait_s),          # chờ ở điểm lấy hàng vì robot khác đang lấy
                "cost": e.cost.out(),
            })
            for task_id in sorted(e.deliver_s, key=e.deliver_s.get):
                mates = sorted({x[0] for x in ev} - {task_id})
                explain.append(self._explain(task_id, bot_id, e.deliver_s[task_id],
                                             (f", gom chung với {', '.join(mates)}" if mates else "")
                                             + (f", xếp hàng chờ lấy hàng ~{e.wait_s:.0f}s" if e.wait_s >= 1 else "")))
        for task_id in sorted(waiting, key=lambda k: (waiting[k][0], k)):
            plan.unassigned[task_id] = self._why_unassigned(self.tasks[task_id], plan)
            explain.append(self._explain(task_id, None, waiting[task_id][0], f" ({plan.unassigned[task_id]})"))
        gain = _gain(draft_cost, cost)
        return {
            "plans": plans,
            "unassigned": [{"taskId": k, "reason": v} for k, v in sorted(plan.unassigned.items())],
            "skippedRobots": [{"robotId": k, "reason": v} for k, v in sorted(self.skipped_bots.items())],
            "explain": explain,
            "score": {
                "draft": draft_cost.out(),               # bản nháp = "hạn sớm trước, chỗ tốt nhất"
                "final": cost.out(),                     # sau khi AI sửa dần
                "improvementPct": round(gain, 1),
                "draftUrgentWaiting": self._urgent_waiting(draft), "urgentWaiting": self._urgent_waiting(plan),   # việc khẩn phải chờ lượt sau
                "lateTasks": sum(1 for x in explain if x["lateSec"] > 0),
                "draftLateTasks": self._late_count(draft),
                **self._totals(draft, "draft"),
                **self._totals(plan, "final"),
            },
            "meta": {"algorithm": "greedy-insertion + local-search (relocate, swap, replace)",
                     "improved": improved, "elapsedMs": round(elapsed * 1000, 1), "tried": self.tries, **stats},
            "trace": self.trace,     # từng bước AI nghĩ (để Operator/hội đồng xem; backend có thể bỏ qua)
        }

    def _explain(self, task_id: str, bot_id: str | None, eta: float, extra: str) -> dict:
        task = self.tasks[task_id]
        late = self._late_s(task, eta)
        due = "không có hạn" if task.deadline_s is None else f"hạn còn {task.deadline_s / 60:.1f} phút"
        return {
            "taskId": task_id, "robotId": bot_id, "priority": task.priority, "etaSec": round(eta),
            "deadlineInSec": None if task.deadline_s is None else round(task.deadline_s), "lateSec": round(late),
            "text": (f"{task_id} ({PRIORITY_TEXT.get(task.priority, 'thường')}) → {bot_id or 'chờ lượt sau'}{extra}"
                     f"; giao sau ~{eta / 60:.1f} phút, {due}"
                     + (f" → TRỄ {late / 60:.1f} phút" if late > 0 else " → kịp")),
        }

    def _late_s(self, task: Task, eta: float) -> float:
        """Trễ tính từ hạn, nhưng giao trong GRACE sau hạn vẫn là kịp (reasonFor của engine.js)."""
        if task.deadline_s is None or eta < task.deadline_s + self.cfg["graceSeconds"]:
            return 0.0
        return eta - task.deadline_s

    def _totals(self, plan: Plan, prefix: str) -> dict:
        """Tổng mét chạy và lúc robot cuối cùng về nhà — backend lưu để so AI với luật."""
        evals = list(self.plan_evals(plan)[1].values())
        return {f"{prefix}DistanceM": round(sum(e.meters for e in evals), 1),
                f"{prefix}FinishSec": round(max((e.finish_s for e in evals), default=0)),
                f"{prefix}QueueWaitSec": round(sum(e.wait_s for e in evals))}

    def _urgent_waiting(self, plan: Plan) -> int:
        return sum(self.tasks[k].priority == "URGENT" for k in self.plan_evals(plan)[2])

    def _late_count(self, plan: Plan) -> int:
        _, evals, waiting = self.plan_evals(plan)
        etas = [(k, t) for e in evals.values() for k, t in e.deliver_s.items()] + [(k, w[0]) for k, w in waiting.items()]
        return sum(1 for k, t in etas if self._late_s(self.tasks[k], t) > 0)

    def _stops(self, events: list[tuple[str, str]]) -> list[dict]:
        """Dãy sự kiện → điểm dừng. Hai sự kiện liền nhau cùng điểm, cùng hành động thì gộp làm một."""
        stops: list[dict] = []
        for task_id, kind in events:
            task = self.tasks[task_id]
            node = task.pickup if kind == "P" else task.dropoff
            action = "PICKUP" if kind == "P" else "DELIVER"
            if stops and stops[-1]["nodeId"] == node and stops[-1]["action"] == action:
                stops[-1]["taskIds"].append(task_id)
            else:
                stops.append({"seq": len(stops) + 1, "nodeId": node, "action": action, "taskIds": [task_id]})
        return stops


def _deadline(task: Task) -> float:
    return 1e9 if task.deadline_s is None else task.deadline_s


def _deadline_text(task: Task) -> str:
    return "không có" if task.deadline_s is None else f"{task.deadline_s:.0f}s"


def _gain(draft: Cost, final: Cost) -> float:
    """% cải thiện: theo số việc phải đi bị để lại nếu bớt được, không thì theo phút trễ nếu bản nháp có trễ, không nữa thì theo tổng."""
    if draft.must_left > final.must_left:
        return (draft.must_left - final.must_left) / draft.must_left * 100
    if draft.late > EPS:
        return (draft.late - final.late) / draft.late * 100
    if draft.sum > EPS and not math.isinf(draft.sum):
        return (draft.sum - final.sum) / draft.sum * 100
    return 0.0


_FRACTION = re.compile(r"\.(\d+)")


def _parse_time(s):
    """Đọc giờ ISO-8601. .NET gửi 7 chữ số lẻ giây ("…:18.6393954Z"), Python < 3.11 chỉ đọc đúng 3 hoặc 6
    → đưa phần lẻ về đúng 6 chữ số (micro giây) trước khi đọc. Không có múi giờ thì coi là UTC."""
    if not s:
        return None
    text = str(s).strip().replace("Z", "+00:00").replace("z", "+00:00")
    text = _FRACTION.sub(lambda m: "." + (m.group(1) + "000000")[:6], text, count=1)
    dt = datetime.fromisoformat(text)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def plan(req: dict) -> dict:
    """Hàm chính: backend gửi yêu cầu (dict) → trả kế hoạch (dict). `improve: false` = chỉ chạy bản nháp."""
    return Planner(req).solve(improve=req.get("improve", True))
