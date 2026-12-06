"""Мышление в Telegram (D69): практика дня, «сам → пауза → вернись», выгрузка головы, проверки гипотез — без модели.

Бот только делегирует сюда (`Bot.on_await`, кнопки `th:…`, /think, /dump, планировщик). Решения — в arvix/thinking.py,
здесь — слова и кнопки. Ответы человека идут в журнал событиями practice_*; обсудить практику можно обычным чатом.
"""

from __future__ import annotations

import re
from typing import Any

from arvix import action_intent, thinking
from arvix.core import ArvixError
from arvix.practices import KINDS, RESULTS, THINKER_BY_ID

PAUSE_TIP = "В паузе — встань, вода, окно или лёгкое дело руками. Без ленты и без новой информации: голова дорабатывает сама."
CYCLE_RE = re.compile(r"^(?:хочу\s+|давай\s+)?(?:сам\s+)?(?:подумать|подумаю)(?:\s+сам)?\s+над\s+(.+)", re.I | re.S)
# Вопрос к Arvix посреди практики — разговор, а не ответ в поле. «Может, через пропорцию?» — ход, его записываем.
ASKS_ARVIX = re.compile(r"\b(?:можно|подскажи|помоги|дай|объясни|скажи|что\s+делать|не\s+понимаю|как\s+(?:решать|начать))\b", re.I)
DUMP_RE = re.compile(r"^(?:выгрузка(?:\s+головы)?|выгрузи(?:ть)?\s+голову|разгрузи(?:ть)?\s+голову)[.!:\s]*(.*)$", re.I | re.S)


def plain(text: str) -> str:
    return re.sub(r"\*\*", "", text or "").strip()


def ask_field(bot: Any, e: dict[str, Any], key: str) -> None:
    f = thinking.field_of(e["kind"], key)
    bot.await_set("practice", id=e["id"], field=key)
    tail = "" if f.required else " Или «—», чтобы пропустить."
    bot.send_rich(f"**{f.label}**" + (f" — {f.hint}" if f.hint else "") + "." + tail)


def pause_buttons(e: dict[str, Any]) -> list[list[tuple[str, str]]]:
    return [[(f"Пауза {m} мин", f"th:p:{e['id']}:{m}") for m in thinking.PAUSES], [("Вернуться без паузы", f"th:back:{e['id']}")]]


def after_answer(bot: Any, e: dict[str, Any]) -> None:
    """Что дальше после ответа: пауза в цикле, следующее поле, проверка в срок или запись в журнал мышления."""
    core = bot.core
    if e["kind"] == "cycle" and e["answers"].get("first") and not e["answers"].get("second") and not e.get("pause_until"):
        bot.await_clear()
        bot.send("Первая мысль записана. Теперь пауза — ты вернёшься к этой же задаче со свежей головой.\n" + PAUSE_TIP,
                 pause_buttons(e))
        return
    nxt = thinking.next_field(e)
    if nxt:
        ask_field(bot, e, nxt)
        return
    bot.await_clear()
    e = thinking.finish_if_ready(core, e["id"], source="telegram")
    if e["kind"] == "hypothesis":
        bot.send(f"Гипотеза записана. {e['answers']['check'][8:10]}.{e['answers']['check'][5:7]} спрошу, сбылось ли. "
                 "Уверенность и итог пойдут в точность прогнозов.")
    elif e["kind"] == "thinker":
        bot.send(f"Опыт пошёл. Через {thinking.THINKER_DAYS} дней спрошу, что вышло.")
    else:
        where = f" · {e['note_path']}" if e.get("note_path") else ""
        bot.send(f"Записал: {KINDS[e['kind']].title}{where}.")


def on_answer(bot: Any, waiting: dict[str, Any], text: str) -> bool:
    """Ответ на поле практики. Вопрос или просьба «просто поговорить» — уже разговор, ждать перестаём."""
    core = bot.core
    if text.strip().casefold().rstrip(".!") in thinking.STOP_WORDS:
        bot.await_clear()
        bot.send("Ок, практика ждёт в приложении («Обучение» → «Мышление»). Вернёшься, когда будет время.")
        return True
    if action_intent.asks_for_conversation(text) or (text.rstrip().endswith("?") and ASKS_ARVIX.search(text)):
        bot.await_clear()
        return False
    try:
        e = thinking.entry(core, waiting.get("id"))
    except ArvixError:
        bot.await_clear()
        return False
    if waiting.get("field") == "result":
        e = thinking.close(core, e["id"], result=text, source="telegram")
        bot.await_clear()
        bot.send("Записал итог опыта" + (f" · {e['note_path']}" if e.get("note_path") else "") + ".")
        return True
    e = thinking.answer(core, e["id"], waiting["field"], text, source="telegram")
    after_answer(bot, e)
    return True


def begin(bot: Any, kind: str, *, prompt: str = "", topic: str = "", thinker: str | None = None,
          answers: dict[str, str] | None = None) -> dict[str, Any]:
    e = thinking.start(bot.core, kind, prompt=prompt, topic=topic, thinker=thinker, answers=answers, source="telegram")
    k = KINDS[kind]
    lead = f"🧠 **{k.title}** · {k.minutes} мин\n{k.lead}"
    if kind == "thinker" and (t := THINKER_BY_ID.get(e.get("thinker") or "")):
        lead += f"\n\n**{t.name}** ({t.years}). {t.episode}\nИсточник: {t.source}. Пример опыта: {t.experiment}."
    elif prompt and prompt not in k.lead:
        lead += f"\n\n{prompt}"
    bot.send_rich(lead)
    after_answer(bot, e)
    return e


def cmd_think(bot: Any, rest: str) -> None:
    rest = rest.strip()
    if not rest:
        bot.send("Над чем думаем? /think и задача: «/think №18 из варианта ФИПИ» или «подумаю сам над …».")
        return
    begin(bot, "cycle", prompt=rest[:700])


def cmd_dump(bot: Any, rest: str) -> None:
    rest = rest.strip()
    if rest:
        e = thinking.start(bot.core, "dump", answers={"dump": rest}, source="telegram")
        after_answer(bot, e)
        return
    begin(bot, "dump")


def offer(bot: Any, items: list[dict[str, Any]], key: str) -> None:
    """Практика дня одним сообщением: дело и (может быть) следующая привычка. Кнопки — под каждым пунктом."""
    core = bot.core
    core.store.kv_set(thinking.OFFER, {"date": core.today().isoformat(), "items": items})
    lines, buttons = ["🧠 **Мышление**"], []
    for n, item in enumerate(items):
        lines.append(item["text"])
        if item["type"] == "practice":
            buttons.append([("✍️ Сделать", f"th:go:{n}"), ("Не сегодня", "th:skip")])
        elif item["type"] == "habit":
            buttons.append([("Беру", f"th:hb:{item['kind']}:active"), ("Позже", f"th:hb:{item['kind']}:later")])
        elif item["kind"] == "hypothesis":
            buttons.append([(RESULTS[r].capitalize(), f"th:r:{item['id']}:{r}") for r in RESULTS])
        else:
            buttons.append([("✍️ Что вышло", f"th:res:{item['id']}")])
    bot.send_rich("\n\n".join(lines), buttons, key=key)


def send_return(bot: Any, e: dict[str, Any], key: str) -> None:
    """Пауза кончилась. Бот уже ждёт другой ответ (разбор, отчёт) — не перехватываем его: возврат — кнопкой."""
    title = e.get("prompt") or e.get("topic") or "задача"
    text = (f"⏱ Пауза кончилась. Вернись к «{title[:200]}».\nТвоя первая мысль: «{e['answers'].get('first', '')[:400]}».\n"
            "**Что теперь видишь иначе?** Свежий ход, ошибка, проверка — одним сообщением.")
    waiting = bot.await_get()
    if waiting and waiting.get("kind") != "practice":
        bot.send_rich(text, [[("Вернуться к задаче", f"th:back:{e['id']}")]], key=key)
        return
    bot.await_set("practice", id=e["id"], field="second")
    bot.send_rich(text, key=key)


def on_button(bot: Any, rest: str) -> None:
    core = bot.core
    op, _, arg = rest.partition(":")
    if op == "go":
        stored = core.store.kv_get(thinking.OFFER) or {}
        items = stored.get("items") or []
        try:
            item = items[int(arg)]
        except (ValueError, IndexError):
            bot.send("Это предложение уже устарело — открой «Обучение» → «Мышление».")
            return
        begin(bot, item["kind"], prompt=plain(item["text"]), topic=item.get("topic") or "", thinker=item.get("thinker"))
    elif op == "skip":
        bot.send("Ок, не сегодня.")
    elif op == "p":
        pid, _, minutes = arg.partition(":")
        e = thinking.pause(core, pid, minutes, source="telegram")
        bot.send(f"Пауза до {e['pause_until'][11:16]}. Напомню вернуться. {PAUSE_TIP}")
    elif op == "back":
        ask_field(bot, thinking.entry(core, arg), "second")
    elif op == "r":
        pid, _, result = arg.partition(":")
        e = thinking.close(core, pid, result=result, source="telegram")
        cal = thinking.calibration_text(thinking.calibration(core))
        bot.send(f"Записал: {RESULTS[e['result']]}." + (f" Прогнозы: {cal}." if cal else ""))
    elif op == "res":
        bot.await_set("practice", id=arg, field="result")
        bot.send("Что вышло за неделю? Одной-двумя строками — и стоит ли оставить приём.")
    elif op == "hb":
        kind, _, status = arg.partition(":")
        thinking.set_habit(core, kind, status, source="telegram")
        k = KINDS[kind]
        bot.send(f"Взял: «{k.title}» — {k.cue}. Напоминать буду по поводу, а не по расписанию." if status == "active"
                 else "Ок, предложу позже.")
    elif op == "mr":
        rid, _, decision = arg.partition(":")
        rule = thinking.decide_rule(core, rid, "active" if decision == "yes" else "rejected", source="telegram")
        bot.send(f"В метод: «{rule['text']}»." if rule["status"] == "active" else "Ок, правило не берём.")
    else:
        bot.send("Кнопка устарела — открой «Обучение» → «Мышление».")


def text_trigger(bot: Any, text: str) -> bool:
    """Словами, без команд (D23): «подумаю сам над …», «выгрузи голову»."""
    if m := CYCLE_RE.match(text.strip()):
        begin(bot, "cycle", prompt=m[1].strip()[:700])
        return True
    if m := DUMP_RE.match(text.strip()):
        cmd_dump(bot, m[1])
        return True
    return False
