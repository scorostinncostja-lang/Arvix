"""Сборка промпта из слоёв (04-AI-LAYER §1): конституция → few-shot → тон → контекст.

Статичное (конституция, примеры, канал, обращение, тон) — системный промпт: он одинаков
от сообщения к сообщению в одном режиме, и провайдер берёт его из кэша. Динамичное
(контекст, история, находки кода) — в запросе вместе с сообщением (voice_prompt).
Тон-блок выбирает Burnout Guard, а не модель. В 🟥 и при выключенном менторе
жёсткие тон-блоки, жёсткие примеры и правило «отказ с цифрой» физически не
попадают в текст (правило №5 CLAUDE.md, проверяется tests/test_prompt_safety.py).
"""

from __future__ import annotations

import json
from functools import cache
from typing import Any

from arvix.config import PACKAGE_DIR
from arvix.context import build_context

CONSTITUTION_DIR = PACKAGE_DIR / "constitution"
SECTIONS = ("identity", "mission", "voice", "depth", "partner", "navigator", "mentor_mind", "autonomy_rule", "thinking",
            "decision_rule", "critical", "honesty", "boundaries", "safety_override")
# Разделы, которые выпадают в мягком режиме: цена «в цифрах», разбор чужих ошибок, мнение о пропусках (D59), план работы
# по инструментам (D62) и привычки мышления (D69) в 🟥 неуместны — там одна маленькая вещь, а не шаги и практики.
# Учитель (autonomy_rule) остаётся: объяснить по просьбе можно и в мягкий день.
GENTLE_SKIP = frozenset({"decision_rule", "critical", "mentor_mind", "navigator", "thinking"})
TONE_FILES = {"normal": "tone_norm", "pressure": "tone_pressure", "yellow": "tone_yellow", "red": "tone_red"}
HARSH_TONES = ("tone_norm", "tone_pressure", "tone_yellow")
EMERGENCY = "112"


@cache
def read_block(name: str) -> str:
    return (CONSTITUTION_DIR / f"{name}.md").read_text(encoding="utf-8").strip()


@cache
def _examples() -> list[dict[str, Any]]:
    return json.loads((CONSTITUTION_DIR / "fewshot.json").read_text(encoding="utf-8"))


def is_gentle(mode: str, mentor_enabled: bool) -> bool:
    return mode == "red" or not mentor_enabled


def address_block(profile: dict[str, Any]) -> str:
    name = profile.get("name") or "пока неизвестно"
    form = {"m": "мужской род («ты сделал»)", "f": "женский род («ты сделала»)"}.get(profile.get("address", ""))
    form_line = f"Грамматический род: {form}." if form else "Род неизвестен: избегай глаголов прошедшего времени с родом, пока не узнаешь."
    return f"<address>\nОбращайся на «ты». Имя: {name}.\n{form_line}\n</address>"


def constitution(profile: dict[str, Any], *, gentle: bool, sections: tuple[str, ...] = SECTIONS) -> str:
    support = profile.get("support_person")
    parts = []
    for section in sections:
        if gentle and section in GENTLE_SKIP:
            continue
        text = read_block(section)
        text = text.replace("{support}", f" (например: {support})" if support else "").replace("{emergency}", EMERGENCY)
        parts.append(text)
    return "\n\n".join(parts)


def tone_block(mode: str, mentor_enabled: bool) -> str:
    return read_block(TONE_FILES["red" if is_gentle(mode, mentor_enabled) else mode])


def fewshot(*, gentle: bool, only: str = "all") -> str:
    """only: all | soft | harsh. В мягком режиме жёсткие примеры не выдаются никогда."""
    picked = []
    for example in _examples():
        if example["harsh"] and (gentle or only == "soft"):
            continue
        if not example["harsh"] and only == "harsh":
            continue
        picked.append(example)
    if not picked:
        return ""
    body = "\n\n".join(
        f"# {e['situation']}\nКОНТЕКСТ: {e['context']}\nЧЕЛОВЕК: {e['user']}\nАРВИКС: {e['arvix']}"
        + (f"\nДЕЙСТВИЯ: {e['actions']}" if e.get("actions") else "")
        for e in picked
    )
    return f"<examples>\nТак звучит Arvix. Подражай голосу, а не словам.\n\n{body}\n</examples>"


def voice_prompt(core: Any, *, channel: str = "telegram", message: str = "", history: list[str] | None = None,
                 extra: str = "", fresh_audit: bool = True) -> tuple[str, str]:
    """Промпт L1 для головы (один вызов claude -p на сообщение) — парой (system, запрос).

    system — только статичное: в одном режиме он байт в байт тот же, и провайдер берёт его
    из кэша, а не читает заново (быстрее первый токен, D40). Запрос — контекст, история,
    находки кода и само сообщение в <message>. Правило №5 действует на обе части: в мягком
    режиме и тон, и контекст — мягкие."""
    st = core.state
    gentle = is_gentle(st.mode, st.mentor_enabled)
    static = [
        constitution(st.profile, gentle=gentle),
        fewshot(gentle=gentle),
        read_block(f"channel_{channel}"),
        address_block(st.profile),
        tone_block(st.mode, st.mentor_enabled),
    ]
    dynamic = ["<context>\n" + build_context(core, message=message, gentle=gentle, fresh_audit=fresh_audit) + "\n</context>"]
    if history:
        dynamic.append("<history>\n" + "\n".join(history) + "\n</history>")
    if extra:
        dynamic.append(extra)
    dynamic.append("<message>\n" + message + "\n</message>")
    return "\n\n".join(p for p in static if p), "\n\n".join(p for p in dynamic if p)


def system_prompt(core: Any, *, channel: str = "telegram", message: str = "", history: list[str] | None = None, extra: str = "") -> str:
    """Весь промпт L1 одним текстом — для CLI, разбора и проверок правила №5."""
    return "\n\n".join(voice_prompt(core, channel=channel, message=message, history=history, extra=extra, fresh_audit=False))


def hook_context(core: Any) -> str:
    """Динамическая часть для Claude Code (SessionStart-хук): тон по режиму,
    правило решений и жёсткие примеры — только вне мягкого режима."""
    st = core.state
    gentle = is_gentle(st.mode, st.mentor_enabled)
    parts = [
        "Состояние Arvix на начало сессии. Тон-блок выбран Burnout Guard — следуй ему.",
        address_block(st.profile),
        tone_block(st.mode, st.mentor_enabled),
    ]
    if not gentle:
        parts += [constitution(st.profile, gentle=False, sections=("decision_rule", "critical", "navigator", "mentor_mind")), fewshot(gentle=False, only="harsh")]
    parts.append("<context>\n" + build_context(core, gentle=gentle) + "\n</context>")
    if not gentle:
        parts.append(first_session_block(core))
    return "\n\n".join(p for p in parts if p)


def first_session_block(core: Any) -> str:
    """Первая встреча: знакомство не начато и распорядка нет — Arvix сам начинает
    интервью, а не ждёт команды. Когда есть хоть что-то, блок не выдаётся."""
    st = core.state
    status = core.interview_status()
    if status["answered"] or st.interview_skipped or st.templates:
        return ""
    return (
        "<first_session>\nЭто первая встреча: знакомство не начато, распорядка нет. Не жди команды.\n"
        "Представься одной строкой и начни знакомство по скиллу onboarding: сначала прочитай хранилище "
        "(notes action=overview и заметки о человеке), потом блок «Ядро» — по 3–4 вопроса за сообщение.\n"
        "Что уже написано в заметках, не спрашивай заново — подтверди.\n</first_session>"
    )


STYLE_TOOLS = """<tools_rule>
Ты работаешь через MCP-инструменты сервера arvix. Долг, режим и нагрузку решает код —
ты их только читаешь из инструментов и никогда не вычисляешь и не выдумываешь сам.
Очков, здоровья, уровней и серий у Arvix нет — не упоминай их.
В начале разговора и после любых изменений смотри состояние инструментом context.
Отчёт о задаче → task (complete/fail), сон → log, факт о человеке → profile (remember),
просьба изменить план → сначала check_request, потом решение на цифрах.
Obsidian: работаешь в структуре хранилища (notes action=overview — карта, action=paths — места для целей,
роадмапов, конспектов). Свои новые заметки создаёшь, чужие только дополняешь (append или свой блок);
перезапись чужой заметки — только по явному «да, перезапиши» (force). Удалять нельзя.
Признаки настоящей беды (мысли о смерти, самоповреждение, насилие, полное отчаяние) → mode с action
safety_flag level=high и человеческий ответ без задач. Ответ «кому написать, если станет плохо»,
«бывает тяжело» или усталость — не беда: это profile (remember), safety_flag не трогай.
Включить ментора обратно может только сам человек командой — ты этого не делаешь.
</tools_rule>"""


def render_output_style() -> str:
    """output-styles/arvix.md собирается из тех же файлов конституции, что и
    промпт Telegram, — один источник правды. Тон-блоков и жёстких примеров здесь
    нет: их подставляет хук по текущему режиму."""
    sections = tuple(s for s in SECTIONS if s not in GENTLE_SKIP)
    body = "\n\n".join([constitution({}, gentle=True, sections=sections), STYLE_TOOLS, fewshot(gentle=True)])
    header = (
        "---\n"
        "name: Arvix\n"
        "description: Arvix — личный ментор. План, отчёты, разбор, учитель, который учит думать самому. Голос, а не ассистент.\n"
        "keep-coding-instructions: false\n"
        "---\n\n"
        "<!-- Файл генерируется: python3 scripts/build_assets.py. Правь arvix/constitution/*. -->\n\n"
    )
    return header + body + "\n"


def render_claude_ai_instructions() -> str:
    """Инструкции для проекта на claude.ai — без доступа к базе и хранилищу. Цены в цифрах
    там нет (нет журнала), а проверять цели и планы человека нужно и без журнала."""
    sections = tuple(s for s in SECTIONS if s != "decision_rule")
    note = (
        "<stateless>\nЗдесь у тебя нет доступа к журналу событий, задачам и Obsidian: они живут на ноутбуке.\n"
        "Не выдумывай цифры состояния. Если человек хочет отметить задачу, сон или трату — "
        "скажи сделать это в Telegram-боте или в Claude Code.\nМетодика, голос и правила учителя — те же.\n</stateless>"
    )
    return "\n\n".join([constitution({}, gentle=True, sections=sections), read_block("tone_norm"), note, fewshot(gentle=False)]) + "\n"
