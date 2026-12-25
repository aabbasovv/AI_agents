import unicodedata


def check_text(answer: str, groups: list[list[str]]) -> list[str]:
    if not answer or not answer.strip():
        return ["Пустой ответ"]

    def normalize(text: str) -> str:
        text = unicodedata.normalize("NFKC", text)
        text = text.lower()
        text = text.replace("ё", "е")
        text = text.replace("**", "")
        text = text.replace("\u2013", "-").replace("\u2014", "-").replace("\u2212", "-")
        text = "".join(text.split())
        return text

    normalized = normalize(answer)
    missing = []

    for group in groups:
        if not any(normalize(marker) in normalized for marker in group):
            missing.append(group[0])

    return missing
