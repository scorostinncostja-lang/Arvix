import shutil
import subprocess
import threading
from urllib.request import urlopen
from unittest.mock import patch

from arvix.context import build_context
from arvix.core import ArvixError
from arvix.pace import estimate
from arvix.telegram.bot import Bot
from arvix.web.hub import Hub
from arvix.web.server import Server, WebApp, make_handler
from arvix.worksheet import render
from tests.helpers import ArvixCase
from tests.test_telegram import FakeAPI, FakeBrain, OWNER


class CoachTests(ArvixCase):
    def test_blocks_survive_restart_and_respect_edits(self):
        path = self.vault / "Автор.md"
        path.write_text("# Автор\n")
        self.core.write_block("Автор.md", "setup", "первая запись")
        self.core.close()
        self.core = self.make_core()
        self.core.write_block("Автор.md", "setup", "вторая запись")
        self.assertEqual(path.read_text(), "# Автор\n\nвторая запись\n")
        path.write_text("# Автор\n\nмой новый текст\n")
        with self.assertRaises(ArvixError):
            self.core.write_block("Автор.md", "setup", "третья запись")
        self.assertIn("мой новый текст", path.read_text())

    def test_migration_preserves_legacy_body(self):
        path = self.vault / "Old.md"
        path.write_text("до\n%% arvix:setup %%\nмой текст\n%% /arvix:setup %%\nпосле\n")
        self.core.write_block("Old.md", "setup", "обновление")
        self.core.write_block("Old.md", "setup", "новее")
        self.assertEqual(path.read_text(), "до\nмой текст\n\nновее\nпосле\n")

    def test_pace_shares_a_single_budget(self):
        out = estimate(self.core, "2026-11-03 120 Математика\n2026-11-02 30 Гитара")
        self.assertIn("60 мин/день", out)
        self.assertIn("Всего до воскресенья: 150 мин", out)

    def test_lesson_rejects_note_and_delivers_pdf(self):
        api, brain = FakeAPI(), FakeBrain()
        bot = Bot(self.core, api, brain, OWNER)
        brain.answers.append({"reply": "Напиши свою мысль.", "actions": [
            {"type": "write_note", "path": "Математика.md", "text": "готовый ответ"}]})
        bot.on_command("/learn Уравнения")
        self.assertFalse((self.vault / "Математика.md").exists())
        self.assertIn("Режим обучения", brain.calls[0]["raw_prompt"])
        brain.answers.append({"exercises": ["Найди корень уравнения 3x = 12."]})
        with patch.object(api, "upload", create=True) as upload:
            bot.on_command("/worksheet")
        document = upload.call_args.args[1]["document"]
        self.assertEqual(document[2], "application/pdf")
        self.assertTrue(document[1].startswith(b"%PDF-"))
        bot.on_text("Итог занятия 2 из 3, ошибка в знаке")
        self.assertIn("Следующее повторение", api.last)
        self.assertEqual(self.core.state.study_focus["уравнения"]["score"]["correct"], 2)
        bot.on_command("/learn стоп")
        self.assertIsNone(self.core.store.kv_get("lesson_topic"))

    def test_natural_lesson_resumes_with_own_attempt_after_restart(self):
        api, brain = FakeAPI(), FakeBrain()
        brain.answers.append({"reply": "Какой переход труднее?", "actions": []})
        task = self.core.add_task("Задача по математике")
        bot = Bot(self.core, api, brain, OWNER)
        bot.await_set("report", task=task.id)
        bot.on_text("Научи меня играть на гитаре")
        self.assertIsNone(bot.await_get())
        self.assertIn("Какой переход труднее", api.last)
        self.core.close()
        self.core = self.make_core()
        brain.answers.append({"reply": "Попробуй сменить аккорд на четыре счёта.", "actions": []})
        bot = Bot(self.core, api, brain, OWNER)
        bot.on_text("Я сыграл Am, но не успеваю поставить C.")
        self.assertIn("играть на гитаре", brain.calls[-1]["raw_prompt"])
        self.assertIn("четыре счёта", api.last)
        brain.answers.append({"reply": "Готово.", "actions": [
            {"type": "complete_task", "id": task.id, "report": "Решил два примера."}]})
        bot.on_text("Решил два примера.")
        self.assertTrue(self.core.state.tasks[task.id].is_open)
        bot.on_text("Закончи занятие")
        self.assertIsNone(self.core.store.kv_get("lesson_topic"))

    def test_other_goals_inform_tradeoffs_in_normal_mode(self):
        self.core.set_goal("Экзамен", why="Аттестат", deadline="2027-05-20")
        self.core.set_goal("Гитара", why="Выступление", deadline="2027-06-01", metric="Одна песня")
        context = build_context(self.core, gentle=False)
        self.assertIn("Гитара · до 2027-06-01 · Одна песня", context)
        self.assertNotIn("ДРУГИЕ АКТИВНЫЕ ЦЕЛИ", build_context(self.core, gentle=True))

    def test_web_starts_and_serves_app(self):
        app = WebApp(self.core.cfg, Hub(), core=self.core)
        with Server(("127.0.0.1", 0), make_handler(app)) as server:
            thread = threading.Thread(target=server.serve_forever)
            thread.start()
            try:
                with urlopen(f"http://127.0.0.1:{server.server_port}/", timeout=5) as response:
                    self.assertEqual(response.status, 200)
                    self.assertIn(b"<html", response.read().lower())
            finally:
                server.shutdown()
                thread.join()

    def test_pdf_text_and_pages(self):
        pdf = render("Алгебра", ["Первое упражнение", "Второе упражнение"])
        if shutil.which("pdftotext"):
            extracted = subprocess.run(["pdftotext", "-", "-"], input=pdf, capture_output=True, check=True).stdout.decode()
            self.assertIn("Первое упражнение", extracted)
            self.assertIn("Второе упражнение", extracted)
            self.assertEqual(extracted.count("\f"), 2)
        with self.assertRaises(ValueError):
            render("Тема", [])
