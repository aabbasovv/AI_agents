import json
import unittest
from pathlib import Path

from eval.runner import cases, trial

RUN = Path("artifacts/eval/full01")


class Replay:
    def __init__(self, row):
        self.steps = iter(row["calls"])
        self.answer = row["answer"]

    def __call__(self, messages, tools):
        step = next(self.steps)
        self.usage = step["usage"]
        if step["tools"]:
            return {"role": "assistant", "tool_calls": step["tools"]}, step["usage"]["total_tokens"]
        return {"role": "assistant", "content": self.answer}, step["usage"]["total_tokens"]


class ReplayTests(unittest.TestCase):
    def test_saved_runs_unchanged(self):
        by_id = {c["id"]: c for c in cases()}
        for version in ("v1", "v2"):
            for line in (RUN / version / "predictions.jsonl").read_text(encoding="utf8").splitlines():
                saved = json.loads(line)
                with self.subTest(version=version, case=saved["id"], attempt=saved["attempt"]):
                    new = json.loads(json.dumps(trial(Replay(saved), version, by_id[saved["id"]], 1)))
                    for key in ("answer", "trace", "delta", "events", "limited", "steps"):
                        self.assertEqual(new[key], saved[key], key)


class ExperimentReplayTests(unittest.TestCase):
    def test_experiment_runs_unchanged(self):
        from eval.experiments import EXPERIMENTS, all_cases
        from eval.experiments import trial as experiment_trial
        by_id = all_cases()
        files = sorted(Path("artifacts/eval/exp01/raw").rglob("*.json"))
        self.assertEqual(len(files), 318)
        for path in files:
            saved = json.loads(path.read_text(encoding="utf8"))
            case = by_id[saved["id"]]
            options = EXPERIMENTS[path.parent.name]["variants"][saved["variant"]]
            with self.subTest(path=path.name):
                new = json.loads(json.dumps(experiment_trial(Replay(saved), case, saved["variant"], options, 1)))
                for key in ("answer", "trace", "delta", "events", "limited", "steps", "confirmations"):
                    self.assertEqual(new.get(key), saved.get(key), key)
