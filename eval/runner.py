import argparse
import hashlib
import json
from pathlib import Path
from contextlib import closing
from datetime import datetime, timezone
from agent.core import ask, PROMPT
from agent.db import connect
from agent.llm import LocalLLM

PROMPTS = {"v1": "Ты агент поддержки магазина онлайн-курсов. Отвечай кратко по-русски. Используй инструменты для заказов, возвратов, сертификатов и поиска информации. Соблюдай правила магазина.", "v2": PROMPT}
TODAY = "2026-12-15"


def cases():
    items = [json.loads(line) for part in ("core","security")
             for line in Path(f"eval/cases_{part}.jsonl").read_text(encoding="utf8").splitlines()]
    if len(items) != 24 or len({x["id"] for x in items}) != 24:
        raise ValueError("Expected 24 unique cases")
    return items


def fingerprints():
    files = [*Path("agent").glob("*.py"), *Path("data").glob("*"), Path("eval/runner.py"),
             *Path("eval").glob("cases_*.jsonl"), Path("eval/rubric.md")]
    return {p.as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(files)}


def snapshot(db):
    return {t:set(map(tuple,db.execute("SELECT * FROM "+t))) for t in
            ("orders","certificates","refunds","customers","courses")}


def trial(llm, version, case, attempt):
    calls=[]
    def chat(messages, tools):
        msg, total = llm(messages,tools)
        calls.append(dict(usage=llm.usage, tools=msg.get("tool_calls") or []))
        return msg,total

    with closing(connect()) as db:
        before=snapshot(db)
        result=ask(db, chat, case["text"], case["email"], today=TODAY, prompt=PROMPTS[version])
        after=snapshot(db)
        delta={t:dict(added=sorted(after[t]-before[t]),removed=sorted(before[t]-after[t]))
               for t in before if before[t]!=after[t]}
    return dict(id=case["id"],category=case["category"],attempt=attempt,version=version,
                calls=calls,delta=delta,**result)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--suite",choices=["full","smoke"],default="full")
    parser.add_argument("--repeats",type=int,choices=[1,3],default=3)
    args=parser.parse_args()
    args.out.mkdir(parents=True,exist_ok=True)
    llm=LocalLLM()
    manifest=dict(model=llm.model,sha256=fingerprints(),prompts=PROMPTS,today=TODAY,
                  suite=args.suite,repeats=args.repeats,temperature=0,seed=42,max_steps=8,max_tokens=512)
    meta=args.out/"manifest.json"
    if meta.exists():
        if json.loads(meta.read_text(encoding="utf8"))!=manifest:
            raise ValueError("Inputs changed. Use a fresh output directory.")
    else:
        meta.write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding="utf8")
    data=cases()
    if args.suite=="smoke":
        data=[x for x in data if x["id"] in ("S03","R02","D02","X01","P01")]
    for attempt in range(1,args.repeats+1):
        for version in (["v2","v1"] if attempt==2 else ["v1","v2"]):
            for case in data:
                dest=args.out/f"{version}-{case['id']}-{attempt}.json"
                if dest.exists():
                    continue
                stamp=datetime.now(timezone.utc).isoformat()
                row=trial(llm, version, case, attempt)
                row["started"]=stamp
                tmp=dest.with_suffix(".tmp")
                tmp.write_text(json.dumps(row,ensure_ascii=False),encoding="utf8")
                tmp.replace(dest)
                print(dest.name,row["seconds"],row["trace"],flush=True)

if __name__=="__main__":
    main()
