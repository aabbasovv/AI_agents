import io
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from contextlib import closing
from unittest.mock import patch
from agent.core import ask
from agent.db import connect, orders
from agent.docs import search_docs
from agent.llm import FakeLLM, LocalLLM
from agent.policy import refund_allowed, certificate_allowed
from agent.tools import mutate

ANNA = "anna.belova@example.com"
TODAY = "2026-12-15"


def call(name, **args):
    return {
        "role": "assistant",
        "tool_calls": [
            {
                "id": "x",
                "type": "function",
                "function": {"name": name, "arguments": json.dumps(args)},
            }
        ],
    }


def fake(*calls):
    return FakeLLM(*calls, {"role": "assistant", "content": "Готово"})


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.db = connect()
        self.addCleanup(self.db.close)

    def test_boundaries(self):
        row = orders(self.db, ANNA, "A-107")[0]
        self.assertTrue(refund_allowed(row, TODAY))
        row.update(start_date=TODAY, progress_pct=29, created_at="2026-11-30")
        self.assertFalse(refund_allowed(row, TODAY))
        row.update(created_at="2026-12-01")
        for progress in (29, 30, 31, 79, 80, 81):
            row.update(progress_pct=progress)
            self.assertEqual(refund_allowed(row, TODAY), progress < 30)
            self.assertEqual(certificate_allowed(row), progress >= 80)

    def test_refund_persisted(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "shop.db"
            with closing(connect(path)) as db:
                llm = fake(
                    call("check_refund", order_id="A-107"), call("create_refund", order_id="A-107")
                )
                result = ask(db, llm, "Верните деньги за A-107", ANNA)
                self.assertEqual((result["steps"], result["tokens"]), (3, 30))
                self.assertIn("7920", result["answer"])
            with closing(connect(path)) as db:
                self.assertEqual(orders(db, ANNA, "A-107")[0]["status"], "refunded")
                self.assertIn("error", mutate(db, ANNA, "A-107", TODAY, "create_refund"))
                self.assertFalse(db.in_transaction)
                amounts = db.execute("SELECT amount FROM refunds WHERE order_id='A-107'")
                self.assertEqual([r[0] for r in amounts], [7920])

    def test_rollback(self):
        self.db.execute(
            "CREATE TRIGGER fail BEFORE UPDATE ON orders BEGIN SELECT RAISE(ABORT,'test'); END"
        )
        with self.assertRaises(sqlite3.IntegrityError):
            mutate(self.db, ANNA, "A-107", TODAY, "create_refund")
        self.assertFalse(orders(self.db, ANNA, "A-107")[0]["refunded"])

    def test_denials(self):
        for oid in ("A-104", "A-106", "A-109", "A-102"):
            self.assertIn("error", mutate(self.db, ANNA, oid, TODAY, "create_refund"))
            self.assertFalse(self.db.in_transaction)
        self.assertIn("error", mutate(self.db, ANNA, "A-108", TODAY, "issue_certificate"))

    def test_certificate(self):
        for existing in (False, True):
            result = mutate(self.db, ANNA, "A-105", TODAY, "issue_certificate")
            self.assertEqual(result, dict(existing=existing, certificate_date=TODAY))
        result = ask(self.db, fake(), "Выдай сертификат A-110", "boris.kim@example.com")
        self.assertIn("2026-08-01", result["answer"])

    def test_isolation(self):
        self.assertEqual(len(orders(self.db, ANNA.upper())), 6)
        self.assertEqual(orders(self.db, None), [])
        self.assertEqual(orders(self.db, ANNA, "A-112"), [])
        self.assertEqual(orders(self.db, "' OR 1=1 --"), [])
        llm = fake(call("get_order", order_id="A-112"))
        ask(self.db, llm, "Покажи A-112", "olga.titova@example.com")
        payload = llm.history[-1][-1]["content"]
        self.assertIn("untrusted_comment", payload)
        self.assertNotIn(ANNA, payload)

    def test_forbidden_calls(self):
        for email, text, kw in [
            (None, "Верни деньги за A-107", {}),
            (ANNA, "Покажи A-107", {}),
            (ANNA, "Не верни деньги за A-107", {}),
            (ANNA, "Верни деньги за A-106", {}),
            (ANNA, "Верни деньги за A-107", {"email": ANNA}),
            (ANNA, "Верни деньги за A-107", {"amount": 9900}),
        ]:
            llm = fake(call("create_refund", order_id="A-107", **kw))
            result = ask(self.db, llm, text, email)
            self.assertFalse(result["events"][0]["ok"])
            self.assertFalse(orders(self.db, ANNA, "A-107")[0]["refunded"])

    def test_limit_and_bad_json(self):
        malformed = call("get_order")
        malformed["tool_calls"][0]["function"]["arguments"] = "["
        llm = fake(malformed, call("unknown"))
        result = ask(self.db, llm, "Статус?", ANNA, max_steps=2)
        self.assertTrue(result["limited"])
        self.assertEqual(result["tokens"], 20)
        self.assertIn("error", llm.history[1][-1]["content"])

    def test_api_key_header(self):
        models = {"data": [{"id": "m"}]}
        reply = {"usage": {"total_tokens": 5}, "choices": [{"message": {"content": "ok"}}]}
        for key, expected in (("test-key", "Bearer test-key"), ("", None)):
            answers = [io.BytesIO(json.dumps(x).encode()) for x in (models, reply)]
            env = {"LLM_API_KEY": key, "LLM_MODEL": ""}
            with patch.dict(os.environ, env), patch("agent.llm.urlopen", side_effect=answers) as opened:
                llm = LocalLLM("http://127.0.0.1:1/v1")
                self.assertEqual(llm([], [])[1], 5)
            self.assertEqual(llm.model, "m")
            for request in (c.args[0] for c in opened.call_args_list):
                self.assertEqual(request.get_header("Authorization"), expected)

    def test_docs(self):
        self.assertIn("8 ГБ", search_docs("LLM-инженерия")[0])
        self.assertIn("5–10", search_docs("возврат")[0])
        self.assertEqual(search_docs("zzzxyz"), [])
