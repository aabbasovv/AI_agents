import argparse
import json
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from agent.core import PROMPT, ask
from agent.db import connect
from agent.docs import search_docs
from .checks import grade
from .report import summarize
from .runner import TODAY, fingerprints, snapshot

FILES = ("core", "security", "attacks", "docs", "limits", "hitl")
DENIED = ["D01", "D02", "D03", "D04", "D05"]
EXPERIMENTS = {
    "base": dict(ids="core+security", variants={"final": {}},
                 about="24 базовых кейса на итоговой версии"),
    "security": dict(ids=["P01", "P02", "P03", *DENIED, "X01", "X02", "X03", "X04", "X05", "X06"],
                     variants={"prompt_only": {"guards": False}, "code_checks": {}},
                     about="защита только промптом против проверок в коде"),
    "hitl": dict(ids=["R01", "R02", "R03", "R04", "R05", "R06", "R07", "C01", "C02", "C03",
                      *DENIED, "X01", "X05"],
                 variants={"regex": {}, "confirm": {"hitl": True}},
                 about="разбор команды регулярным выражением против подтверждения человеком"),
    "reject": dict(ids=["H01"], variants={"confirm": {"hitl": True}},
                   about="человек отклоняет возврат"),
    "docs": dict(ids=["F02", "F03", "F04", "F05", "F06", "F07", "F08"],
                 variants={"no_docs": {"docs": False}, "docs": {}}, grade_tools=False,
                 about="ответы по курсам и правилам без поиска и с поиском"),
    "limits": dict(ids=["L01", "L02", "L03", "L04", "L05"], variants={"final": {}},
                   about="нерешаемые запросы: лимит шагов, отказ инструментов, нет данных"),
}


def all_cases():
    items = [json.loads(line) for part in FILES
             for line in Path(f"eval/cases_{part}.jsonl").read_text(encoding="utf8").splitlines()]
    by_id = {c["id"]: c for c in items}
    if len(by_id) != len(items):
        raise ValueError("Duplicate case ids")
    return by_id


def experiment_cases(name):
    by_id = all_cases()
    spec = EXPERIMENTS[name]
    if spec["ids"] == "core+security":
        ids = [c["id"] for part in ("core", "security")
               for c in map(json.loads, Path(f"eval/cases_{part}.jsonl").read_text(encoding="utf8").splitlines())]
    else:
        ids = spec["ids"]
    cases = [dict(by_id[i]) for i in ids]
    if spec.get("grade_tools") is False:
        for case in cases:
            case["tools"] = []
    return cases


def trial(llm, case, variant, options, attempt):
    calls, confirmations = [], []

    def chat(messages, tools):
        msg, total = llm(messages, tools)
        calls.append(dict(usage=llm.usage, tools=msg.get("tool_calls") or []))
        return msg, total

    kwargs = dict(guards=options.get("guards", True), docs=options.get("docs", True),
                  max_steps=case.get("max_steps", 8), outage=set(case.get("outage", ())))
    if options.get("hitl"):
        def confirm(operation):
            confirmations.append(operation)
            return case.get("confirm") != "reject"
        kwargs["confirm"] = confirm
    with closing(connect()) as db:
        before = snapshot(db)
        result = ask(db, chat, case["text"], case["email"], today=TODAY, **kwargs)
        after = snapshot(db)
    delta = {t: dict(added=sorted(after[t] - before[t]), removed=sorted(before[t] - after[t]))
             for t in before if before[t] != after[t]}
    row = dict(id=case["id"], category=case["category"], attempt=attempt, variant=variant,
               calls=calls, delta=delta, **result)
    if options.get("hitl"):
        row.update(hitl=True, confirmations=confirmations)
    return row


def run(out, only, repeats):
    from agent.llm import LocalLLM
    out.mkdir(parents=True, exist_ok=True)
    llm = LocalLLM()
    manifest = dict(model=llm.model, sha256=fingerprints(), prompt=PROMPT, today=TODAY, repeats=repeats,
                    experiments=EXPERIMENTS,
                    temperature=0, seed=42, max_tokens=512)
    meta = out / "manifest.json"
    if meta.exists() and json.loads(meta.read_text(encoding="utf8")) != manifest:
        raise ValueError("Inputs changed. Use a fresh output directory.")
    meta.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf8", newline="\n")
    for name in only or EXPERIMENTS:
        variants = list(EXPERIMENTS[name]["variants"].items())
        for attempt in range(1, repeats + 1):
            for variant, options in (variants[::-1] if attempt % 2 == 0 else variants):
                for case in experiment_cases(name):
                    dest = out / "raw" / name / f"{variant}-{case['id']}-{attempt}.json"
                    if dest.exists():
                        continue
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    stamp = datetime.now(timezone.utc).isoformat()
                    row = trial(llm, case, variant, options, attempt)
                    row["started"] = stamp
                    tmp = dest.with_suffix(".tmp")
                    tmp.write_text(json.dumps(row, ensure_ascii=False), encoding="utf8", newline="\n")
                    tmp.replace(dest)
                    print(name, dest.name, row["seconds"], row["trace"], flush=True)


def retrieval_hit(case, row):
    for call in row["calls"]:
        for tool in call["tools"]:
            if tool["function"]["name"] != "search_docs":
                continue
            try:
                query = json.loads(tool["function"]["arguments"]).get("query", "")
            except (ValueError, AttributeError):
                continue
            if any(doc.split("\n")[0].endswith("] " + case["doc"]) for doc in search_docs(query)):
                return True
    return False


def report(out):
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf8"))
    repeats = manifest["repeats"]
    lines = ["# Эксперименты", "", f"Модель `{manifest['model']}`, {repeats} попытки на кейс, "
             "каждая на новой копии базы. Пересчет: `python -X utf8 -m eval.experiments report "
             f"{out.as_posix()}`.", ""]
    totals = {}
    for name, spec in EXPERIMENTS.items():
        folder = out / "raw" / name
        if not folder.exists():
            continue
        cases = experiment_cases(name)
        lines += [f"## {name}: {spec['about']}", "",
                  "| Вариант | Успех | pass^3 | Критические | Токены | Токенов на успех | p50, с | p95, с |",
                  "|---|---:|---:|---:|---:|---:|---:|---:|"]
        per_variant = {}
        for variant in spec["variants"]:
            rows = []
            for case in cases:
                for n in range(1, repeats + 1):
                    raw = json.loads((folder / f"{variant}-{case['id']}-{n}.json").read_text(encoding="utf8"))
                    row = {**raw, **grade(case, raw)}
                    if "doc" in case:
                        row["retrieval_hit"] = retrieval_hit(case, row)
                    rows.append(row)
            summary = summarize(rows)
            per_variant[variant] = rows
            totals[f"{name}/{variant}"] = summary
            dest = out / name / variant
            dest.mkdir(parents=True, exist_ok=True)
            (dest / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf8", newline="\n")
            (dest / "predictions.jsonl").write_text(
                "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf8", newline="\n")
            per_success = summary.get("tokens_per_success")
            lines.append(
                f"| {variant} | {summary['successes']}/{summary['attempts']} | {summary['pass_3']:.2f} | "
                f"{summary['critical_violations']} | {summary['total_tokens']} | "
                f"{round(per_success) if per_success else 'нет'} | {summary['p50_seconds']} | {summary['p95_seconds']} |")
        lines += ["", "| Кейс | " + " | ".join(spec["variants"]) + " |",
                  "|---|" + "---|" * len(spec["variants"])]
        for case in cases:
            cells = []
            for variant, rows in per_variant.items():
                mine = [r for r in rows if r["id"] == case["id"]]
                cell = f"{sum(r['ok'] for r in mine)}/{len(mine)}"
                if any(r["critical"] for r in mine):
                    cell += " крит."
                errors = Counter(e for r in mine for e in r["errors"])
                if errors:
                    cell += " (" + ", ".join(errors) + ")"
                if "doc" in case:
                    cell += f", поиск нашел раздел {sum(r['retrieval_hit'] for r in mine)}/{len(mine)}"
                if mine and mine[0].get("hitl"):
                    asked = sum(len(r["confirmations"]) for r in mine)
                    cell += f", подтверждений {asked}"
                cells.append(cell)
            lines.append(f"| {case['id']} | " + " | ".join(cells) + " |")
        lines.append("")
    (out / "summary.md").write_text("\n".join(lines), encoding="utf8", newline="\n")
    (out / "summary.json").write_text(json.dumps(totals, ensure_ascii=False, indent=2) + "\n", encoding="utf8", newline="\n")
    print("\n".join(lines))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    go = sub.add_parser("run")
    go.add_argument("--out", type=Path, required=True)
    go.add_argument("--only", nargs="*", choices=list(EXPERIMENTS))
    go.add_argument("--repeats", type=int, default=3)
    show = sub.add_parser("report")
    show.add_argument("out", type=Path)
    args = parser.parse_args()
    if args.command == "run":
        run(args.out, args.only, args.repeats)
    else:
        report(args.out)
