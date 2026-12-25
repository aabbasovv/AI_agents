import argparse
from contextlib import closing

from .core import EMAIL, ask
from .db import connect
from .llm import LocalLLM

OPERATIONS = {"create_refund": "Оформить возврат", "issue_certificate": "Выдать сертификат"}


def confirm(operation):
    question = (f"{OPERATIONS[operation['tool']]} по {operation['order_id']} "
                f"({operation['course']}, {operation['amount']} ₽)? [да/нет] ")
    return input(question).strip().lower() in {"y", "д", "да", "yes"}


def reply(db, llm, text, email, confirm, history, turns=6):
    log = []
    recent = [message for turn in history[-turns:] for message in turn]
    result = ask(db, llm, text, email, confirm=confirm, history=recent, log=log)
    history.append([*log, dict(role="assistant", content=result["answer"])])
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--email")
    parser.add_argument("--db", default=":memory:")
    parser.add_argument("--turns", type=int, default=6, help="сколько последних вопросов с ответами помнить")
    args = parser.parse_args()
    email, history, llm = args.email, [], LocalLLM()
    print("Для выхода отправьте пустую строку.")
    with closing(connect(args.db)) as db:
        while text := input("> ").strip():
            if not email:
                found = set(EMAIL.findall(text.lower()))
                email = found.pop() if len(found) == 1 else None
            try:
                result = reply(db, llm, text, email, confirm, history, args.turns)
            except ValueError as error:
                print(error)
                continue
            print(result["answer"])
            print(f"   [{result['steps']} шаг., {result['tokens']} ток., {result['seconds']} с, "
                  f"инструменты: {', '.join(result['trace']) or 'нет'}]")


if __name__ == "__main__":
    main()
