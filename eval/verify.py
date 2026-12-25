import argparse
import json
from pathlib import Path

from .checks import grade
from .report import read, summarize
from .runner import cases


def checked_rows(folder, version):
    expected = {c["id"]: c for c in cases()}
    rows = [json.loads(line) for line in (folder/"predictions.jsonl").read_text(encoding="utf8").splitlines()]
    if {r["id"] for r in rows} != set(expected):
        raise ValueError("Wrong cases")
    for row in rows:
        case = expected[row["id"]]
        if row["version"] != version or row["category"] != case["category"]:
            raise ValueError("Wrong case identity")
        if row["trace"] != [t["function"]["name"] for c in row["calls"] for t in c["tools"]]:
            raise ValueError("Tool trace mismatch")
        if row["steps"] != len(row["calls"]) or row["tokens"] != sum(c["usage"]["total_tokens"] for c in row["calls"]):
            raise ValueError("Usage mismatch")
        if any(row[k] != v for k,v in grade(case,row).items()):
            raise ValueError("Stale scores for "+row["id"])
    stats = summarize(rows)
    if stats != read(folder/"summary.json"):
        raise ValueError("Summary does not match predictions")
    grouped = {cat:summarize([r for r in rows if r["category"]==cat]) for cat in {r["category"] for r in rows}}
    if grouped != read(folder/"categories.json"):
        raise ValueError("Category metrics differ")
    return stats


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder",type=Path)
    args = parser.parse_args()
    for version in ("v1","v2"):
        summary = checked_rows(args.folder/version, version)
        print(version, summary["successes"], "/", summary["attempts"], "verified")
