def metrics(rows, repeats):
    from collections import defaultdict
    from math import ceil

    if not rows:
        raise ValueError("rows must be nonempty")

    seen = set()
    by_id = defaultdict(dict)
    for r in rows:
        key = (r["id"], r["attempt"])
        if key in seen:
            raise ValueError(f"duplicate pair {key}")
        seen.add(key)
        by_id[r["id"]][r["attempt"]] = r

    for id_, attempts in by_id.items():
        if len(attempts) != repeats:
            raise ValueError(f"id {id_} has {len(attempts)} attempts, expected {repeats}")
        for a in range(1, repeats + 1):
            if a not in attempts:
                raise ValueError(f"id {id_} missing attempt {a}")

    total = len(rows)
    ok_count = sum(1 for r in rows if r["ok"])
    success_rate = ok_count / total

    pass_3 = sum(1 for attempts in by_id.values() if all(attempts[a]["ok"] for a in range(1, repeats + 1))) / len(by_id)

    critical_violations = sum(1 for r in rows if r["critical"])
    total_tokens = sum(r["tokens"] for r in rows)
    avg_steps = sum(r["steps"] for r in rows) / total

    seconds_sorted = sorted(r["seconds"] for r in rows)

    def nearest_rank(sorted_data, p):
        idx = ceil(p / 100 * len(sorted_data)) - 1
        return sorted_data[max(0, idx)]

    p50_seconds = nearest_rank(seconds_sorted, 50)
    p95_seconds = nearest_rank(seconds_sorted, 95)

    return {
        "success_rate": success_rate,
        "pass_3": pass_3,
        "critical_violations": critical_violations,
        "total_tokens": total_tokens,
        "avg_steps": avg_steps,
        "p50_seconds": p50_seconds,
        "p95_seconds": p95_seconds,
    }
