"""Estimate the shared load of goals from remaining work and calendar deadlines."""
import math
from datetime import date, timedelta


def estimate(core, request: str) -> str:
    today = core.today()
    start = today - timedelta(days=today.weekday())
    end = start + timedelta(days=6)
    remaining = max(0, core.budget()["week_min"] - core.planned_minutes(start, end))
    lines = []
    demand = 0
    for goal in request.splitlines():
        try:
            deadline, minutes, title = goal.split(maxsplit=2)
            due = date.fromisoformat(deadline)
            effort = int(minutes)
            days = (due - today).days + 1
            if days < 1 or effort <= 0:
                raise ValueError
        except ValueError:
            return "Для каждой цели укажи на отдельной строке будущую дату (или сегодня), оставшиеся минуты и название. Например: /pace 2027-05-20 900 Математика"
        per_day = math.ceil(effort / days)
        share = math.ceil(effort * min(days, (end - today).days + 1) / days)
        demand += share
        lines.append(f"{title} · до {due:%d.%m.%Y}: около {per_day} мин/день, {share} мин до воскресенья.")
    if not lines:
        return "Формат: /pace ГГГГ-ММ-ДД оставшиеся_минуты цель. Несколько целей — с новой строки."
    lines.append(f"Всего до воскресенья: {demand} мин. Остаток недельного бюджета сверх записанных задач: {remaining} мин.")
    if demand > remaining:
        lines.append(f"Дефицит {demand - remaining} мин. Выбери, какой блок перенести, уменьшить объём или сдвинуть срок.")
    lines.append("Расчёт предполагает практику каждый день. Указывай только работу сверх уже запланированной. После занятия уточни остаток по фактическому времени.")
    return "\n".join(lines)
