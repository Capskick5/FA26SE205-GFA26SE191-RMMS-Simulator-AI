"""benchmark_best — AI có chọn đúng phương án tốt nhất không?

    python ai-scheduler/benchmark_best.py          # 200 kịch bản của benchmark.py, lấy những kịch bản tới 9 việc
    python ai-scheduler/benchmark_best.py 500

Kịch bản nhỏ thì thử hết được: mỗi việc đi với robot nào, hoặc để lại lượt sau. Chấm cùng một cách với AI,
rồi đếm bao nhiêu lần AI ra đúng điểm tốt nhất. Kịch bản có seed cố định → chạy lại ra đúng số cũ.
"""
import itertools
import sys
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "demo")]
from benchmark import scenario  # noqa: E402
from floor_graph import FloorGraph  # noqa: E402
from planner import Plan, Planner  # noqa: E402

MAX_TASKS = 9          # nhiều việc hơn thì số cách chia quá lớn để thử hết

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def best_of_all(p: Planner):
    """Điểm tốt nhất trong mọi cách chia việc."""
    tasks, best = list(p.tasks.values()), None
    choices = [[b for b in p.bots if p.bots[b].type == t.robot_type] + [None] for t in tasks]
    for pick in itertools.product(*choices):
        load = {b: [t for t, chosen in zip(tasks, pick) if chosen == b] for b in p.bots}
        if any(sum(t.slots for t in ts) > p.bots[b].capacity for b, ts in load.items()):
            continue
        routes = {b: p.best_sequence(b, [t.id for t in ts]) if ts else [] for b, ts in load.items()}
        if any(r is None for r in routes.values()):
            continue
        cost = p.total_cost(Plan(routes=routes))
        if best is None or cost.better(best):
            best = cost
    return best


def compare(seed: int):
    req = scenario(seed, FloorGraph("F2"))
    if len(req["tasks"]) > MAX_TASKS:
        return None
    p = Planner(req)
    draft = p.step2_greedy(p.step1_filter())
    final, _ = p.step3_improve(draft.copy())
    best = best_of_all(p)
    return not best.better(p.total_cost(final)), not best.better(p.total_cost(draft))


def main():
    n = int(next((a for a in sys.argv[1:] if a.isdigit()), 200))
    with Pool() as pool:
        rows = [r for r in pool.map(compare, range(n), chunksize=4) if r]
    for name, hits in (("AI", sum(r[0] for r in rows)), ("Bản chia nháp", sum(r[1] for r in rows))):
        print(f"{name:14} đúng phương án tốt nhất {hits}/{len(rows)} kịch bản ({100 * hits / len(rows):.0f}%)")


if __name__ == "__main__":
    main()
