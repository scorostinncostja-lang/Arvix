"""Recover reviewed goals and dated report summaries without inventing task events.

python -m arvix.vault_recovery --before YYYY-MM-DD [--apply] < reviewed-plan.json
The private plan contains goals (key, optional parent key, path, title and goal fields)
and facts (path, text, topic). No personal content is shipped with Arvix.
"""
import argparse
import json
import re
from datetime import date

from arvix.core import Core
from arvix.vault import parse_frontmatter


def report_metrics(text):
    """Only parse the author's results section and generated end-of-day block."""
    metrics = {}
    block = re.search(r"^%% arvix:день %%\s*\n(.*?)^%% /arvix:день %%", text, re.M | re.S)
    summary = block[1] if block else ""
    section = re.search(r"^## Сделано \+ доказательство[^\n]*\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    evidence = section[1] if section else ""
    if m := re.search(r"^Сделано (\d+) из (\d+) \((\d+)\s*%\)", summary, re.M):
        metrics.update(done=int(m[1]), total=int(m[2]), completion=int(m[3]))
    elif m := re.search(r"^- Засчитано (\d+) из (\d+)", evidence, re.M):
        done, total = map(int, m.groups())
        metrics.update(done=done, total=total, completion=round(done * 100 / total) if total else None)
    for label, key in (("Глубокая работа", "deep_min"), ("сон", "sleep_min")):
        m = re.search(r"(?:^|; )" + label + r" (?:(\d+)ч)?(\d+)м", summary, re.I | re.M)
        if m:
            metrics[key] = int(m[1] or 0) * 60 + int(m[2])
    if m := re.search(r"(?:^|; )фокус: (\d+) сесс", summary, re.I | re.M):
        metrics["focus"] = int(m[1])
    minutes = str(parse_frontmatter(text).get("focus_minutes", ""))
    if minutes.isdecimal() and int(minutes) > 0:
        metrics["focus_minutes"] = int(minutes)
    if m := re.search(r"^- (\S[^\n]*)", evidence, re.M):
        metrics["excerpt"] = m[1][:360]
    return metrics


def recover(core, plan, before, apply=False):
    vault = core.vault
    docs = {vault.rel(p): p.read_text(encoding="utf-8") for p in vault.files()
            if p.is_file() and not p.is_symlink()}
    counts = dict(notes=len(docs), goals=0, facts=0, reports=0, profile=0)
    reports = {}
    for path, text in docs.items():
        try:
            d = date.fromisoformat(path.rsplit("/", 1)[-1].removesuffix(".md"))
        except ValueError:
            continue
        if d >= before or path != vault.daily_path(d):
            continue
        if metrics := report_metrics(text):
            reports[d.isoformat()] = dict(metrics, path=path)
    entries = [*plan.get("goals", []), *plan.get("facts", []), *plan.get("profile", [])]
    for entry in entries:
        if entry["path"] not in docs:
            raise ValueError(f'Нет заметки-источника: {entry["path"]}')
    with core.tx():
        for field in plan.get("profile", []):
            if field["key"] not in core.state.profile:
                counts["profile"] += 1
                if apply:
                    core.profile_set(field["key"], field["value"], source="obsidian")
        for day, report in sorted(reports.items()):
            if core.state.vault_reports.get(day) != report:
                counts["reports"] += 1
                if apply:
                    core.emit("vault_report_imported", {"date": day, "report": report}, source="obsidian")
        ids = {}
        for goal in plan.get("goals", []):
            prior = next((g for g in core.state.goals.values() if g["title"] == goal["title"]), None)
            if prior:
                ids[goal["key"]] = prior["id"]
                continue
            parent = ids[goal["parent"]] if goal.get("parent") else None
            counts["goals"] += 1
            kwargs = {k: goal[k] for k in ("why", "kind", "metric", "deadline", "sphere") if k in goal}
            ids[goal["key"]] = core.set_goal(goal["title"], parent_id=parent, source="obsidian", **kwargs) if apply else goal["key"]
        existing = {v["fact"] for v in core.state.facts.values()}
        for entry in plan.get("facts", []):
            fact = f'{entry["text"]} [[{entry["path"].removesuffix(".md")}]]'
            if fact not in existing:
                counts["facts"] += 1
                if apply:
                    core.remember(entry.get("topic", "history"), fact, source="obsidian")
                existing.add(fact)
    return counts


if __name__ == "__main__":
    import sys
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before", required=True, type=date.fromisoformat)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    core = Core()
    try:
        print(json.dumps(recover(core, json.load(sys.stdin), args.before, args.apply)))
    finally:
        core.close()
