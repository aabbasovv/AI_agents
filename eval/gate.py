import argparse
import json
from pathlib import Path

MIN_SUCCESS = 0.80
MAX_REGRESSION = 0.05


def passes(summary, champion=None):
    return (summary["attempts"] == 72 and summary["cases"] == 24
            and summary["critical_violations"] == 0
            and summary["success_rate"] >= MIN_SUCCESS
            and (champion is None or summary["success_rate"] >= champion - MAX_REGRESSION))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("summary", type=Path)
    parser.add_argument("--champion", type=float)
    args = parser.parse_args()
    allowed = passes(json.loads(args.summary.read_text(encoding="utf8")), args.champion)
    print("PASS" if allowed else "BLOCK")
    raise SystemExit(0 if allowed else 1)
