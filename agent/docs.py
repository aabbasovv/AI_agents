import re
from pathlib import Path

_DATA = Path(__file__).resolve().parents[1] / "data"
_SPLIT = re.compile(r"^## ", re.MULTILINE)
_TOKEN = re.compile(r"[а-яёa-z0-9]+", re.IGNORECASE)


def _prefixes(tokens: list[str], n: int = 4) -> set[str]:
    return {t.casefold()[:n] for t in tokens if len(t) >= n or t.lower() in {"sql", "git", "llm"}}


def _parse(path: Path) -> list[tuple[str, str, set[str]]]:
    if not path.exists():
        return []
    text = path.read_text(encoding="utf-8")
    parts = _SPLIT.split(text)
    sections: list[tuple[str, str, set[str]]] = []
    for part in parts[1:]:
        lines = part.split("\n", 1)
        title = lines[0].strip()
        body = lines[1] if len(lines) > 1 else ""
        tokens = _TOKEN.findall(title + " " + body)
        sections.append((title, body, _prefixes(tokens)))
    return sections


def search_docs(query: str) -> list[str]:
    q_tokens = _TOKEN.findall(query)
    q_prefixes = _prefixes(q_tokens)
    if not q_prefixes:
        return []
    scored: list[tuple[float, str]] = []
    for fname in ("rules.md", "courses.md"):
        for title, body, sec_prefixes in _parse(_DATA / fname):
            overlap = len(q_prefixes & sec_prefixes)
            if overlap == 0:
                continue
            title_tokens = _TOKEN.findall(title)
            title_prefixes = _prefixes(title_tokens)
            title_bonus = len(q_prefixes & title_prefixes) * 2.0
            score = overlap + title_bonus
            scored.append((score, f"[{fname}] {title}\n{body.strip()}"))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [s for _, s in scored[:2]]
