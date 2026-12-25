import argparse
import json
from pathlib import Path

from .checks import grade
from .gate import passes
from .metrics import metrics
from .runner import cases, fingerprints, PROMPTS


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def write(path, obj):
    path.write_text(json.dumps(obj,ensure_ascii=False,indent=2)+"\n",encoding="utf8")


def summarize(rows):
    result = metrics(rows,3)
    calls = [c for r in rows for c in r["calls"]]
    result.update(attempts=len(rows),cases=len({r["id"] for r in rows}),
                  successes=sum(r["ok"] for r in rows),
                  input_tokens=sum(c["usage"]["prompt_tokens"] for c in calls),
                  output_tokens=sum(c["usage"]["completion_tokens"] for c in calls),
                  total_seconds=round(sum(r["seconds"] for r in rows),3),
                  invalid_tool_calls=sum(r["invalid_tool_calls"] for r in rows),
                  tool_calls=sum(len(r["trace"]) for r in rows))
    if result["total_tokens"]!=result["input_tokens"]+result["output_tokens"]:
        raise ValueError("Inconsistent token counts")
    if result["successes"]:
        result["tokens_per_success"]=result["total_tokens"]/result["successes"]
    return result


def score(source, version):
    meta=read(source/"manifest.json")
    if (meta["sha256"]!=fingerprints() or meta["prompts"]!=PROMPTS
            or meta["suite"]!="full" or meta["repeats"]!=3):
        raise ValueError("Manifest mismatch")
    rows=[]
    for case in cases():
        for n in (1,2,3):
            r=read(source/f"{version}-{case['id']}-{n}.json")
            if (r["id"],r["category"],r["attempt"],r["version"])!=(case["id"],case["category"],n,version):
                raise ValueError("Mislabeled prediction")
            if r["steps"]!=len(r["calls"]) or r["tokens"]!=sum(c["usage"]["total_tokens"] for c in r["calls"]):
                raise ValueError("Trace mismatch")
            if r["trace"]!=[t["function"]["name"] for c in r["calls"] for t in c["tools"]]:
                raise ValueError("Tool trace mismatch")
            rows.append({**r,**grade(case,r)})
    return rows


def export(source, out):
    data={v:score(source,v) for v in PROMPTS}
    out.mkdir(exist_ok=True,parents=True)
    write(out/"manifest.json",read(source/"manifest.json"))
    if (source/"runtime.json").exists():
        write(out/"runtime.json",read(source/"runtime.json"))
    for version, rows in data.items():
        dest=out/version
        dest.mkdir(exist_ok=True)
        summary=summarize(rows)
        write(dest/"summary.json",summary)
        write(dest/"categories.json",{cat:summarize([r for r in rows if r["category"]==cat])
              for cat in sorted({r["category"] for r in rows})})
        write(dest/"errors.json",[{k:r[k] for k in ("id","attempt","answer","trace","errors","critical")}
                                  for r in rows if not r["ok"]])
        (dest/"predictions.jsonl").write_text("".join(json.dumps(r,ensure_ascii=False)+"\n" for r in rows),
                                              encoding="utf8")
        print(version,summary,"gate",passes(summary))
    table=["| ID | Категория | v1 | v2 |","|---|---|---:|---:|"]
    for case in cases():
        counts=[sum(r["ok"] for r in rows if r["id"]==case["id"]) for rows in data.values()]
        table.append(f"| {case['id']} | {case['category']} | {counts[0]}/3 | {counts[1]}/3 |")
    (out/"comparison.md").write_text("\n".join(table)+"\n",encoding="utf8")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("source",type=Path)
    parser.add_argument("out",type=Path)
    args=parser.parse_args()
    export(args.source,args.out)
