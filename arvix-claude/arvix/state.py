"""Состояние — свёртка журнала событий (03-DATA-MODEL §1).

State.apply(event) — инкремент, State.rebuild(events) — полный пересчёт.
Инвариант «rebuild() == накопленный apply()» проверяется тестом. Поля State
снаружи не меняются: только новым событием через Core.emit().

Игры нет (D41): XP, уровней, HP, щитов, Протокола Ноль, сезонов и серии больше не
считаем. Их старые события (xp_awarded, hp_changed, shield_used, protocol_zero)
остаются в журнале — он только дополняется, — но в свёртку не входят.

Так же с проектами и учебными сессиями (D62): Arvix — навигатор по инструментам, а не
их замена. События project_set, milestone_set, learn_item_set, study_*, review_*,
lesson_* и другие остаются в журнале, свёртка их не читает.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from arvix import practices, rules
from arvix.store import Event

# Источники, которые означают «человек что-то сделал сам» (для протокола игнора).
# web — приложение (D51): тот же человек, что в Telegram; без него «молчал» тот, кто пишет только в приложении
USER_SOURCES = frozenset({"telegram", "web", "claude", "cli", "user"})


@dataclass
class Task:
    id: str
    title: str
    sphere: str
    importance: int
    difficulty: int
    local_date: date
    start: str | None  # "HH:MM" по местному времени
    duration_min: int
    deep_work: bool
    proof: str
    source: str
    tags: tuple[str, ...] = ()
    status: str = "planned"  # planned | active | done | failed | debt | cancelled | written_off
    actual_start: str | None = None
    done_pct: int = 0
    report: str | None = None
    debt_since: date | None = None
    reason: str | None = None
    focus_min: int = 0  # фокус-сессии по этой задаче (таймер): при закрытии — глубокие минуты и подтверждение «таймер»
    report_photos: list[str] = field(default_factory=list)  # фото отчёта в хранилище (D49)
    # «Как сделать» (D62): шаги «действие → инструмент → минуты», «готово, когда», «куда записать» — arvix/guide.py
    guide: dict[str, Any] | None = None

    @property
    def is_open(self) -> bool:
        return self.status in ("planned", "active")


@dataclass
class Day:
    date: date
    sleep_min: int | None = None
    bedtime: str | None = None
    deep_min: int = 0
    debrief: bool = False
    user_actions: int = 0
    msgs_out: int = 0
    out_keys: set[str] = field(default_factory=set)
    silent: bool = False
    reason: str | None = None
    materialized: bool = False
    day_type: str | None = None
    social: int = 0
    expenses: float = 0.0
    closed: dict[str, Any] | None = None
    focus: list[dict[str, Any]] = field(default_factory=list)  # сессии таймера: минуты, задача или тема, заметка
    user_times: list[str] = field(default_factory=list)  # «ЧЧ:ММ» действий человека — откуда код угадывает сон (D48)
    bed_noted: str | None = None  # «ложусь» в ночь, которая кончается этим утром (D48)


@dataclass
class State:
    profile: dict[str, Any] = field(default_factory=dict)
    vault_reports: dict[str, dict[str, Any]] = field(default_factory=dict)
    goals: dict[str, dict[str, Any]] = field(default_factory=dict)
    traits: dict[str, dict[str, Any]] = field(default_factory=dict)
    facts: dict[str, dict[str, Any]] = field(default_factory=dict)
    directives: dict[str, dict[str, Any]] = field(default_factory=dict)
    insights: list[dict[str, Any]] = field(default_factory=list)
    templates: dict[int, dict[str, Any]] = field(default_factory=dict)
    tasks: dict[str, Task] = field(default_factory=dict)
    days: dict[date, Day] = field(default_factory=dict)
    interview: dict[str, str] = field(default_factory=dict)
    interview_skipped: set[str] = field(default_factory=set)
    mode: str = "normal"
    mode_trigger: str = ""
    mentor_enabled: bool = True
    sos_until: str | None = None
    recovery_until: str | None = None  # «Вернуться к плану» после 🟥: до этого момента режим не выше 🟨 (D38)
    expenses: list[dict[str, Any]] = field(default_factory=list)
    learning: list[dict[str, Any]] = field(default_factory=list)
    study_focus: dict[str, dict[str, Any]] = field(default_factory=dict)
    # Мышление (D69, arvix/thinking.py): практики по id, привычки по ключу практики, правила личного метода по id
    thinking: dict[str, dict[str, Any]] = field(default_factory=dict)
    habits: dict[str, dict[str, Any]] = field(default_factory=dict)
    method_rules: dict[str, dict[str, Any]] = field(default_factory=dict)
    ink: dict[str, dict[str, Any]] = field(default_factory=dict)  # конспекты от руки (D66): путь заметки → страницы и расшифровка
    safety: list[dict[str, Any]] = field(default_factory=list)
    note_blocks: dict[tuple[str, str], dict[str, Any]] = field(default_factory=dict)
    notes: dict[str, str] = field(default_factory=dict)  # заметки Arvix: путь → хэш последней записи
    budget: dict[str, Any] = field(default_factory=dict)
    # Как в мессенджере (D52): реакция человека на сообщение (id события → эмодзи) и до какого сообщения он прочитал
    reactions: dict[int, dict[str, Any]] = field(default_factory=dict)
    read_upto: int = 0
    read_at: str | None = None
    last_user_at: str | None = None
    last_event_id: int = 0
    first_date: date | None = None

    # --- свёртка ---------------------------------------------------------

    @classmethod
    def rebuild(cls, events: list[Event]) -> State:
        state = cls()
        for event in events:
            state.apply(event)
        return state

    def day(self, d: date) -> Day:
        if d not in self.days:
            self.days[d] = Day(d)
        return self.days[d]

    def apply(self, ev: Event) -> None:
        self.last_event_id = ev.id
        if self.first_date is None or ev.local_date < self.first_date:
            self.first_date = ev.local_date
        day = self.day(ev.local_date)
        if ev.source in USER_SOURCES:
            day.user_actions += 1
            self.last_user_at = ev.at.isoformat()
        if ev.source in USER_SOURCES:
            day.user_times.append(f"{ev.at.hour:02d}:{ev.at.minute:02d}")
        handler = getattr(self, f"_on_{ev.kind}", None)
        if handler is not None:
            handler(ev, ev.payload, day)

    def _task(self, p: dict[str, Any]) -> Task | None:
        return self.tasks.get(p.get("id", ""))

    def _on_profile_set(self, ev: Event, p: dict, day: Day) -> None:
        self.profile[p["key"]] = p["value"]

    def _on_interview_answer(self, ev: Event, p: dict, day: Day) -> None:
        self.interview[p["qid"]] = p["answer"]
        self.interview_skipped.discard(p["qid"])

    def _on_interview_reset(self, ev: Event, p: dict, day: Day) -> None:
        self.interview.pop(p["qid"], None)
        self.interview_skipped.discard(p["qid"])

    def _on_interview_skipped(self, ev: Event, p: dict, day: Day) -> None:
        self.interview_skipped.add(p["qid"])

    def _on_vault_report_imported(self, ev: Event, p: dict, day: Day) -> None:
        self.vault_reports[p["date"]] = dict(p["report"])

    def _on_goal_set(self, ev: Event, p: dict, day: Day) -> None:
        self.goals[p["id"]] = dict(p)

    def _on_trait_set(self, ev: Event, p: dict, day: Day) -> None:
        self.traits[p["id"]] = dict(p)

    def _on_fact_remembered(self, ev: Event, p: dict, day: Day) -> None:
        self.facts[p["id"]] = {**p, "event_id": ev.id, "date": ev.local_date.isoformat()}

    def _on_fact_retracted(self, ev: Event, p: dict, day: Day) -> None:
        self.facts.pop(p["id"], None)

    def _on_template_set(self, ev: Event, p: dict, day: Day) -> None:
        for weekday in p["weekdays"]:
            self.templates[int(weekday)] = {"day_type": p["day_type"], "blocks": list(p["blocks"])}
        if ev.local_date.weekday() in p["weekdays"]:
            day.materialized = False

    def _on_day_materialized(self, ev: Event, p: dict, day: Day) -> None:
        target = self.day(date.fromisoformat(p["date"]))
        target.materialized = True
        target.day_type = p.get("day_type")

    def _on_task_created(self, ev: Event, p: dict, day: Day) -> None:
        self.tasks[p["id"]] = Task(
            id=p["id"],
            title=p["title"],
            sphere=p["sphere"],
            importance=int(p["importance"]),
            difficulty=int(p["difficulty"]),
            local_date=date.fromisoformat(p["date"]),
            start=p.get("start"),
            duration_min=int(p.get("duration_min") or 0),
            deep_work=bool(p.get("deep_work")),
            proof=p["proof"],
            source=p.get("source") or ev.source,
            tags=tuple(p.get("tags") or ()),
        )

    def _on_study_focus_step(self, ev: Event, p: dict, day: Day) -> None:
        # D65: событие несёт только изменённые поля темы — сливаем с прежним; события D63–D64 — полные снимки.
        prior = self.study_focus.get(p["topic"], {})
        entry = {**prior, **p, "revision": ev.id}
        if "course" in p:
            turns = (prior.get("course") or {}).get("turns", [])
            if "course_turn" in p:
                turns = [*turns, p["course_turn"]]
            entry["course"] = {**p["course"], "turns": turns}
        if p.get("kind") == "record":
            mark = {"day": p.get("day") or ev.at.date().isoformat(), "score": p.get("score"), "clean": p.get("clean")}
            entry["history"] = [*(prior.get("history") or []), mark][-20:]
        self.study_focus[p["topic"]] = entry

    # --- мышление (D69) ---------------------------------------------------------------------------

    def _on_practice_started(self, ev: Event, p: dict, day: Day) -> None:
        self.thinking[p["id"]] = {**p, "day": ev.local_date.isoformat(), "created": ev.at.isoformat(),
                                  "event_id": ev.id, "answers": {}, "skipped": []}

    def _on_practice_answered(self, ev: Event, p: dict, day: Day) -> None:
        entry = self.thinking.get(p["id"])
        if entry is None:
            return
        entry["answers"] = {**entry["answers"], p["field"]: p.get("text") or ""}
        if p.get("skipped"):
            entry["skipped"] = [*entry["skipped"], p["field"]]
        if not entry.get("filled_day") and practices.filled(entry["kind"], entry["answers"]):
            entry["filled_day"] = ev.local_date.isoformat()  # день, когда практика сделана, — для «N из 7 дней»

    def _on_practice_paused(self, ev: Event, p: dict, day: Day) -> None:
        if entry := self.thinking.get(p["id"]):
            entry.update(pause_until=p["until"], pause_min=p.get("minutes"))

    def _on_practice_closed(self, ev: Event, p: dict, day: Day) -> None:
        if entry := self.thinking.get(p["id"]):
            entry.update(closed_day=ev.local_date.isoformat(), outcome=p.get("outcome"), result=p.get("result"),
                         note_path=p.get("note_path"))

    def _on_habit_set(self, ev: Event, p: dict, day: Day) -> None:
        self.habits[p["habit"]] = {"status": p["status"], "since": ev.local_date.isoformat()}

    def _on_method_rule(self, ev: Event, p: dict, day: Day) -> None:
        prior = self.method_rules.get(p["id"], {"date": ev.local_date.isoformat(), "event_id": ev.id})
        self.method_rules[p["id"]] = {**prior, **p, "changed": ev.local_date.isoformat()}

    def _on_ink_saved(self, ev: Event, p: dict, day: Day) -> None:
        entry = self.ink.setdefault(p["path"], {"png": {}, "text": {}})
        entry.update(dir=p.get("dir"), pages=int(p.get("pages") or 0), rev=p.get("rev"), empty=dict(p.get("empty") or {}),
                     png={**entry.get("png", {}), **(p.get("png") or {})})

    def _on_ink_transcribing(self, ev: Event, p: dict, day: Day) -> None:
        entry = self.ink.setdefault(p["path"], {"png": {}, "text": {}})
        entry.update(pending=True, pending_at=ev.at.isoformat())

    def _on_ink_transcribed(self, ev: Event, p: dict, day: Day) -> None:
        entry = self.ink.setdefault(p["path"], {"png": {}, "text": {}})
        entry["pending"] = False
        if p.get("ok"):
            entry["text"] = {**entry.get("text", {}), **(p.get("pages") or {})}
            entry["summary"] = p.get("summary") or entry.get("summary") or ""
            entry["error"] = ""
        else:
            entry["error"] = p.get("error") or "не расшифровал"

    def _on_task_guide(self, ev: Event, p: dict, day: Day) -> None:
        if task := self._task(p):
            task.guide = {k: p.get(k) for k in ("steps", "done", "save", "note", "note_path")} | {"at": ev.at.isoformat()}

    def _on_task_started(self, ev: Event, p: dict, day: Day) -> None:
        if task := self._task(p):
            task.status = "active"
            task.actual_start = p.get("at") or ev.at.isoformat()

    def _on_task_completed(self, ev: Event, p: dict, day: Day) -> None:
        if task := self._task(p):
            task.status = "done"
            task.done_pct = int(p.get("done_pct", 100))
            task.report = p.get("report")
            task.report_photos = list(p.get("photos") or [])
            self.day(task.local_date).deep_min += int(p.get("deep_min", 0))

    def _on_task_failed(self, ev: Event, p: dict, day: Day) -> None:
        if task := self._task(p):
            task.reason = p.get("reason")
            if p.get("debt"):
                task.status = "debt"
                task.debt_since = ev.local_date
            else:
                task.status = "failed"

    def _on_task_reason(self, ev: Event, p: dict, day: Day) -> None:
        if task := self._task(p):
            task.reason = p.get("reason")

    def _on_task_deferred(self, ev: Event, p: dict, day: Day) -> None:
        if task := self._task(p):
            task.start = p.get("to")
            if p.get("date"):
                task.local_date = date.fromisoformat(p["date"])

    def _on_task_cancelled(self, ev: Event, p: dict, day: Day) -> None:
        if task := self._task(p):
            task.status = "cancelled"
            task.reason = p.get("reason")

    def _on_debt_written_off(self, ev: Event, p: dict, day: Day) -> None:
        if task := self._task(p):
            task.status = "written_off"
            task.reason = p.get("justification")

    def _on_reason_declared(self, ev: Event, p: dict, day: Day) -> None:
        day.reason = p["reason"]

    def _on_mode_changed(self, ev: Event, p: dict, day: Day) -> None:
        self.mode = p["to"]
        self.mode_trigger = p.get("trigger", "")

    def _on_sleep_recorded(self, ev: Event, p: dict, day: Day) -> None:
        target = self.day(date.fromisoformat(p["date"])) if p.get("date") else day
        target.sleep_min = int(p["duration_min"])
        target.bedtime = p.get("bedtime") or target.bedtime

    def _on_bedtime_noted(self, ev: Event, p: dict, day: Day) -> None:
        self.day(date.fromisoformat(p["night"])).bed_noted = p["at"]

    def _on_focus_session(self, ev: Event, p: dict, day: Day) -> None:
        # Сессия по задаче копится в самой задаче (глубокая работа придёт с её закрытием);
        # сессия без задачи — сразу глубокая работа дня.
        task = self.tasks.get(p.get("task_id") or "")
        if task is not None:
            task.focus_min += int(p.get("duration_min", 0))
        else:
            day.deep_min += int(p.get("duration_min", 0))
        day.focus.append({"event_id": ev.id, "at": ev.at.isoformat(), "minutes": int(p.get("duration_min", 0)),
                          "task_id": task.id if task else None, "topic": p.get("topic"), "note": None})

    def _on_focus_noted(self, ev: Event, p: dict, day: Day) -> None:
        # Заметка «что сделал» приходит после сессии отдельным событием: журнал не правится.
        for d in (day, self.days.get(date.fromisoformat(p["date"])) if p.get("date") else None):
            for session in (d.focus if d else []):
                if session["event_id"] == p.get("focus_event_id"):
                    session["note"] = p.get("note")
                    return

    def _on_expense_logged(self, ev: Event, p: dict, day: Day) -> None:
        self.expenses.append({**p, "date": ev.local_date.isoformat(), "event_id": ev.id})
        day.expenses += float(p["amount"])

    def _on_social_contact(self, ev: Event, p: dict, day: Day) -> None:
        day.social += 1

    def _on_directive_created(self, ev: Event, p: dict, day: Day) -> None:
        self.directives[p["id"]] = {**p, "date": ev.local_date.isoformat()}

    def _on_insight(self, ev: Event, p: dict, day: Day) -> None:
        self.insights.append({**p, "date": ev.local_date.isoformat(), "event_id": ev.id})

    def _on_debrief_completed(self, ev: Event, p: dict, day: Day) -> None:
        self.day(date.fromisoformat(p["date"]) if p.get("date") else ev.local_date).debrief = True

    def _on_silent_day(self, ev: Event, p: dict, day: Day) -> None:
        self.day(date.fromisoformat(p["date"])).silent = True

    def _on_message_out(self, ev: Event, p: dict, day: Day) -> None:
        day.msgs_out += 1
        if p.get("key"):
            day.out_keys.add(p["key"])

    def _on_message_reacted(self, ev: Event, p: dict, day: Day) -> None:
        target = int(p.get("message") or 0)
        if p.get("emoji"):
            self.reactions[target] = {"emoji": p["emoji"], "at": ev.at.isoformat(), "channel": p.get("channel")}
        else:
            self.reactions.pop(target, None)  # реакцию сняли

    def _on_messages_read(self, ev: Event, p: dict, day: Day) -> None:
        if int(p.get("upto") or 0) > self.read_upto:
            self.read_upto = int(p["upto"])
            self.read_at = ev.at.isoformat()

    def _on_learning_question(self, ev: Event, p: dict, day: Day) -> None:
        self.learning.append({**p, "date": ev.local_date.isoformat()})

    def _on_safety_flag(self, ev: Event, p: dict, day: Day) -> None:
        if p.get("level") not in rules.SAFETY_ALARM_LEVELS:
            return  # старые флаги «info» до разделения уровней — не беда
        self.mentor_enabled = False
        self.safety.append({**p, "date": ev.local_date.isoformat()})

    def _on_mentor_toggled(self, ev: Event, p: dict, day: Day) -> None:
        self.mentor_enabled = bool(p["enabled"])

    def _on_sos(self, ev: Event, p: dict, day: Day) -> None:
        self.sos_until = p.get("until") if p.get("on") else None
        if p.get("on"):
            self.recovery_until = None  # новый SOS отменяет возвращение: человек снова просит отдых

    def _on_recovery_started(self, ev: Event, p: dict, day: Day) -> None:
        self.recovery_until = p.get("until")

    def _on_note_deleted(self, ev: Event, p: dict, day: Day) -> None:
        self.notes.pop(p["path"], None)
        self.ink.pop(p["path"], None)

    def _on_note_moved(self, ev: Event, p: dict, day: Day) -> None:
        old, new = p["path"], p["destination"]
        if old in self.notes:
            self.notes[new] = self.notes.pop(old)
        if old in self.ink:
            entry = self.ink.pop(old)
            entry["pending"] = False
            self.ink[new] = entry
        for report in self.vault_reports.values():
            if report["path"] == old:
                report["path"] = new
        for task in self.tasks.values():
            if task.guide and task.guide.get("note_path") == old:
                task.guide["note_path"] = new

    def _on_note_written(self, ev: Event, p: dict, day: Day) -> None:
        if "block_snapshot" in p:
            self.note_blocks[(p["path"], p["mode"][6:])] = p["block_snapshot"]
        if p.get("owned"):
            self.notes[p["path"]] = p["sha"]
        else:
            self.notes.pop(p["path"], None)

    def _on_budget_set(self, ev: Event, p: dict, day: Day) -> None:
        self.budget = {**p, "since": ev.local_date.isoformat()}

    def _on_day_closed(self, ev: Event, p: dict, day: Day) -> None:
        self.day(date.fromisoformat(p["date"])).closed = dict(p)

    # --- производные величины ---------------------------------------------

    def tasks_on(self, d: date) -> list[Task]:
        tasks = [t for t in self.tasks.values() if t.local_date == d and t.status != "cancelled"]
        return sorted(tasks, key=lambda t: (t.start or "99:99", t.title))

    def debts(self) -> list[Task]:
        return sorted((t for t in self.tasks.values() if t.status == "debt"), key=lambda t: t.debt_since or date.max)

    def completion(self, d: date) -> float | None:
        """% выполнения дня: частичное выполнение засчитывается долей."""
        tasks = self.tasks_on(d)
        if not tasks:
            return None
        done = sum(t.done_pct / 100 for t in tasks if t.status == "done")
        return round(done / len(tasks) * 100, 1)

    def series(self, until: date, n: int, attr: str) -> list[Any]:
        out = []
        for i in range(n - 1, -1, -1):
            d = until - timedelta(days=i)
            if attr == "completion":
                closed = self.days.get(d) and self.days[d].closed
                out.append(closed.get("completion") if closed else self.completion(d))
            else:
                out.append(getattr(self.days.get(d), attr, None) if d in self.days else None)
        return out

    def ignore_streak(self, until: date) -> int:
        """Сколько дней (до until включительно) бот писал, а человек молчал.

        Серию рвёт только действие человека. Дни, когда бот ничего не отправлял
        (ноутбук спал, недельная пауза протокола игнора), её не рвут и не удлиняют:
        иначе после восьми дней тишины протокол начинался бы заново с «обычного дня»."""
        if self.first_date is None:
            return 0
        count, d = 0, until
        while d >= self.first_date:
            day = self.days.get(d)
            if day and day.user_actions:
                break
            if day and day.msgs_out:
                count += 1
            d -= timedelta(days=1)
        return count

    def autonomy(self, today: date, days: int = 28) -> dict[str, Any]:
        """Автономность (00-VISION §5): насколько человек держит день без бота.

        silent_ratio — выполнение в тихие дни к выполнению в обычные (≤ 1.0);
        hint_share — доля учебных вопросов, разобранных без готового ответа (/answer).
        Считается по закрытым дням и вопросам за последние `days` дней; нет данных — None.
        """
        since = today - timedelta(days=days)
        silent: list[float] = []
        normal: list[float] = []
        for d, day in self.days.items():
            closed = day.closed
            if not (since <= d < today) or not closed or not closed.get("total") or closed.get("completion") is None:
                continue
            (silent if day.silent else normal).append(float(closed["completion"]))
        ratio = None
        if silent and normal and sum(normal):
            ratio = round(min(1.0, (sum(silent) / len(silent)) / (sum(normal) / len(normal))), 2)
        questions = [q for q in self.learning if q.get("date", "") >= since.isoformat()]
        hints = sum(1 for q in questions if q.get("mode") == "hint")
        return {
            "silent_ratio": ratio, "silent_days": len(silent),
            "hint_share": round(hints / len(questions), 2) if questions else None, "hints": hints, "questions": len(questions),
        }

    def active_directives(self, today: date) -> list[dict[str, Any]]:
        alive = [x for x in self.directives.values() if not x.get("valid_until") or x["valid_until"] >= today.isoformat()]
        return sorted(alive, key=lambda x: (int(x.get("priority", 3)), x.get("date", "")))

    def week_start(self, d: date) -> date:
        return d - timedelta(days=d.weekday())

    def week_stats(self, d: date) -> dict[str, Any]:
        start = self.week_start(d)
        days = [start + timedelta(days=i) for i in range(7)]
        tasks = [t for t in self.tasks.values() if start <= t.local_date <= days[-1] and t.status == "done"]
        quotas = {
            "sport": sum(1 for t in tasks if t.sphere == "sport"),
            "social": sum(self.days[x].social for x in days if x in self.days) + sum(1 for t in tasks if t.sphere == "social"),
            "novelty": sum(1 for t in tasks if "novelty" in t.tags),
            "offscreen": sum(1 for t in tasks if "offscreen" in t.tags),
        }
        spent = [e for e in self.expenses if start.isoformat() <= e["date"] <= days[-1].isoformat()]
        by_category: dict[str, float] = {}
        for e in spent:
            by_category[e["category"]] = by_category.get(e["category"], 0.0) + float(e["amount"])
        return {
            "start": start,
            "productive_min": sum(t.duration_min * t.done_pct // 100 for t in tasks),
            "deep_min": sum(self.days[x].deep_min for x in days if x in self.days),
            "quotas": quotas,
            "expenses": by_category,
            "impulse": sum(float(e["amount"]) for e in spent if e.get("impulse")),
        }
