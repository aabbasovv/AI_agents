import argparse
import json
from contextlib import closing
from .core import ask
from .db import connect
from .llm import LocalLLM

parser = argparse.ArgumentParser()
parser.add_argument("message")
parser.add_argument("--email")
parser.add_argument("--db", default=":memory:")
args = parser.parse_args()
with closing(connect(args.db)) as db:
    print(json.dumps(ask(db, LocalLLM(), args.message, args.email), ensure_ascii=False, indent=2))
