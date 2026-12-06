import shutil
from datetime import date

from arvix import ink
from arvix.core import ArvixError, NoteConflict
from arvix.note_trash import apply_receipts
from arvix.vault import sha
from arvix.vault_recovery import recover, report_metrics
from arvix.web import api
from tests.test_telegram import BotCase
from tests.test_ink import png, stroke


class VaultReturnTest(BotCase):
    def test_move_keeps_dark_pages_and_removes_old_replica(self):
        n = ink.create(self.core, "Inbox", "Физика")
        page = {"bg": "dark-lines", "strokes": [stroke(2, 3)]}
        ink.save(self.core, n["path"], n["rev"], [page], {"0": png()})
        view = api.note_view(self.core, n["path"])
        replica = self.tmp / "replica"
        shutil.copytree(self.vault, replica)
        moved = api.note_move(n["path"], "Учёба/Физика", view["sha"])(self.bot)
        self.assertEqual(ink.view(self.core, moved["path"])["pages"], [page])
        self.assertEqual(moved["ink"]["pages"], 1)
        self.assertNotIn(n["path"], self.core.state.ink)
        shutil.copytree(self.vault / ".arvix-deletions", replica / ".arvix-deletions", ignore=shutil.ignore_patterns("applied"))
        apply_receipts(replica)
        self.assertFalse((replica / n["path"]).exists())
        self.assertFalse((self.vault / n["path"]).exists())
        self.assertEqual(self.core.state.ink[moved["path"]]["dir"], n["dir"])

    def test_move_rejects_stale_collision_and_private_paths(self):
        for path, text in (("x.md", "old"), ("dst/x.md", "other")):
            self.core.save_note(path, text, base_sha=None)
        with self.assertRaises(NoteConflict):
            self.core.move_note("x.md", "new", base_sha=sha("wrong"))
        for folder in ("dst", "../escape", ".trash", ""):
            with self.assertRaises(ArvixError):
                self.core.move_note("x.md", folder, base_sha=sha("old"))
        self.assertEqual((self.vault / "x.md").read_text(), "old")
        self.assertEqual((self.vault / "dst/x.md").read_text(), "other")

    def test_review_and_idempotent_recovery(self):
        day = date(2026, 10, 4)
        rel = self.core.vault.daily_path(day)
        self.core.save_note(rel, "%% arvix:день %%\nСделано 2 из 2 (30 %).\nГлубокая работа 26м из 1ч30м; сон 8ч02м.\n%% /arvix:день %%", base_sha=None)
        self.core.save_note("habits.md", "Goal and evidence", base_sha=None)
        plan = {"goals": [{"key":"sport", "title":"Спорт", "why":"Регулярность", "path":"habits.md"}]}
        self.assertIn("Goal and evidence", self.bot.notes_block("Посмотри всё хранилище"))
        preview = recover(self.core, plan, self.core.today())
        self.assertFalse(self.core.state.vault_reports)
        self.assertEqual(recover(self.core, plan, self.core.today(), True), preview)
        again = recover(self.core, plan, self.core.today(), True)
        self.assertEqual((again["reports"], again["goals"]), (0, 0))
        row = api.history_day(self.core, day)
        self.assertEqual((row["completion"], row["deep_min"], row["sleep_min"]), (30, 26, 482))
        self.assertFalse(self.core.state.tasks_on(day))
        self.assertEqual(report_metrics("# План\n- [ ] спорт\nfocus_minutes: 0"), {})
