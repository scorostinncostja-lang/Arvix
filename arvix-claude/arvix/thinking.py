"""Мышление (D69): практики самостоятельного мышления, программа привычек, «сам → пауза → вернись» и перерывы.

Всё, что можно посчитать, считает код: какую практику предложить сегодня, держится ли привычка, когда напомнить
вернуться, насколько точны прогнозы человека. Модель здесь не судит: обсуждение практики — обычный чат (L1), а голова
видит практики строками МЫШЛЕНИЕ, МОЙ МЕТОД и МЫСЛИТЕЛЬ НЕДЕЛИ в контексте.

Против псевдопродуктивности (00-VISION §6): практика — 2–25 минут и не вместо работы на цель; Arvix предлагает
одно дело в день и только по поводу из журнала (была учёба — «где ещё?»); новая привычка — когда прошлая держится;
ни очков, ни уровней, ни серий (D41) — факты «4 из 7 дней».

Состояние — свёртка событий practice_*, habit_set, method_rule (state.py). Перерыв после фокуса — транспорт в kv
`break`, как и сам таймер: это предложение, а не факт журнала.
"""

from __future__ import annotations

import logging
import re
from datetime import date, datetime, timedelta
from secrets import token_hex
from typing import Any

from arvix import learning_focus
from arvix.core import ArvixError
from arvix.practices import CHECKED, KINDS, PROGRAM, RESULTS, THINKER_BY_ID, THINKERS, Kind, filled

log = logging.getLogger("arvix.thinking")

BREAK = "break"
OFFER = "thinking_offer"
TRIED = "thinking_tried"
PAUSES = (5, 10, 20)
RETURN_WINDOW = timedelta(minutes=45)  # позже «вернись» уже не помогает: он ушёл в другое
BREAK_WINDOW = timedelta(minutes=30)
THINKER_DAYS = 7
OFFER_AGAIN_DAYS = 7  # «позже» на привычку — не предлагать неделю
MAX_OPEN = 12
SKIP_WORDS = {"-", "—", "нет", "пропусти", "пропустить", "дальше", "не знаю"}
STOP_WORDS = {"стоп", "отмена", "потом", "позже", "не сейчас"}
DEFAULT_PATHS = {"thinking": "03_Resources/Мышление", "method": "05_System/Мой метод.md"}


# --- чтение ---------------------------------------------------------------------------------------

def kind_of(key: Any) -> Kind:
    kind = KINDS.get(str(key or ""))
    if kind is None:
        raise ArvixError("Нет такой практики")
    return kind


def entry(core: Any, pid: Any) -> dict[str, Any]:
    found = core.state.thinking.get(str(pid or ""))
    if not found:
        raise ArvixError("Практика не найдена — открой её заново")
    return found


def is_open(e: dict[str, Any]) -> bool:
    return not e.get("closed_day")


def next_field(e: dict[str, Any]) -> str | None:
    """Первое незаполненное поле по порядку. Необязательные — тоже: их можно пропустить словом «—»."""
    skipped = set(e.get("skipped") or ())
    for f in KINDS[e["kind"]].fields:
        if not str(e["answers"].get(f.key) or "").strip() and f.key not in skipped:
            return f.key
    return None


def field_of(kind: str, key: str) -> Any:
    for f in KINDS[kind].fields:
        if f.key == key:
            return f
    raise ArvixError("Нет такого поля у практики")


def habit_status(core: Any, kind: str) -> dict[str, Any]:
    return core.state.habits.get(kind) or {}


def active_habits(core: Any) -> list[str]:
    return [k for k in PROGRAM if habit_status(core, k).get("status") == "active"]


def days_done(core: Any, kind: str, today: date, window: int = 7) -> int:
    since = (today - timedelta(days=window - 1)).isoformat()
    return len({e["filled_day"] for e in core.state.thinking.values()
                if e["kind"] == kind and e.get("filled_day") and since <= e["filled_day"] <= today.isoformat()})


def done_today(core: Any, kind: str, today: date) -> bool:
    return any(e["kind"] == kind and e.get("filled_day") == today.isoformat() for e in core.state.thinking.values())


def holds(core: Any, kind: str, today: date) -> bool:
    """Привычка держится: идёт ≥ 7 дней и за последние 7 сделана в нужное число дней."""
    status = habit_status(core, kind)
    if status.get("status") != "active":
        return False
    since = date.fromisoformat(status["since"])
    return (today - since).days >= 6 and days_done(core, kind, today) >= KINDS[kind].target


def habits_view(core: Any, today: date) -> list[dict[str, Any]]:
    out = []
    for key in PROGRAM:
        kind, status = KINDS[key], habit_status(core, key).get("status")
        out.append({"key": key, "title": kind.title, "cue": kind.cue, "target": kind.target,
                    "days": days_done(core, key, today), "active": status == "active",
                    "holds": holds(core, key, today), "since": habit_status(core, key).get("since")})
    return out


def habit_offer(core: Any, today: date) -> dict[str, Any] | None:
    """Следующая привычка — когда все взятые держатся (одна за раз, без фанатизма)."""
    active = active_habits(core)
    if any(not holds(core, k, today) for k in active):
        return None
    for key in PROGRAM:
        status = habit_status(core, key)
        if status.get("status") == "active":
            continue
        if status.get("status") == "later" and (today - date.fromisoformat(status["since"])).days < OFFER_AGAIN_DAYS:
            return None  # отказался недавно — не давить и не перескакивать на следующую
        kind = KINDS[key]
        lead = (f"Привычки держатся ({', '.join(KINDS[k].title for k in active)}). " if active else "")
        return {"type": "habit", "kind": key,
                "text": f"{lead}Следующая привычка — **«{kind.title}»**: {kind.cue}, {kind.minutes} мин. {kind.why} Берёшь?"}
    return None


def thinker_of_week(today: date) -> Any:
    week = today.isocalendar()
    return THINKERS[(week.year * 53 + week.week) % len(THINKERS)]


def due_checks(core: Any, today: date) -> list[dict[str, Any]]:
    """Гипотезы, чей срок проверки пришёл, и опыты мыслителя старше недели."""
    out = []
    for e in core.state.thinking.values():
        if not is_open(e) or e["kind"] not in CHECKED or not e.get("filled_day"):
            continue
        when = e["answers"].get("check") if e["kind"] == "hypothesis" else \
            (date.fromisoformat(e["filled_day"]) + timedelta(days=THINKER_DAYS)).isoformat()
        if when and when <= today.isoformat():
            out.append({**e, "due": when})
    return sorted(out, key=lambda e: e["due"])


def returns_due(core: Any, now: datetime) -> list[dict[str, Any]]:
    """«Сам → пауза → вернись»: пауза кончилась, второго хода ещё нет."""
    out = []
    for e in core.state.thinking.values():
        if e["kind"] != "cycle" or not is_open(e) or not e.get("pause_until") or e["answers"].get("second"):
            continue
        until = datetime.fromisoformat(e["pause_until"])
        if until <= now < until + RETURN_WINDOW:
            out.append(e)
    return out


def calibration(core: Any) -> dict[str, Any] | None:
    """Точность прогнозов: сколько сбылось при какой уверенности (Brier — средний квадрат ошибки, 0 — идеал)."""
    pairs = []
    for e in core.state.thinking.values():
        if e["kind"] == "hypothesis" and e.get("result") in ("yes", "no"):
            try:
                pairs.append((int(e["answers"]["confidence"]) / 100, 1 if e["result"] == "yes" else 0))
            except (KeyError, ValueError):
                continue
    if not pairs:
        return None
    n = len(pairs)
    return {"n": n, "hits": sum(o for _, o in pairs), "confidence": round(100 * sum(p for p, _ in pairs) / n),
            "brier": round(sum((p - o) ** 2 for p, o in pairs) / n, 3)}


def calibration_text(cal: dict[str, Any] | None) -> str:
    if not cal:
        return ""
    line = f"сбылось {cal['hits']} из {cal['n']} при средней уверенности {cal['confidence']} %"
    if cal["n"] >= 5:
        real = round(100 * cal["hits"] / cal["n"])
        if cal["confidence"] - real >= 15:
            line += " — уверенность выше точности"
        elif real - cal["confidence"] >= 15:
            line += " — ты осторожнее, чем мог бы"
    return line


def study_topics_today(core: Any, today: date) -> list[str]:
    """Что он сегодня реально учил: закрытые учебные задачи и итоги тем — повод для «где ещё?»."""
    titles = [learning_focus.topic_title(core, t) for t in core.state.tasks_on(today)
              if t.sphere == "learning" and t.status == "done"]
    for entry_ in core.state.study_focus.values():
        if any(h.get("day") == today.isoformat() for h in entry_.get("history") or []):
            titles.append(entry_.get("title") or "")
    seen: list[str] = []
    for title in titles:
        if title and title not in seen:
            seen.append(title)
    return seen


def habit_task(core: Any, now: datetime) -> dict[str, Any] | None:
    """Одно дело на сегодня по взятой привычке — только если есть повод из журнала. Нет повода — нет сообщения."""
    today = now.date()
    st = core.state
    learning = [t for t in st.tasks_on(today) if t.sphere == "learning"]
    for key in active_habits(core):
        if done_today(core, key, today):
            continue
        kind = KINDS[key]
        if key == "transfer" and (topics := study_topics_today(core, today)):
            return {"type": "practice", "kind": key, "topic": topics[0],
                    "text": f"Сегодня — «{topics[0]}». **Где ещё работает тот же приём?** Ситуация вне учебника, {kind.minutes} мин."}
        if key == "explain" and (topic := next((learning_focus.topic_title(core, t) for t in learning), None)
                                 or next((t["title"] for t in learning_focus.reviews_due(core)), None)):
            return {"type": "practice", "kind": key, "topic": topic,
                    "text": f"«{topic}» без конспекта: **объясни по памяти** 3–5 предложений, потом сверь с источником."}
        if key == "cycle" and learning and days_done(core, key, today, 3) == 0:
            topic = learning_focus.topic_title(core, learning[0])
            return {"type": "practice", "kind": key, "topic": topic,
                    "text": f"Самую трудную задачу по «{topic}» — через **«сам → пауза → вернись»**: сначала свой ход, "
                            "потом 10 минут без ленты, потом свежий взгляд."}
        if key == "dump" and f"{now:%H:%M}" >= evening(core):
            return {"type": "practice", "kind": key, "topic": "",
                    "text": "**Выгрузи голову** перед сном: всё, что крутится, одним текстом. По каждому делу — шаг или «не сейчас»."}
        if key == "hypothesis" and days_done(core, key, today) == 0:
            from arvix import initiative

            found = initiative.patterns(core, today)
            text = (f"{initiative.pattern_line(found[0])}. **Гипотеза о причине** — и что бы её опровергло?" if found else
                    "Одно убеждение о своей учёбе — **проверь, а не верь**: что бы его опровергло и когда узнаешь?")
            return {"type": "practice", "kind": key, "topic": found[0]["topic"] if found else "", "text": text}
        if key == "thinker" and not any(e["kind"] == "thinker" and date.fromisoformat(e["day"]).isocalendar()[:2]
                                        == today.isocalendar()[:2] for e in st.thinking.values()):
            t = thinker_of_week(today)
            return {"type": "practice", "kind": key, "topic": t.name, "thinker": t.id,
                    "text": f"**Мыслитель недели — {t.name}.** {t.episode} Принцип: «{t.principle}». Опыт на неделю?"}
    return None


def evening(core: Any) -> str:
    debrief = core.cfg.schedule("debrief") or "22:30"
    try:
        return (datetime.strptime(debrief, "%H:%M") - timedelta(hours=3)).strftime("%H:%M")
    except ValueError:
        return "19:30"


def block_cue(core: Any, task: Any) -> str:
    """Строка к «Блок пошёл» учебного блока, если взята привычка «Объясни по памяти»: подсказка-триггер, а не новое сообщение."""
    if task.sphere != "learning" or habit_status(core, "explain").get("status") != "active" or core.effective_mode() == "red":
        return ""
    return (f"\n🧠 Первые 3–5 минут — по памяти: что помнишь о «{learning_focus.topic_title(core, task)}»? "
            "Потом открывай материал и сверяй.")


def check_text(e: dict[str, Any]) -> str:
    if e["kind"] == "hypothesis":
        return (f"Срок проверить гипотезу: «{e['answers'].get('claim', '')}». Опровергло бы: «{e['answers'].get('counter', '')}». "
                f"Уверенность была {e['answers'].get('confidence', '?')} %. **Сбылось?**")
    t = THINKER_BY_ID.get(e.get("thinker") or "")
    return (f"Неделю назад — опыт по {t.name if t else 'мыслителю'}: «{e['answers'].get('experiment', '')}». "
            "**Что вышло?** Одной-двумя строками.")


def pick(core: Any, now: datetime | None = None) -> list[dict[str, Any]]:
    """Что Arvix предлагает сегодня: одно дело (проверка срока или привычка с поводом) и, может быть, следующая привычка."""
    now = now or core.now()
    today = now.date()
    out: list[dict[str, Any]] = []
    if due := due_checks(core, today):
        out.append({"type": "check", "id": due[0]["id"], "kind": due[0]["kind"], "text": check_text(due[0])})
    elif item := habit_task(core, now):
        out.append(item)
    if offer := habit_offer(core, today):
        out.append(offer)
    return out


# --- запись ----------------------------------------------------------------------------------------

def clean_answer(core: Any, kind: str, key: str, text: Any) -> str:
    f = field_of(kind, key)
    value = str(text or "").strip()[:3000]
    if f.type == "percent":
        m = re.search(r"\d{1,3}", value)
        if not m or not 1 <= int(m[0]) <= 99:
            raise ArvixError("Уверенность — число от 1 до 99 %")
        return m[0]
    if f.type == "date":
        return parse_check(core, value).isoformat()
    if not value:
        raise ArvixError(f"Пусто: «{f.label}»")
    if f.required and kind != "dump" and len(value.split()) < 2:
        raise ArvixError(f"«{f.label}» — хотя бы пара слов своими словами")
    return value


def parse_check(core: Any, text: str) -> date:
    today = core.today()
    t = text.strip().casefold().rstrip(".")
    day = None
    if t == "завтра":
        day = today + timedelta(days=1)
    elif t in ("послезавтра",):
        day = today + timedelta(days=2)
    elif m := re.fullmatch(r"через\s+(\d{1,3})?\s*(дн\w*|день|недел\w*|месяц\w*)", t):
        n = int(m[1] or 1)
        day = today + timedelta(days=n * (7 if m[2].startswith("недел") else 30 if m[2].startswith("месяц") else 1))
    elif m := re.fullmatch(r"(\d{1,2})[./](\d{1,2})(?:[./](\d{2,4}))?", t):
        year = int(m[3]) + (2000 if m[3] and len(m[3]) == 2 else 0) if m[3] else today.year
        try:
            day = date(year, int(m[2]), int(m[1]))
        except ValueError as exc:
            raise ArvixError("Такой даты нет") from exc
        if not m[3] and day < today:
            day = date(year + 1, day.month, day.day)
    else:
        try:
            day = date.fromisoformat(t)
        except ValueError as exc:
            raise ArvixError("Когда проверишь? «завтра», «через неделю» или дата 20.12") from exc
    if not today <= day <= today + timedelta(days=366):
        raise ArvixError("Срок проверки — от сегодня до года вперёд")
    return day


def start(core: Any, kind: str, *, prompt: str = "", topic: str = "", task_id: str | None = None,
          thinker: str | None = None, answers: dict[str, Any] | None = None, finish: bool = False,
          source: str = "web") -> dict[str, Any]:
    """Новая практика. answers — сразу заполнить поля (одним касанием из формы итога); finish — закрыть, если всё заполнено."""
    k = kind_of(kind)
    if sum(1 for e in core.state.thinking.values() if is_open(e)) >= MAX_OPEN:
        raise ArvixError("Открытых практик уже много — закрой или брось старые, прежде чем начинать новые")
    if k.key == "thinker":
        thinker = thinker if thinker in THINKER_BY_ID else thinker_of_week(core.today()).id
    clean = {key: clean_answer(core, k.key, key, value) for key, value in (answers or {}).items()
             if str(value or "").strip()}
    pid = token_hex(4)
    payload: dict[str, Any] = {"id": pid, "kind": k.key, "prompt": str(prompt or "").strip()[:700],
                               "topic": str(topic or "").strip()[:160]}
    if task_id:
        payload["task_id"] = str(task_id)
    if thinker:
        payload["thinker"] = thinker
    with core.tx():
        core.emit("practice_started", payload, source=source, entity_id=pid)
        for key, value in clean.items():
            core.emit("practice_answered", {"id": pid, "field": key, "text": value}, source=source, entity_id=pid)
    if finish:
        return finish_if_ready(core, pid, source=source)
    return entry(core, pid)


def answer(core: Any, pid: str, key: str, text: Any, *, source: str = "web") -> dict[str, Any]:
    e = entry(core, pid)
    if not is_open(e):
        raise ArvixError("Эта практика уже закрыта")
    f = field_of(e["kind"], key)
    if f.second and not e["answers"].get("first"):
        raise ArvixError("Сначала первая мысль — свой ход, потом пауза")
    value = str(text or "").strip()
    if not f.required and value.casefold() in SKIP_WORDS:
        with core.tx():
            core.emit("practice_answered", {"id": pid, "field": key, "text": "", "skipped": True}, source=source, entity_id=pid)
        return entry(core, pid)
    clean = clean_answer(core, e["kind"], key, value)
    with core.tx():
        core.emit("practice_answered", {"id": pid, "field": key, "text": clean}, source=source, entity_id=pid)
    return entry(core, pid)


def pause(core: Any, pid: str, minutes: Any, *, source: str = "web") -> dict[str, Any]:
    e = entry(core, pid)
    if e["kind"] != "cycle" or not is_open(e):
        raise ArvixError("Пауза — у практики «Сам → пауза → вернись»")
    if not e["answers"].get("first"):
        raise ArvixError("Сначала первая мысль: пауза помогает только после настоящей попытки")
    if e["answers"].get("second"):
        raise ArvixError("Второй ход уже записан")
    try:
        minutes = int(minutes)
    except (TypeError, ValueError) as exc:
        raise ArvixError("Пауза — от 3 до 60 минут") from exc
    if not 3 <= minutes <= 60:
        raise ArvixError("Пауза — от 3 до 60 минут")
    until = core.now() + timedelta(minutes=minutes)
    with core.tx():
        core.emit("practice_paused", {"id": pid, "until": until.isoformat(), "minutes": minutes}, source=source, entity_id=pid)
    return entry(core, pid)


def finish_if_ready(core: Any, pid: str, *, source: str = "web") -> dict[str, Any]:
    """Всё обязательное заполнено: обычная практика закрывается (и пишется в журнал мышления), гипотеза и опыт ждут срока."""
    e = entry(core, pid)
    if not is_open(e) or not filled(e["kind"], e["answers"]) or e["kind"] in CHECKED:
        return e
    return close(core, pid, source=source)


def close(core: Any, pid: str, *, outcome: str = "done", result: str = "", source: str = "web") -> dict[str, Any]:
    e = entry(core, pid)
    if not is_open(e):
        return e
    if outcome not in ("done", "dropped"):
        raise ArvixError("Неизвестный итог практики")
    payload: dict[str, Any] = {"id": pid, "outcome": outcome}
    if outcome == "done":
        if not filled(e["kind"], e["answers"]):
            raise ArvixError("Заполни обязательное: " + ", ".join(
                f"«{f.label}»" for f in KINDS[e["kind"]].fields if f.required and not e["answers"].get(f.key)))
        if e["kind"] == "hypothesis":
            if result not in RESULTS:
                raise ArvixError("Гипотеза: сбылось, не сбылось или непонятно?")
            payload["result"] = result
        elif e["kind"] == "thinker":
            text = str(result or "").strip()[:2000]
            if len(text.split()) < 2:
                raise ArvixError("Что вышло за неделю — хотя бы пара слов")
            payload["result"] = text
        final = {**e, **payload, "closed_day": core.today().isoformat()}
        payload["note_path"] = save_note(core, final)
    with core.tx():
        core.emit("practice_closed", payload, source=source, entity_id=pid)
    sync_method_note(core)
    return entry(core, pid)


def set_habit(core: Any, kind: str, status: str, *, source: str = "web") -> dict[str, Any]:
    kind_of(kind)
    if status not in ("active", "paused", "later"):
        raise ArvixError("Привычку можно взять, отложить или поставить на паузу")
    current = habit_status(core, kind).get("status")
    if current != status:
        with core.tx():
            core.emit("habit_set", {"habit": kind, "status": status}, source=source)
        sync_method_note(core)
    return habit_status(core, kind)


# --- правила личного метода (D69: предлагает ретро с доказательством, решает человек) -------------------

def propose_rule(core: Any, text: str, why: str, evidence: list[Any], *, source: str = "l2") -> str:
    text, why = str(text or "").strip()[:300], str(why or "").strip()[:500]
    ids = sorted({int(x) for x in evidence or [] if str(x).isdigit()})
    if not text or not ids:
        raise ArvixError("Правило метода без доказательства из журнала не предлагается")
    known = {ev.id for ev in core.store.read(max(0, min(ids) - 1)) if ev.id in ids}
    if known != set(ids):
        raise ArvixError("Доказательство ссылается на события, которых нет")
    if any(r["text"].casefold() == text.casefold() and r["status"] in ("proposed", "active") for r in core.state.method_rules.values()):
        raise ArvixError("Такое правило уже есть")
    rid = token_hex(4)
    with core.tx():
        core.emit("method_rule", {"id": rid, "text": text, "why": why, "evidence": ids, "status": "proposed"}, source=source)
    return rid


def add_rule(core: Any, text: str, *, source: str = "web") -> str:
    text = str(text or "").strip()[:300]
    if len(text.split()) < 2:
        raise ArvixError("Правило — хотя бы пара слов: что делаю и когда")
    rid = token_hex(4)
    with core.tx():
        core.emit("method_rule", {"id": rid, "text": text, "why": "своё правило", "evidence": [], "status": "active"}, source=source)
    sync_method_note(core)
    return rid


def decide_rule(core: Any, rid: str, status: str, *, source: str = "web") -> dict[str, Any]:
    rule = core.state.method_rules.get(str(rid or ""))
    if not rule:
        raise ArvixError("Правило не найдено")
    if status not in ("active", "rejected", "retired"):
        raise ArvixError("Правило можно принять, отклонить или убрать")
    if rule["status"] != status:
        with core.tx():
            core.emit("method_rule", {"id": rule["id"], "status": status}, source=source)
        sync_method_note(core)
    return core.state.method_rules[rule["id"]]


def active_rules(core: Any) -> list[dict[str, Any]]:
    return [r for r in core.state.method_rules.values() if r["status"] == "active"]


# --- перерыв после фокуса ---------------------------------------------------------------------------

def break_minutes(worked: int) -> int:
    """Короткий перерыв после работы: 25+ минут — 5, 50+ — 10. Меньше — перерыв не нужен."""
    return 0 if worked < 25 else 5 if worked < 50 else 10


def start_break(core: Any, worked: int, *, task_id: str | None = None, topic: str | None = None) -> dict[str, Any] | None:
    if not core.cfg.section("thinking").get("breaks", True) or core.effective_mode() == "red":
        return None
    minutes = break_minutes(worked)
    if not minutes:
        return None
    now = core.now()
    state = {"until": (now + timedelta(minutes=minutes)).isoformat(), "minutes": minutes, "at": now.isoformat(),
             "worked": worked, "task_id": task_id, "topic": topic}
    core.store.kv_set(BREAK, state)
    return state


def break_view(core: Any, now: datetime | None = None) -> dict[str, Any] | None:
    state = core.store.kv_get(BREAK)
    if not state:
        return None
    now = now or core.now()
    if now >= datetime.fromisoformat(state["until"]) + BREAK_WINDOW:
        return None
    task = core.state.tasks.get(state.get("task_id") or "")
    return {**state, "title": task.title if task else (state.get("topic") or "работа"),
            "open": bool(task and task.is_open) or not task}


def end_break(core: Any) -> None:
    core.store.kv_del(BREAK)


# --- заметки Obsidian ------------------------------------------------------------------------------

def path_of(core: Any, key: str) -> str:
    return str(core.cfg.vault_paths.get(key) or DEFAULT_PATHS[key]).strip("/")


def note_text(e: dict[str, Any]) -> str:
    kind = KINDS[e["kind"]]
    day = date.fromisoformat(e.get("closed_day") or e["day"])
    head = f"## {day:%d.%m} · {kind.title}" + (f" · {e['topic']}" if e.get("topic") else "")
    lines = [head]
    if e.get("prompt"):
        lines.append(f"> {e['prompt']}")
    if e["kind"] == "thinker" and (t := THINKER_BY_ID.get(e.get("thinker") or "")):
        lines.append(f"> {t.name}: {t.principle}. Источник: {t.source}")
    items = []
    for f in kind.fields:
        if value := str(e["answers"].get(f.key) or "").strip():
            items.append(f"- **{label(f.label)}** {value}" + (" %" if f.type == "percent" else ""))
    if e.get("result"):
        items.append(f"- **{label(kind.check or 'Итог')}** {RESULTS.get(e['result'], e['result'])}")
    return "\n".join(lines) + "\n\n" + "\n".join(items) + "\n"


def label(text: str) -> str:
    """«Что я думаю» → «Что я думаю:», «Где ещё?» остаётся с вопросом — без «?:»."""
    return text if text.endswith(("?", ":")) else text + ":"


def save_note(core: Any, e: dict[str, Any]) -> str | None:
    """Своими словами — в журнал мышления (по месяцу) или, выгрузка головы, в Inbox. Хранилища нет — только журнал событий."""
    if not core.cfg.vault:
        return None
    try:
        if e["kind"] == "dump":
            text = e["answers"]["dump"] + (f"\n\nСледующие шаги:\n{e['answers']['next']}" if e["answers"].get("next") else "")
            return core.capture_note(text, source="l0")
        day = date.fromisoformat(e.get("closed_day") or e["day"])
        rel = f"{path_of(core, 'thinking')}/Журнал мышления {day:%Y-%m}.md"
        return core.write_note(rel, "\n" + note_text(e), append=True, source="l0")["path"]
    except ArvixError as exc:
        log.warning("журнал мышления не записан: %s", exc)
        return None


METHOD_HEAD = ("# Мой метод\n\nКак я учусь и думаю. Блок ниже ведёт Arvix по журналу: привычки, правила, проверки. "
               "Свои мысли о методе пиши выше или ниже блока — он их не трогает.\n")


def method_text(core: Any) -> str:
    today = core.today()
    lines = ["### Привычки мышления"]
    for h in habits_view(core, today):
        if h["active"]:
            state = "держится" if h["holds"] else "осваиваю"
            lines.append(f"- **{h['title']}** — {h['cue']} · {h['days']} из 7 дней · {state}")
    if len(lines) == 1:
        lines.append("- пока не взял ни одной — Arvix предложит первую")
    rules = active_rules(core)
    lines.append("\n### Мои правила")
    lines += [f"- {r['text']}" + (f" — {r['why']}" if r.get("why") and r["why"] != "своё правило" else "") for r in rules] or \
        ["- пока нет: правило появляется, когда журнал показывает, что приём работает"]
    open_checks = [e for e in core.state.thinking.values() if is_open(e) and e["kind"] in CHECKED and e.get("filled_day")]
    if open_checks:
        lines.append("\n### Жду проверки")
        for e in open_checks:
            what = e["answers"].get("claim") if e["kind"] == "hypothesis" else e["answers"].get("experiment")
            lines.append(f"- {KINDS[e['kind']].title}: {what}")
    if cal := calibration_text(calibration(core)):
        lines.append(f"\n**Прогнозы:** {cal}")
    return "\n".join(lines)


def sync_method_note(core: Any) -> str | None:
    if not core.cfg.vault:
        return None
    try:
        return core.write_block(path_of(core, "method"), "thinking", method_text(core), create_with=METHOD_HEAD, source="l0")["path"]
    except ArvixError as exc:
        log.warning("«Мой метод» не обновлён: %s", exc)
        return None


# --- для головы, приложения и ретро ---------------------------------------------------------------------

def context_lines(core: Any, now: datetime) -> list[str]:
    """Строки контекста L1. В мягком режиме их нет (правило №5): там одна маленькая вещь, а не практики."""
    today = now.date()
    st = core.state
    lines = []
    bits = []
    for h in habits_view(core, today):
        if h["active"]:
            bits.append(f"{h['title']} {h['days']}/7 дн — {'держится' if h['holds'] else 'осваивает'}")
    for e in st.thinking.values():
        if is_open(e) and e["kind"] == "cycle" and e["answers"].get("first"):
            pause_note = f", пауза до {e['pause_until'][11:16]}" if e.get("pause_until") and not e["answers"].get("second") else ""
            bits.append(f"открыт «Сам → пауза → вернись»: «{(e.get('prompt') or e.get('topic') or '')[:80]}»{pause_note}")
    if checks := due_checks(core, today):
        bits.append(f"ждут проверки: {len(checks)}")
    if cal := calibration_text(calibration(core)):
        bits.append("прогнозы: " + cal)
    if bits:
        lines.append("МЫШЛЕНИЕ (считает код; практики ведёт он сам, ты к месту зовёшь): " + " · ".join(bits))
    if rules := active_rules(core):
        lines.append("МОЙ МЕТОД (его правила — следуй им): " + " · ".join(r["text"] for r in rules[:6]))
    t = thinker_of_week(today)
    lines.append(f"МЫСЛИТЕЛЬ НЕДЕЛИ: {t.name} — {t.principle} ({t.source}). Не пересказывай биографию — свяжи приём с его делом.")
    return lines


def entry_view(e: dict[str, Any], now: datetime) -> dict[str, Any]:
    kind = KINDS[e["kind"]]
    out = {k: e.get(k) for k in ("id", "kind", "prompt", "topic", "task_id", "thinker", "day", "filled_day", "closed_day",
                                  "outcome", "result", "pause_until", "pause_min", "note_path")}
    out.update(title=kind.title, answers=dict(e["answers"]), next=next_field(e) if is_open(e) else None,
               filled=filled(e["kind"], e["answers"]))
    if e["kind"] == "cycle" and e.get("pause_until") and not e["answers"].get("second"):
        out["pausing"] = now < datetime.fromisoformat(e["pause_until"])
    if t := THINKER_BY_ID.get(e.get("thinker") or ""):
        out["thinker_view"] = thinker_view(t)
    return out


def thinker_view(t: Any) -> dict[str, Any]:
    return {"id": t.id, "name": t.name, "years": t.years, "episode": t.episode, "source": t.source,
            "principle": t.principle, "trains": KINDS[t.trains].title, "experiment": t.experiment}


def kinds_view() -> list[dict[str, Any]]:
    return [{"key": k.key, "title": k.title, "minutes": k.minutes, "lead": k.lead, "why": k.why, "cue": k.cue,
             "target": k.target, "check": k.check,
             "fields": [{"key": f.key, "label": f.label, "hint": f.hint, "required": f.required, "type": f.type,
                         "second": f.second} for f in k.fields]} for k in KINDS.values()]


def view(core: Any) -> dict[str, Any]:
    now = core.now()
    today = now.date()
    st = core.state
    items = sorted(st.thinking.values(), key=lambda e: e["event_id"], reverse=True)
    return {
        "kinds": kinds_view(), "pauses": list(PAUSES),
        "habits": habits_view(core, today), "offer": pick(core, now),
        "open": [entry_view(e, now) for e in items if is_open(e)][:MAX_OPEN],
        "due": [entry_view(e, now) | {"due": e["due"]} for e in due_checks(core, today)],
        "recent": [entry_view(e, now) for e in items if not is_open(e) and e.get("outcome") == "done"][:8],
        "calibration": calibration(core), "calibration_text": calibration_text(calibration(core)),
        "thinker": thinker_view(thinker_of_week(today)), "thinkers": [thinker_view(t) for t in THINKERS],
        "rules": [dict(r) for r in st.method_rules.values() if r["status"] in ("proposed", "active")],
        "method_note": path_of(core, "method") if core.cfg.vault else None,
        "returns": [e["id"] for e in returns_due(core, now)],
    }


def retro_block(core: Any, days: int = 7) -> str:
    """Для недельного ретро (L2): что он делал руками и что из этого вышло — с id событий для доказательств."""
    today = core.today()
    since = (today - timedelta(days=days - 1)).isoformat()
    lines = ["Привычки: " + "; ".join(f"{h['title']} {h['days']}/7 ({'держится' if h['holds'] else 'осваивает'})"
                                     for h in habits_view(core, today) if h["active"]) or "Привычки мышления: не взяты"]
    for e in core.state.thinking.values():
        if e["day"] >= since:
            answers = " | ".join(f"{k}: {v[:120]}" for k, v in e["answers"].items() if v)
            state = e.get("outcome") or ("ждёт проверки" if e.get("filled_day") else "брошена на середине")
            lines.append(f"#{e['event_id']} {e['day']} {KINDS[e['kind']].title}{' · ' + e['topic'] if e.get('topic') else ''}: "
                         f"{answers or 'пусто'} → {state}" + (f", итог: {e['result']}" if e.get("result") else ""))
    if cal := calibration_text(calibration(core)):
        lines.append("Прогнозы: " + cal)
    rules = active_rules(core)
    lines.append("Правила метода: " + ("; ".join(r["text"] for r in rules) if rules else "нет"))
    return "\n".join(lines)


def handle(bot: Any, body: dict[str, Any]) -> dict[str, Any]:
    """Ручка приложения POST /api/thinking — все изменения через главный поток (web/hub.py)."""
    core = bot.core
    op = body.get("op")
    started = None
    if op == "start":
        started = start(core, body.get("kind"), prompt=body.get("prompt") or "", topic=body.get("topic") or "",
                        task_id=body.get("task_id"), thinker=body.get("thinker"), answers=body.get("answers") or {},
                        finish=body.get("finish") is True)["id"]
    elif op == "answer":
        answer(core, body.get("id"), str(body.get("field") or ""), body.get("text"))
        finish_if_ready(core, str(body.get("id")))
    elif op == "answers":  # форма целиком: все поля разом
        e = entry(core, body.get("id"))
        for key, value in (body.get("answers") or {}).items():
            if str(value or "").strip() and str(value).strip() != e["answers"].get(key):
                answer(core, e["id"], key, value)
        if body.get("finish") is True:
            finish_if_ready(core, e["id"])
    elif op == "pause":
        pause(core, body.get("id"), body.get("minutes"))
    elif op == "close":
        close(core, str(body.get("id")), outcome=str(body.get("outcome") or "done"), result=str(body.get("result") or ""))
    elif op == "habit":
        set_habit(core, str(body.get("kind") or ""), str(body.get("status") or ""))
    elif op == "rule_add":
        add_rule(core, str(body.get("text") or ""))
    elif op == "rule":
        decide_rule(core, str(body.get("id") or ""), str(body.get("status") or ""))
    elif op == "break_end":
        end_break(core)
    else:
        raise ArvixError("Неизвестное действие")
    return {**view(core), "break": break_view(core), "started": started}
