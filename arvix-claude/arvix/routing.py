"""Conservative, deterministic model routing. Context is never classified as user intent."""

import re

SIMPLE = re.compile(r"(?:привет|приветик|здравствуй(?:те)?|доброе утро|добрый (?:день|вечер)|"
                    r"спокойной ночи|я проснул(?:ся|ась)|проснул(?:ся|ась)|спасибо|благодарю)[.! ,🙂👋☀️]*", re.I)
DEEP = re.compile(r"план|цел[ьи]|расписан|продум|стратег|логик|докаж|разбер|объясн|почему|сравн|реши|привыч|трениров", re.I)


def route(message: str | None, *, role: str = "voice", image: bool = False) -> tuple[str, str]:
    """Only a whole, unambiguous greeting uses the small model; unknown jobs use the strong one."""
    if role == "analyst":
        return "analyst", "high"
    if image or role == "learning":
        return "learning", "high"
    if message and SIMPLE.fullmatch(message.strip()):
        return "fast", "low"
    if message and (len(message) > 400 or DEEP.search(message)):
        return "voice", "high"
    return "voice", "medium"
