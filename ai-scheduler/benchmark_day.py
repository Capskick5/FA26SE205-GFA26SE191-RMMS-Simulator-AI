"""benchmark_day — một ngày làm việc ở tầng 2 (7:00–17:00) với điều phối liên tục, chạy lại ra đúng số cũ.

    python ai-scheduler/benchmark_day.py        # 6 ngày ngẫu nhiên cho mỗi mức đơn, khoảng nửa phút
    python ai-scheduler/benchmark_day.py 20     # 20 ngày cho mỗi mức

Trả lời hai câu: đơn hẹn giờ có tới đúng giờ không, và đơn không hẹn phải chờ bao lâu. Đơn hẹn dồn vào giờ phát thuốc (8, 10, 14, 16 giờ),
xen đơn không hẹn và đơn khẩn. Robot chạy lệch ước tính 5–15%, mỗi nơi đứng 15–70 giây, hao pin và phải sạc như robot mô phỏng.
Vòng lặp như backend: hỏi lại khi có đơn mới, khi robot sắp về, và mỗi 15 giây lúc còn đơn chờ.

So hai cách chọn trên CÙNG một ngày:
  TRƯỚC  ai đặt trước đi trước, đầy robot này mới tới robot kế, giao theo thứ tự đặt
  AI     planner.py
"""
import heapq
import multiprocessing
import random
import statistics
import sys
from datetime import datetime, timedelta, timezone

from benchmark import DEPTS, ROBOTS
from floor_graph import FloorGraph
from planner import Planner

DAY = datetime(2026, 11, 21, tzinfo=timezone.utc)
HOUR, EARLY, LATE, GATHER, ASK_AGAIN = 3600, 600, 300, 15, 15     # khung hẹn: sớm 10 phút, trễ 5 phút
CONFIG = {"serviceSeconds": 60, "speedFactor": 1.0, "timeLimitSeconds": 0.3, "batteryPerMeter": 0.15, "reserveBattery": 15,
          "minBattery": 20, "graceSeconds": LATE}
CASES = [(8, 300), (16, 300), (40, 300), (16, 120)]               # (đơn hẹn mỗi giờ phát thuốc, giây giữa hai đơn không hẹn)


def iso(seconds):
    return (DAY + timedelta(seconds=seconds)).isoformat()


def orders(seed, booked, gap):
    r, out = random.Random(seed), []

    def add(at, due, priority):
        sup = r.random() < 0.3
        out.append({"at": at, "due": due, "priority": priority, "robotType": "SUPPLY_CART" if sup else "MED_CART",
                    "pickup": "F2-STORE" if sup else "F2-PHARM", "dropoff": r.choice(DEPTS)})

    for hour in (8, 10, 14, 16):
        for _ in range(booked):
            add(7 * HOUR + r.random() * 60, (hour + r.choice([0, 0, 0, 0.25, -0.25])) * HOUR, "NORMAL")
    t = 7 * HOUR
    while (t := t + r.expovariate(1 / gap)) < 16.5 * HOUR:
        add(t, None, "URGENT" if r.random() < 0.15 else "NORMAL")
    out.sort(key=lambda o: o["at"])
    return [{"taskId": f"T{i:03d}", **o} for i, o in enumerate(out)]


def task(o):
    due = o["due"] or o["at"] + (900 if o["priority"] == "URGENT" else HOUR)
    row = {k: o[k] for k in ("taskId", "priority", "robotType", "pickup", "dropoff")}
    return {**row, "deadline": iso(due), **({"earliest": iso(o["due"] - EARLY)} if o["due"] else {})}


def by_ai(req, waiting, t):
    return {p["robotId"]: [x for s in p["stops"] if s["action"] == "DELIVER" for x in s["taskIds"]] for p in Planner(req).solve()["plans"]}


def first_come(req, waiting, t):
    """Robot đi được ngay lấy đơn theo thứ tự đặt; đơn hẹn thì tới khung giờ mới lấy (ước theo đường đi, như AI)."""
    d, trips = req["distances"], {}
    metres = lambda a, b: 0.0 if a == b else (d.get(a, {}).get(b) or d.get(b, {}).get(a))
    for bot in (b for b in req["robots"] if "availableAt" not in b):
        here, clock, got = bot["node"], t, []
        for o in waiting:
            if o["robotType"] != bot["type"] or len(got) == bot["slots"] or any(o["taskId"] in x for x in trips.values()):
                continue
            to_pickup = 0 if got else metres(here, o["pickup"]) / bot["speed"] + 60
            start = o["pickup"] if not got else here
            arrive = clock + to_pickup + metres(start, o["dropoff"]) / bot["speed"] + 60
            if o["due"] and arrive < o["due"] - EARLY:
                continue
            here, clock = o["dropoff"], arrive
            got.append(o["taskId"])
        if got:
            trips[bot["robotId"]] = got
    return trips


def day(args):
    seed, booked, gap, choose = args
    graph = FloorGraph("F2")
    distances = graph.distances([b["node"] for b in ROBOTS] + ["F2-STORE", "F2-PHARM"] + DEPTS)
    metres = lambda a, b: 0.0 if a == b else (distances.get(a, {}).get(b) or distances.get(b, {}).get(a))
    r, todo = random.Random(seed + 999), orders(seed, booked, gap)
    bots = {b["robotId"]: {**b, "last": 0.0, "ready": 0.0} for b in ROBOTS}   # last: giao xong điểm cuối; ready: đã sạc xong ở trạm
    waiting, done, trips, events = [], {}, 0, [o["at"] for o in todo]
    heapq.heapify(events)
    ask = float("inf")                                            # lúc hỏi lại dù không có gì đổi
    while events or waiting:
        t = min(ask, events[0] if events else ask)
        while events and events[0] <= t:
            heapq.heappop(events)
        while todo and todo[0]["at"] <= t + 1e-9:
            waiting.append(todo.pop(0))
        now = [b for b in bots.values() if b["ready"] <= t + 1e-9]
        open_now = [o for o in waiting if not o["due"] or o["due"] - EARLY - 300 <= t]
        if not open_now or not now:                               # chưa đơn nào tới giờ, hoặc mọi robot còn bận
            ask = float("inf") if not waiting else min(b["ready"] for b in bots.values()) if open_now else min(o["due"] for o in waiting) - EARLY - 300
            continue
        ask = t + ASK_AGAIN
        soon = [b for b in bots.values() if b not in now and b["last"] <= t + 1e-9]
        row = lambda b: {**{k: b[k] for k in ("robotId", "type", "node", "speed", "slots")}, "battery": 95}
        req = {"now": iso(t), "config": CONFIG, "distances": distances, "tasks": [task(o) for o in waiting],
               "robots": [row(b) for b in now] + [{**row(b), "availableAt": iso(b["ready"])} for b in soon],
               "busyRobots": [{**row(b), "availableAt": iso(b["ready"])} for b in bots.values() if b not in now and b not in soon]}
        by = {o["taskId"]: o for o in waiting}
        for rid, ids in choose(req, waiting, t).items():
            bot = bots[rid]
            urgent = any(by[x]["priority"] == "URGENT" for x in ids)
            if bot not in now or not urgent and t < min(by[x]["at"] for x in ids) + GATHER - 1e-9:
                continue
            clock, run = t, 0.0
            stops = [by[ids[0]]["pickup"]] + [by[x]["dropoff"] for x in ids]
            for here, there in zip([bot["node"]] + stops, stops):
                if here != there:
                    run += metres(here, there)
                    clock += metres(here, there) / bot["speed"] * r.uniform(0.95, 1.15) + r.uniform(15, 70)
                if there != stops[0]:
                    done.update({x: clock for x in ids if by[x]["dropoff"] == there and x not in done})
            home = metres(stops[-1], bot["node"])
            bot["last"], bot["ready"] = clock, clock + home / bot["speed"] * r.uniform(0.95, 1.15) + (run + home) * 0.15   # sạc 1%/giây
            trips += 1
            heapq.heappush(events, bot["ready"])
            heapq.heappush(events, bot["last"])
        waiting = [o for o in waiting if o["taskId"] not in done]
    every = orders(seed, booked, gap)
    wait = lambda priority: [(done[o["taskId"]] - o["at"]) / 60 for o in every if not o["due"] and o["priority"] == priority]
    return {"booked": [done[o["taskId"]] - o["due"] for o in every if o["due"]], "normal": wait("NORMAL"), "urgent": wait("URGENT"),
            "orders": len(every), "trips": trips}


def main():
    days = int(sys.argv[1]) if len(sys.argv) > 1 else 6
    ways = [("TRƯỚC", first_come), ("AI", by_ai)]
    jobs = [(seed, *case, way) for case in CASES for _, way in ways for seed in range(days)]
    with multiprocessing.Pool() as pool:
        rows = iter(pool.map(day, jobs, chunksize=1))
    print(f"{days} ngày mỗi dòng. Đơn hẹn: trễ là tới sau giờ hẹn quá 5 phút; robot nhắm tới sớm nhất 10 phút trước.\n")
    print("đơn/ngày | cách  | đơn hẹn bị trễ | trễ nhất   | tới sớm TB | đơn thường TB / lâu nhất | đơn khẩn TB / lâu nhất | đơn mỗi chuyến")
    for _ in CASES:
        for name, _ in ways:
            got = [next(rows) for _ in range(days)]
            booked, normal, urgent = (sorted(v for g in got for v in g[k]) for k in ("booked", "normal", "urgent"))
            print(f"{statistics.mean(g['orders'] for g in got):8.0f} | {name:<5} | {sum(v > LATE for v in booked):4d} / {len(booked):<7d} | "
                  f"{max(0, booked[-1]) / 60:5.1f} phút | {-statistics.mean(booked) / 60:5.1f} phút | "
                  f"{statistics.mean(normal):10.1f} / {normal[-1]:4.1f} phút   | {statistics.mean(urgent):9.1f} / {urgent[-1]:4.1f} phút | "
                  f"{sum(g['orders'] for g in got) / sum(g['trips'] for g in got):.2f}")


if __name__ == "__main__":
    main()
