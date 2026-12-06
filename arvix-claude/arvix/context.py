"""Контекст-пакет для L1 (04-AI-LAYER §4) — собирается кодом, не моделью.

Формат — компактный текст, не JSON (JSON ест токены). Пустые поля не выводятся.
Числа — полные, без округлений в пользу человека. В мягком режиме (🟥 или
выключенный ментор) метрики, долг и директивы не показываются вовсе.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

from arvix import guide, load, rules, tools
from arvix.load import CHANNEL_LABELS

WEEKDAYS = ("пн", "вт", "ср", "чт", "пт", "сб", "вс")
DAY_TYPES_RU = {"study": "Учебный", "work": "Рабочий", "deep": "Глубокий", "recovery": "Восстановительный", "silent": "Тихий"}
STATUS_ICON = {"planned": "⏳", "active": "▶️", "done": "✅", "failed": "❌", "debt": "🔴", "written_off": "✖️"}
QUOTA_RU = {"sport": "спорт", "social": "социум", "novelty": "новое", "offscreen": "отдых без экрана"}
TOP_TOPICS = ("goal", "fear", "weakness", "trigger")


LOAD_LABELS = {**CHANNEL_LABELS, "fixed": "обязательное"}
AUDIT_SEEN = "audit_seen"  # runtime: какие строки ПРОВЕРИТЬ голова уже видела сегодня в разговоре
GOAL_TALK = re.compile(r"цел[ьеиюя]\b|целей|приоритет|дедлайн|срок", re.IGNORECASE)


def hm(minutes: int | None) -> str:
    if minutes is None:
        return "—"
    hours, mins = divmod(int(minutes), 60)
    return f"{hours}ч{mins:02d}м" if hours else f"{mins}м"


def end_time(start: str, duration: Any) -> str:
    """«08:30» + 360 → «14:30» (через полночь — по кругу)."""
    hours, minutes = map(int, start.split(":")[:2])
    end = hours * 60 + minutes + int(duration or 0)
    return f"{end // 60 % 24:02d}:{end % 60:02d}"


def autonomy_line(data: dict[str, Any]) -> str:
    """«Автономность: тихие дни 0.9 (3 дн) · вопросы без /answer 4/5» — пусто, пока нет данных."""
    parts = []
    if data.get("silent_ratio") is not None:
        parts.append(f"тихие дни {data['silent_ratio']:.2f} ({data['silent_days']} дн)")
    if data.get("hint_share") is not None:
        parts.append(f"вопросы без /answer {data['hints']}/{data['questions']}")
    return "Автономность: " + " · ".join(parts) if parts else ""


def task_line(task: Any, with_id: bool = True) -> str:
    """Строка задачи для модели (с id — она ссылается на задачи только по ним) или для
    человека (with_id=False: id в чате не нужен, /done принимает часть названия)."""
    bits = [task.start or "--:--", STATUS_ICON.get(task.status, "?"), task.title]
    if with_id:
        bits.insert(0, f"[{task.id}]")
    meta = [f"{task.duration_min}м", f"imp{task.importance}", f"diff{task.difficulty}"]
    if task.deep_work:
        meta.append("deep")
    if task.proof != "confirm":
        meta.append(f"отчёт:{task.proof}")
    if task.status == "done" and task.done_pct < 100:
        meta.append(f"{task.done_pct}%")
    return " ".join(bits) + " · " + " ".join(meta)


def report_lines(core: Any, tasks: list[Any]) -> list[str]:
    """Отчёты закрытых задач и фото к ним (D49): без этого голова видела только «✅», а не что сделано."""
    out = []
    for t in tasks:
        if t.status != "done" or not (t.report or t.report_photos):
            continue
        line = f"  [{t.id}] {t.title}: «{(t.report or '').strip()[:400]}»"
        if t.report_photos:
            line += " · фото: " + ", ".join(str(core.vault.root / p) for p in t.report_photos)
        out.append(line)
    return out


def _facts(state: Any, message: str, today: date | None = None, limit: int = 8) -> list[str]:
    """Топ важных фактов всегда + совпадения по словам сообщения (вместо векторов).
    Факт с истёкшим valid_until («сессия до пятницы») в контекст больше не попадает."""
    alive = today.isoformat() if today else ""
    facts = [f for f in state.facts.values() if not (alive and f.get("valid_until") and f["valid_until"] < alive)]
    top = [f for f in facts if f.get("topic") in TOP_TOPICS][:3]
    words = {w[:5] for w in re.findall(r"\w{4,}", message.lower())}
    scored = []
    for fact in facts:
        if fact in top:
            continue
        text = fact["fact"].lower()
        score = sum(1 for w in words if w in text) * 10 + int(fact.get("confidence", 3))
        scored.append((score, fact.get("event_id", 0), fact))
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    picked = top + [f for _, _, f in scored[: limit - len(top)]]
    return [f["fact"] for f in picked]


def agenda(core: Any) -> list[str]:
    """Главное сейчас — считает код, не модель. На «привет» и «с чего начнём» голова ведёт отсюда,
    а не спрашивает «чем займёмся?» (журнал 04–06.12). Пусто — значит, повестки правда нет."""
    st = core.state
    now = core.now()
    today, clock = now.date(), now.strftime("%H:%M")
    out: list[str] = []
    tasks = sorted((t for t in st.tasks_on(today) if t.is_open), key=lambda t: t.start or "99:99")
    if active := [t for t in tasks if t.status == "active"]:
        out.append(f"идёт: {active[0].title}")
    minute = now.hour * 60 + now.minute

    def start_min(t: Any) -> int:
        hours, mins = map(int, t.start.split(":")[:2])
        return hours * 60 + mins

    late = [t for t in tasks if t.status == "planned" and t.start and start_min(t) + int(t.duration_min or 0) <= minute]
    if late:
        out.append("время вышло, не отмечено: " + ", ".join(f"{t.start} {t.title}" for t in late[:3]) + " — спроси, как прошло")
    if nxt := next((t for t in tasks if t.status == "planned" and t.start and t.start >= clock), None):
        wait = start_min(nxt) - minute
        out.append(f"следующее: {nxt.start} {nxt.title} (через {hm(wait)})")
    if loose := [t for t in tasks if t.status == "planned" and not t.start]:
        out.append("без времени: " + ", ".join(t.title for t in loose[:3]) + " — предложи окно")
    if debts := st.debts():
        oldest = min(debts, key=lambda t: t.debt_since or today)
        out.append(f"долг: {len(debts)} — старший «{oldest.title}»" + (f" ({(today - oldest.debt_since).days} дн)" if oldest.debt_since else ""))
    if not tasks:
        nxt_day = today + timedelta(days=1)
        # Задачи завтра появятся утром из шаблона — первое дело видно уже вечером, без выдумки.
        tomorrow = [(t.start, t.title) for t in st.tasks_on(nxt_day) if t.start] or [
            (b["start"], b["title"]) for b in (st.templates.get(nxt_day.weekday()) or {}).get("blocks", [])
            if b.get("start") and not load.is_fixed(b)]
        if not st.templates:
            out.append("распорядка нет — задач не будет, пока его нет; предложи собрать (plan_schedule)")
        elif tomorrow:
            start, title = min(tomorrow)
            out.append(f"на сегодня всё; завтра первое: {start} {title}")
    soon = []
    for goal in st.goals.values():
        deadline = str(goal.get("deadline") or "")
        if goal.get("status", "active") != "active" or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", deadline):
            continue
        left = (date.fromisoformat(deadline) - today).days
        if 0 <= left <= 14:
            soon.append((left, goal["title"]))
    if soon:
        left, title = min(soon)
        out.append(f"срок близко: «{title}» — {'сегодня' if left == 0 else f'через {left} дн'}")
    return out


def build_context(core: Any, *, message: str = "", gentle: bool | None = None, fresh_audit: bool = False) -> str:
    """fresh_audit — разговор: строка ПРОВЕРИТЬ показывается голове раз в день, иначе одна и та же претензия
    к целям висит хвостом в каждом ответе (журнал 05–06.12). Вопрос про цели и сроки показывает всё."""
    st = core.state
    now = core.now()
    today = now.date()
    if gentle is None:
        gentle = core.effective_mode() == "red"
    day = st.days.get(today)
    lines = []

    mode_label = rules.MODE_LABELS[core.effective_mode()]
    if not st.mentor_enabled:
        mode_label += " (ментор выключен safety-контуром)"
    elif gentle:
        mode_label += " — день восстановления"  # причина с цифрами (%, часы) в мягкий контекст не идёт — правило №5
    elif st.mode_trigger:
        mode_label += f" ({st.mode_trigger})"
    day_type = DAY_TYPES_RU.get(day.day_type) if day and day.day_type else None
    head = f"СЕЙЧАС: {WEEKDAYS[today.weekday()]} {today:%d.%m.%Y}, {now:%H:%M} ({core.tz.key}). Режим: {mode_label}."
    if day_type:
        head += f" Тип дня: {day_type}."
    if day and day.silent:
        head += " ТИХИЙ ДЕНЬ: проактивных сообщений нет, долга за сегодня нет."
    lines.append(head)

    profile = st.profile
    who = [profile.get("name")]
    if profile.get("bedtime_target") and profile.get("wake_target"):
        who.append(f"сон по плану {profile['bedtime_target']}–{profile['wake_target']} (норма {hm(core.sleep_target())})")
    if any(who):
        lines.append("ЧЕЛОВЕК: " + " · ".join(x for x in who if x))

    sleep = f" · сон {hm(day.sleep_min)}" if day and day.sleep_min else ""
    tasks = st.tasks_on(today)
    if gentle:
        if sleep:
            lines.append("СЕГОДНЯ:" + sleep.lstrip(" ·"))
        else:
            lines.append("СОН СЕГОДНЯ: не записан. Спроси между делом, во сколько лёг и встал, и запиши: log_sleep с bedtime и wake.")
        open_tasks = [t for t in tasks if t.is_open]
        if open_tasks:
            small = min(open_tasks, key=lambda t: (t.duration_min or 999, t.importance))
            lines.append(f"ОДНА МАЛЕНЬКАЯ ВЕЩЬ НА ВЫБОР: {small.title} ({small.duration_min} мин) [{small.id}]")
        if st.mentor_enabled and st.mode == "red":
            lines.append(f"ВЫХОД ИЗ 🟥 (считает код): {core.red_exit()}. Готов вернуться — action offer_return, решает он кнопкой.")
        return "\n".join(lines)

    if todo := agenda(core):
        lines.append("ПОВЕСТКА (главное сейчас — считает код; разговор без темы начинай с этого):\n"
                     + "\n".join("  " + x for x in todo))

    status = core.status()
    done = sum(1 for t in tasks if t.status == "done")
    completion = st.completion(today)
    deep_target = core.deep_target(today)
    if tasks or sleep:
        pct = f" ({completion:.0f}%)" if completion is not None else ""
        lines.append(f"СЕГОДНЯ: {done}/{len(tasks)} задач{pct} · глубокая {hm(day.deep_min if day else 0)} из {hm(deep_target)}{sleep}")
    if tasks:
        lines.append("ЗАДАЧИ:\n" + "\n".join("  " + task_line(t) for t in tasks))
    if steps := guide.context_lines(tasks):  # «Как сделать» (D62): он спросит про «второй шаг» — ты знаешь, что это
        lines.append("ШАГИ К ЗАДАЧАМ (что и чем, давал Arvix):\n" + "\n".join(steps))
    if late := core.open_yesterday():
        lines.append("ВЧЕРА НЕ ЗАКРЫТО (день закроется в 04:00; «сделал» сейчас — скорее про них):\n"
                     + "\n".join("  " + task_line(t) for t in late))
    if reports := report_lines(core, tasks):
        lines.append("ОТЧЁТЫ СЕГОДНЯ (слова человека; фото открой Read, если важно, что на них):\n" + "\n".join(reports))
    if busy := core.fixed_blocks(today):
        lines.append("ЗАНЯТО: " + " · ".join(f"{b['start']}–{end_time(b['start'], b.get('duration', 60))} {b['title']}" for b in busy))
    debts = st.debts()
    if debts:
        lines.append("ДОЛГ: " + " · ".join(f"[{t.id}] {t.title} ({(today - t.debt_since).days} дн)" for t in debts if t.debt_since))
    tomorrow = st.tasks_on(today + timedelta(days=1))
    if tomorrow:
        lines.append("ЗАВТРА: " + " · ".join(f"{t.start or '--:--'} {t.title}" for t in tomorrow[:5]))

    week = st.week_stats(today)
    quotas = core.cfg.mech("quotas") or {}
    quota_text = " · ".join(f"{QUOTA_RU.get(k, k)} {week['quotas'].get(k, 0)}/{v}" for k, v in quotas.items())
    plan = core.budget()
    budget, deep_budget = plan["week_min"], plan["deep_min"]
    spent = sum(week["expenses"].values())
    week_line = f"НЕДЕЛЯ: сделано {hm(week['productive_min'])}/{hm(budget)} · глубокая {hm(week['deep_min'])}/{hm(deep_budget)}"
    if quota_text:
        week_line += f" · квоты: {quota_text}"
    if spent:
        week_line += f" · траты {spent:.0f}" + (f" (импульсивные {week['impulse']:.0f})" if week["impulse"] else "")
    lines.append(week_line)
    planned = core.planned_minutes(st.week_start(today), st.week_start(today) + timedelta(days=6))
    load = f"НАГРУЗКА: бюджет {hm(budget)}/нед (глубокая {hm(deep_budget)}) · запланировано {hm(planned)} · пересмотр {plan['next_review']:%d.%m}"
    if plan["auto"]:
        load += " · авто: " + ", ".join(f"{LOAD_LABELS[ch]} {hm(m)}" for ch, m in plan["channels"].items() if m)
    if plan.get("reason"):
        load += f" · последний пересмотр: {plan['reason']}"
    warnings = core.load_check(today)
    if warnings:
        load += "\n  ⚠️ " + "\n  ⚠️ ".join(warnings)
    lines.append(load)
    if not st.templates:
        lines.append("РАСПОРЯДОК: шаблонов дней нет — задачи по распорядку не появляются. Разовая задача или "
                     "напоминание на время — add_task: за 5 минут и в начале придёт сообщение. Предложи собрать распорядок.")

    if autonomy := autonomy_line(status["autonomy"]):
        lines.append("АВТОНОМНОСТЬ:" + autonomy.split(":", 1)[1])
    lines.append(tools.context_line(core))  # навигатор по его инструментам (D62); в 🟥 сюда не доходит — правило №5
    if folder := tools.projects_dir(core):
        lines.append(f"ПРОЕКТЫ: папки и заметки в {folder} — перед советом по проекту прочитай его заметку")

    directives = st.active_directives(today)[:5]
    if directives:
        lines.append("ДИРЕКТИВЫ:\n" + "\n".join(f"  [{d['kind']}/p{d['priority']}] {d['text']}" + (f" — {d['voice_hint']}" if d.get("voice_hint") else "") for d in directives))

    goals = [g for g in st.goals.values() if g.get("status", "active") == "active"]
    main = [g for g in goals if g.get("kind") == "main"] or goals
    if main:
        goal = main[0]
        lines.append(f"ГЛАВНАЯ ЦЕЛЬ: [{goal['id']}] {goal['title']} (зачем: {goal.get('why', '—')})" + (f" · до {goal['deadline']}" if goal.get("deadline") else ""))
        stages = [g for g in goals if g.get("parent_id") == goal["id"]]
        if stages:
            done = sum(1 for g in st.goals.values() if g.get("parent_id") == goal["id"] and g.get("status") == "done")
            nxt = min(stages, key=lambda g: g.get("deadline") or "9999")
            lines.append(f"ЭТАПЫ: {done}/{done + len(stages)} пройдено · следующий: [{nxt['id']}] {nxt['title']}" + (f" до {nxt['deadline']}" if nxt.get("deadline") else ""))
    if st.vault_reports:
        last = max(st.vault_reports)
        lines.append(f"ИСТОРИЯ OBSIDIAN: {len(st.vault_reports)} дневных отчётов с результатами. Последний: "
                     f"{last} — {st.vault_reports[last]['path']}. Для подробностей открой исходный отчёт.")
    competing = sorted((g for g in goals if main and g["id"] != main[0]["id"]
                        and not g.get("parent_id")), key=lambda g: (g.get("deadline") or "9999", g["title"]))[:6]
    if competing:
        lines.append("ДРУГИЕ АКТИВНЫЕ ЦЕЛИ (делят недельный бюджет):")
        for goal in competing:
            details = [goal.get("deadline") and f"до {goal['deadline']}", goal.get("metric")]
            lines.append(f"  [{goal['id']}] {goal['title']}" + "".join(f" · {part}" for part in details if part))
    traits = sorted(st.traits.values(), key=lambda t: -int(t.get("severity", 3)))[:4]
    if traits:
        lines.append("ЧЕРТЫ: " + " · ".join(f"{t['kind']}: {t['title']}" + (f" → {t['counter_strategy']}" if t.get("counter_strategy") else "") for t in traits))
    facts = _facts(st, message, today)
    if facts:
        lines.append("ПАМЯТЬ: " + " · ".join(facts))

    from arvix import initiative

    if found := initiative.patterns(core, today):  # считает код (D59): голова видит, что повторяется, и в разговоре
        lines.append("ПАТТЕРНЫ (повторяется — назови это, если к месту):\n" + "\n".join("  " + initiative.pattern_line(s) for s in found[:3]))
    from arvix import thinking

    lines += thinking.context_lines(core, now)  # D69: привычки, открытые практики, его метод, мыслитель недели
    issues = core.audit()
    if issues and fresh_audit:
        seen = core.store.kv_get(AUDIT_SEEN) or {}
        day = today.isoformat()
        if not GOAL_TALK.search(message):
            issues = [i for i in issues if seen.get(i) != day]
        core.store.kv_set(AUDIT_SEEN, {**{k: v for k, v in seen.items() if v == day}, **{i: day for i in issues}})
    if issues:  # код нашёл несостыковку — модель поднимает её один раз (constitution/critical.md)
        lines.append("ПРОВЕРИТЬ:\n" + "\n".join(f"  ⚠️ {i}" for i in issues))

    recent = []
    for offset, label in ((1, "вчера"), (2, "позавчера")):
        closed = st.days.get(today - timedelta(days=offset))
        if closed and closed.closed and closed.closed.get("total"):
            recent.append(f"{label} {closed.closed['done']}/{closed.closed['total']}")
    yesterday = st.days.get(today - timedelta(days=1))
    if yesterday and yesterday.closed:
        recent.append("разбор вчера: " + ("пройден" if yesterday.debrief else "пропущен"))
    if recent:
        lines.append("ПОСЛЕДНЕЕ: " + " · ".join(recent))

    interview = core.interview_status()
    if interview["answered"] < interview["total"] and interview["next"]:
        block = next(b for b in interview["blocks"] if b["block"] == interview["next"]["block"])
        lines.append(f"ЗНАКОМСТВО: отвечено {interview['answered']}/{interview['total']} — следующий блок «{block['title']}»")
    return "\n".join(lines)
