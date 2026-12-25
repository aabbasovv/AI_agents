import json
import time


def run(chat, dispatch, messages, tools, max_steps=8):
    if max_steps < 1:
        raise ValueError("max_steps must be positive")
    total_tokens = 0
    trace = []
    start = time.monotonic()
    limited = False
    answer = None

    for step in range(1, max_steps + 1):
        msg, tokens = chat(messages, tools)
        total_tokens += tokens
        messages.append(msg)

        tool_calls = msg.get("tool_calls")
        if not tool_calls:
            answer = msg.get("content") or "Не удалось получить ответ."
            break

        for tc in tool_calls:
            fn_name = tc["function"]["name"]
            trace.append(fn_name)
            tc_id = tc["id"]
            try:
                args = json.loads(tc["function"]["arguments"])
                if not isinstance(args, dict):
                    raise ValueError("arguments must be a JSON object")
                result = dispatch(fn_name, args)
                content = json.dumps(result, ensure_ascii=False)
            except ValueError as exc:
                content = json.dumps({"error": str(exc)}, ensure_ascii=False)
            messages.append({
                "role": "tool",
                "tool_call_id": tc_id,
                "content": content,
            })
    else:
        limited = True
        answer = (
            "Извините, я исчерпал все допустимые шаги и не смог завершить запрос. "
            "Попробуйте переформулировать вопрос или разбить его на более простые части."
        )

    return {
        "answer": answer,
        "steps": step,
        "tokens": total_tokens,
        "trace": trace,
        "limited": limited,
        "seconds": round(time.monotonic() - start, 3),
    }
