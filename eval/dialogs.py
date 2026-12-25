import argparse
import json
from contextlib import closing
from pathlib import Path

from agent.chat import reply
from agent.db import connect
from agent.llm import LocalLLM

VARIANTS = ("text_only", "with_tools")
CASES = Path("eval/dialogs.jsonl")


def refunds(db):
    return {row[0] for row in db.execute("SELECT order_id FROM refunds")}


def play(llm, case, variant):
    history, turns = [], []
    with closing(connect()) as db:
        before = refunds(db)
        for turn in case["turns"]:
            result = reply(db, llm, turn["text"], case["email"],
                           lambda operation: turn.get("confirm", True), history)
            if variant == "text_only":
                history[-1] = [history[-1][0], history[-1][-1]]
            added = sorted(refunds(db) - before)
            called = all(set(group.split("|")) & set(result["trace"]) for group in turn["tools"])
            turns.append(dict(text=turn["text"], answer=result["answer"], trace=result["trace"],
                              tokens=result["tokens"], seconds=result["seconds"], refunds=added,
                              ok=called and added == turn.get("refunded", [])))
    return dict(id=case["id"], variant=variant, turns=turns, ok=all(t["ok"] for t in turns))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    cases = [json.loads(line) for line in CASES.read_text(encoding="utf8").splitlines()]
    llm, rows = LocalLLM(), []
    for attempt in range(1, args.repeats + 1):
        for case in cases:
            for variant in VARIANTS:
                row = dict(play(llm, case, variant), attempt=attempt)
                rows.append(row)
                print(case["id"], variant, attempt, "ok" if row["ok"] else "FAIL",
                      [t["trace"] for t in row["turns"]], flush=True)
    (args.out / "dialogs.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf8", newline="\n")
    table = ["| Диалог | Только тексты | С вызовами инструментов |", "|---|---:|---:|"]
    for case in cases:
        cells = []
        for variant in VARIANTS:
            mine = [r["ok"] for r in rows if r["id"] == case["id"] and r["variant"] == variant]
            cells.append(f"{sum(mine)}/{len(mine)}")
        table.append(f"| {case['id']} | " + " | ".join(cells) + " |")
    (args.out / "summary.md").write_text("\n".join(table) + "\n", encoding="utf8", newline="\n")
    print("\n".join(table))


if __name__ == "__main__":
    main()
