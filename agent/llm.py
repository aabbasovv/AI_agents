import json
import os
from urllib.request import Request, urlopen


class LocalLLM:
    def __init__(self, url=None, model=None, timeout=60):
        self.url = (url or os.getenv("LLM_BASE_URL", "http://127.0.0.1:8080/v1")).rstrip("/")
        self.timeout = timeout
        self.headers = {"Content-Type": "application/json"}
        if key := os.getenv("LLM_API_KEY"):
            self.headers["Authorization"] = f"Bearer {key}"
        self.model = model or os.getenv("LLM_MODEL")
        if not self.model:
            with urlopen(Request(self.url + "/models", headers=self.headers), timeout=timeout) as response:
                self.model = json.load(response)["data"][0]["id"]

    def __call__(self, messages, tools):
        body = dict(model=self.model, messages=messages, tools=tools, temperature=0,
                    seed=42, max_tokens=512, chat_template_kwargs={"enable_thinking": False})
        req = Request(self.url + "/chat/completions", json.dumps(body).encode(), self.headers)
        with urlopen(req, timeout=self.timeout) as response:
            result = json.load(response)
        self.usage = result["usage"]
        return result["choices"][0]["message"], self.usage["total_tokens"]


class FakeLLM:
    def __init__(self, *responses):
        self.responses = iter(responses)
        self.history = []

    def __call__(self, messages, tools):
        self.history.append(list(messages))
        return next(self.responses), 10
