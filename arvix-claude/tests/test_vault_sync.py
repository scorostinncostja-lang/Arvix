"""Двусторонняя синхронизация ноутбук ⇄ сервер (deploy/vault-sync.sh) без rsync: те же шаги на двух папках.

До 06.12 заметка, перемещённая или удалённая прямо в Obsidian, возвращалась со старого места через 2 минуты:
квитанции писали только перемещение и удаление через приложение."""

import shutil
import tempfile
import unittest
from pathlib import Path

from arvix.note_trash import apply_receipts, detect, remember
from arvix.vault import VaultError

RECEIPTS = ".arvix-deletions"
SKIP = shutil.ignore_patterns(".trash", ".arvix-deletions")


def rsync_update(src: Path, dst: Path) -> None:
    """rsync -au без --delete: копирует то, чего нет или что новее; ничего не удаляет."""
    for path in src.rglob("*"):
        rel = path.relative_to(src)
        if not path.is_file() or rel.parts[0] in (".trash", RECEIPTS):
            continue
        target = dst / rel
        if not target.exists() or path.stat().st_mtime > target.stat().st_mtime:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)


def exchange_receipts(a: Path, b: Path) -> None:
    for src, dst in ((a, b), (b, a)):
        (dst / RECEIPTS).mkdir(exist_ok=True)
        for receipt in (src / RECEIPTS).glob("*.json"):
            if not (dst / RECEIPTS / receipt.name).exists():
                shutil.copy2(receipt, dst / RECEIPTS / receipt.name)


def sync(laptop: Path, server: Path) -> None:
    """Порядок шагов — как в deploy/vault-sync.sh."""
    detect(laptop)
    detect(server)
    exchange_receipts(laptop, server)
    apply_receipts(laptop)
    apply_receipts(server)
    rsync_update(server, laptop)
    rsync_update(laptop, server)
    remember(laptop)
    remember(server)


class VaultSyncTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="arvix-sync-"))
        self.laptop, self.server = self.tmp / "laptop", self.tmp / "server"
        for root in (self.laptop, self.server):
            (root / ".obsidian").mkdir(parents=True)
        (self.laptop / "Inbox").mkdir()
        (self.laptop / "Inbox" / "Идея.md").write_text("# Идея\nтекст", encoding="utf-8")
        sync(self.laptop, self.server)  # первый прогон: только запоминает
        self.assertTrue((self.server / "Inbox" / "Идея.md").is_file())

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def notes(self, root: Path) -> list[str]:
        return sorted(str(p.relative_to(root)) for p in root.rglob("*.md")
                      if p.relative_to(root).parts[0] not in (".trash", RECEIPTS, ".obsidian"))

    def test_move_in_obsidian_does_not_leave_a_duplicate(self):
        (self.laptop / "Проекты").mkdir()
        (self.laptop / "Inbox" / "Идея.md").rename(self.laptop / "Проекты" / "Идея.md")
        sync(self.laptop, self.server)
        sync(self.laptop, self.server)
        self.assertEqual(self.notes(self.laptop), ["Проекты/Идея.md"])
        self.assertEqual(self.notes(self.server), ["Проекты/Идея.md"])

    def test_delete_in_obsidian_stays_deleted(self):
        (self.laptop / "Inbox" / "Идея.md").unlink()
        sync(self.laptop, self.server)
        self.assertEqual(self.notes(self.laptop), [])
        self.assertEqual(self.notes(self.server), [])
        self.assertEqual(len(list((self.server / ".trash").glob("*.md"))), 1)  # не стёрто — в корзине

    def test_note_edited_on_the_other_side_survives_as_a_conflict(self):
        (self.server / "Inbox" / "Идея.md").write_text("# Идея\nправка с телефона", encoding="utf-8")
        (self.laptop / "Inbox" / "Идея.md").unlink()
        sync(self.laptop, self.server)
        survived = [p for p in self.notes(self.server) if "конфликт удаления" in p]
        self.assertEqual(len(survived), 1)
        self.assertIn("правка с телефона", (self.server / survived[0]).read_text(encoding="utf-8"))

    def test_mass_disappearance_stops_the_sync(self):
        for i in range(30):
            (self.laptop / f"n{i}.md").write_text(f"заметка {i}", encoding="utf-8")
        sync(self.laptop, self.server)
        for i in range(30):
            (self.laptop / f"n{i}.md").unlink()
        with self.assertRaises(VaultError):
            detect(self.laptop)
        self.assertEqual(len(self.notes(self.server)), 31)
