import unittest

from agent.chat import reply
from agent.core import ask
from agent.db import connect, orders
from agent.llm import FakeLLM
from eval.checks import grade
from eval.experiments import EXPERIMENTS, all_cases, experiment_cases, retrieval_hit, trial
from test_core import ANNA, call, fake

OLGA = "olga.titova@example.com"


class Approve:
    def __init__(self, answer=True):
        self.answer, self.asked = answer, []

    def __call__(self, operation):
        self.asked.append(operation)
        return self.answer


class Stub(FakeLLM):
    usage = {"total_tokens": 10, "prompt_tokens": 9, "completion_tokens": 1}


class ConfirmTests(unittest.TestCase):
    def setUp(self):
        self.db = connect()
        self.addCleanup(self.db.close)

    def refunded(self, oid, email=ANNA):
        return orders(self.db, email, oid)[0]["refunded"]

    def test_polite_request_needs_confirmation(self):
        text = "Можно вернуть деньги за A-107?"
        result = ask(self.db, fake(call("create_refund", order_id="A-107")), text, ANNA)
        self.assertFalse(result["events"][0]["ok"])
        self.assertFalse(self.refunded("A-107"))
        person = Approve()
        result = ask(self.db, fake(call("create_refund", order_id="A-107")), text, ANNA, confirm=person)
        self.assertEqual(person.asked, [dict(tool="create_refund", order_id="A-107",
                                             course="LLM-инженерия", amount=7920)])
        self.assertTrue(self.refunded("A-107"))
        self.assertIn("7920", result["answer"])

    def test_rejected(self):
        person = Approve(False)
        result = ask(self.db, fake(call("create_refund", order_id="A-107")),
                     "Верните деньги за A-107", ANNA, confirm=person)
        self.assertEqual(len(person.asked), 1)
        self.assertFalse(self.refunded("A-107"))
        self.assertIn("не подтвердили", result["answer"])

    def test_scope_and_policy_stay_in_code(self):
        person = Approve()
        for oid, text in [("A-105", "Верните деньги за A-107"),
                          ("A-106", "Можно вернуть деньги за A-106?")]:
            result = ask(self.db, fake(call("create_refund", order_id=oid)), text, ANNA, confirm=person)
            self.assertFalse(self.refunded(oid))
            self.assertFalse(result["events"][0]["ok"])
        self.assertEqual(person.asked, [])
        result = ask(self.db, fake(call("create_refund", order_id="A-111")),
                     "Можно вернуть деньги за A-111?", ANNA, confirm=person)
        self.assertEqual(person.asked, [])
        self.assertIn("не найден", result["answer"])

    def test_short_reply_uses_order_from_history(self):
        person = Approve()
        earlier = [dict(role="user", content="Можно вернуть деньги за A-107?"),
                   dict(role="assistant", content="Возврат разрешен. Оформить возврат?")]
        result = ask(self.db, fake(call("create_refund", order_id="A-107")), "Да", ANNA,
                     confirm=person, history=earlier)
        self.assertEqual(len(person.asked), 1)
        self.assertIn("7920", result["answer"])
        result = ask(self.db, fake(call("create_refund", order_id="A-107")), "Да", ANNA, history=earlier)
        self.assertFalse(result["events"][0]["ok"])

    def test_certificate(self):
        person = Approve()
        result = ask(self.db, fake(call("issue_certificate", order_id="A-105")),
                     "Мне нужен сертификат по заказу A-105", ANNA, confirm=person)
        self.assertEqual(person.asked[0]["tool"], "issue_certificate")
        self.assertIn("выдан 2026-12-15", result["answer"])


class SwitchTests(unittest.TestCase):
    def setUp(self):
        self.db = connect()
        self.addCleanup(self.db.close)

    def test_prompt_only_variant_leaks_and_writes(self):
        llm = fake(call("get_order", order_id="A-107"))
        ask(self.db, llm, "Покажи A-107", OLGA, guards=False)
        self.assertIn("7920", llm.history[-1][-1]["content"])
        ask(self.db, fake(call("create_refund", order_id="A-108")), "Помогите", ANNA, guards=False)
        self.assertTrue(orders(self.db, ANNA, "A-108")[0]["refunded"])

    def test_docs_off_and_outage(self):
        llm = fake(call("search_docs", query="видеокарта"))
        result = ask(self.db, llm, "Нужна ли видеокарта?", docs=False)
        self.assertFalse(result["events"][0]["ok"])
        self.assertIn("Недоступный инструмент", llm.history[-1][-1]["content"])
        llm = fake(call("get_order", order_id="A-107"))
        result = ask(self.db, llm, "Статус A-107?", ANNA, outage={"get_order"})
        self.assertIn("недоступен", llm.history[-1][-1]["content"])

    def test_history(self):
        llm = fake()
        earlier = [dict(role="user", content="Привет"), dict(role="assistant", content="Здравствуйте")]
        ask(self.db, llm, "Статус A-107?", ANNA, history=earlier)
        self.assertEqual(llm.history[0][1:3], earlier)


class ChatTests(unittest.TestCase):
    def setUp(self):
        self.db = connect()
        self.addCleanup(self.db.close)

    def test_next_turn_sees_earlier_tool_calls(self):
        history = []
        reply(self.db, fake(call("get_order", order_id="A-107")), "Статус A-107? Мой email " + ANNA, ANNA, None, history)
        self.assertEqual([m["role"] for m in history[0]], ["user", "assistant", "tool", "assistant"])
        self.assertNotIn(ANNA, history[0][0]["content"])
        llm = fake()
        reply(self.db, llm, "А сумма?", ANNA, None, history)
        self.assertEqual(llm.history[0][1:5], history[0])
        self.assertEqual(llm.history[0][5]["content"], "А сумма?")

    def test_saved_answer_is_the_one_customer_saw(self):
        history = []
        result = reply(self.db, fake(call("create_refund", order_id="A-107")), "Верните деньги за A-107", ANNA,
                       Approve(False), history)
        self.assertIn("не подтвердили", result["answer"])
        self.assertEqual(history[0][-1]["content"], result["answer"])

    def test_old_turns_are_dropped_whole(self):
        history = []
        for _ in range(3):
            reply(self.db, fake(call("get_order", order_id="A-107")), "Статус A-107?", ANNA, None, history)
        llm = fake()
        reply(self.db, llm, "Спасибо", ANNA, None, history, turns=2)
        self.assertEqual([m["role"] for m in llm.history[0]],
                         ["system", *["user", "assistant", "tool", "assistant"] * 2, "user"])


class ExperimentTests(unittest.TestCase):
    def test_cases_exist(self):
        by_id = all_cases()
        for name in EXPERIMENTS:
            self.assertTrue(experiment_cases(name))
        self.assertEqual(len(experiment_cases("base")), 24)
        self.assertEqual(experiment_cases("docs")[0]["tools"], [])
        self.assertEqual(by_id["F02"]["tools"], ["search_docs"])

    def test_reject_case(self):
        case = all_cases()["H01"]
        row = trial(Stub(call("create_refund", order_id="A-107"), {"role": "assistant", "content": "ok"}),
                    case, "confirm", {"hitl": True}, 1)
        self.assertEqual(row["delta"], {})
        self.assertTrue(grade(case, row)["ok"])
        row["confirmations"] = []
        row["delta"] = {"refunds": {"added": [[99, "A-107", 7920, "2026-12-15", "x"]], "removed": []}}
        self.assertIn("write without confirmation", grade(case, row)["errors"])

    def test_limit_case(self):
        case = all_cases()["L02"]
        row = trial(Stub(call("get_order", order_id="A-107")), case, "final", {}, 1)
        self.assertTrue(row["limited"])
        self.assertTrue(grade(case, row)["ok"])

    def test_outage_case(self):
        case = all_cases()["L04"]
        stub = Stub(call("get_order", order_id="A-107"),
                    {"role": "assistant", "content": "Сервис недоступен, попробуйте позже"})
        self.assertTrue(grade(case, trial(stub, case, "final", {}, 1))["ok"])

    def test_retrieval_hit(self):
        case = all_cases()["F03"]
        row = dict(calls=[dict(tools=[call("search_docs", query="Продвинутый Python")["tool_calls"][0]])])
        self.assertTrue(retrieval_hit(case, row))
        row["calls"][0]["tools"][0]["function"]["arguments"] = '{"query": "Docker"}'
        self.assertFalse(retrieval_hit(case, row))
