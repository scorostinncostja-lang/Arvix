from base64 import b64encode
from datetime import timedelta

from arvix import study_course, worksheet
from arvix.core import ArvixError
from arvix.state import State
from arvix.telegram.bot import Bot
from tests.helpers import ArvixCase
from tests.test_telegram import FakeAPI, FakeBrain, OWNER


TITLE = "График пути"
STEP = {"title": "Скорость по наклону", "exercise": "За 2 часа пройдено 8 км. Найди скорость.",
        "criterion": "Могу определить скорость по расстоянию и времени", "minutes": 20,
        "source": "График пути.md", "locator": "Наклон"}


def feedback(passed=False, question=""):
    return {"passed": passed, "evidence": "Показал деление расстояния на время." if passed else "Перепутал делимое.",
            "hint": "" if passed else "Посмотри, какая величина в числителе.", "question": question,
            "source": "График пути.md", "locator": "Наклон"}


class CourseTest(ArvixCase):
    def setUp(self):
        super().setUp()
        self.brain = FakeBrain()
        self.bot = Bot(self.core, FakeAPI(), self.brain, OWNER)
        (self.vault / "График пути.md").write_text("# Наклон\nСкорость определяется наклоном линии.", encoding="utf-8")

    def send(self, action, **data):
        version = study_course.view(self.core, TITLE)["revision"]
        return study_course.prepare(self.bot, {"action": action, "topic": TITLE, "revision": version, **data})

    def setup_course(self, days=8):
        self.send("configure", goal="Проверяю графики без подсказок", level="Читаю точки графика", minutes=25,
                  deadline=(self.core.today() + timedelta(days=days)).isoformat())

    def finish_job(self, job, answer):
        brain, work = job
        brain.answers.append(answer)
        result = study_course.ask(brain, work)
        study_course.apply(self.core, work, result)
        return study_course.view(self.core, TITLE)["course"]

    def route(self, steps=None, days=8):
        self.setup_course(days)
        self.send("attach", path="График пути.md")
        result, job = self.send("plan")
        self.assertTrue(result["pending"])
        self.assertEqual(self.brain.calls, [], "подготовка не блокирует очередь вызовом модели")
        return self.finish_job(job, {"steps": steps or [STEP]})

    def test_full_learning_cycle_links_plan_and_preserves_attempts(self):
        initial = self.route()
        self.assertIn("Скорость определяется", self.brain.calls[0]["raw_prompt"])
        self.assertEqual(initial["steps"][0]["source"], "График пути.md")
        course = self.send("schedule")[0]["course"]
        task_id = course["tasks"][0]["id"]
        self.assertIn(f"goal:{course['goal_id']}", self.core.state.tasks[task_id].tags)
        pdf = self.send("worksheet")[0]["course"]["sheet"]
        self.assertTrue(self.core.vault.resolve(pdf).read_bytes().startswith(b"%PDF-"))
        self.assertEqual(pdf, self.send("worksheet")[0]["course"]["sheet"])
        photo = b64encode(b"\xff\xd8\xfftest").decode()
        _, first = self.send("attempt", text="2 / 8", photo=photo)
        still = self.finish_job(first, feedback())
        self.assertEqual(still["stage"], "practice")
        self.assertEqual(still["exercise"], STEP["exercise"])
        self.assertTrue(still["turns"][0]["photo"].endswith(".jpg"))
        self.assertIsNotNone(self.brain.calls[-1]["image"])
        with self.assertRaises(ArvixError):
            self.send("reflection", text="Я уже всё знаю и запомнил")
        _, second = self.send("attempt", text="8 / 2 = 4 км/ч")
        transfer = self.finish_job(second, feedback(True, "Какова скорость: 15 км за 3 часа?"))
        self.assertEqual(transfer["stage"], "transfer")
        self.assertNotEqual(transfer["exercise"], STEP["exercise"])
        self.assertTrue(self.core.state.tasks[task_id].is_open)
        _, third = self.send("attempt", text="15 / 3 = 5 км/ч")
        reflection = self.finish_job(third, feedback(True))
        self.assertEqual(reflection["stage"], "reflection")
        self.assertEqual(len(reflection["turns"]), 3)
        done = self.send("reflection", text="Делю километры на часы, проверяю единицы.", save_note=True)[0]["course"]
        self.assertEqual(done["stage"], "done")
        self.assertFalse(self.core.state.tasks[task_id].is_open)
        self.assertIn("Делю километры", self.core.vault.read(done["reflection_path"]))
        replay = State.rebuild(self.core.store.read(0)).study_focus["график пути"]
        self.assertEqual(replay["course"]["turns"], done["turns"])
        self.assertIsNotNone(replay["review_due"])

    def test_pdf_source_uses_real_pages(self):
        self.setup_course()
        pdf = worksheet.render(TITLE, ["Скорость равна пути, делённому на время."])
        status = study_course.view(self.core, TITLE)
        result = study_course.upload(self.core, TITLE, status["revision"], pdf, "Учебник.pdf", 1)
        source = result["course"]["sources"][0]["path"]
        _, plan = self.send("plan")
        course = self.finish_job(plan, {"steps": [{**STEP, "source": source, "locator": "стр. 1"}]})
        self.assertIn("Скорость равна пути", self.brain.calls[-1]["raw_prompt"])
        self.assertEqual(course["steps"][0]["source"], source)

    def test_excess_work_is_rejected_without_writing_any_goal_or_task(self):
        self.route([STEP, {**STEP, "title": "Новый навык"}], days=0)
        with self.assertRaisesRegex(ArvixError, "не помещается"):
            self.send("schedule")
        self.assertEqual(self.core.state.goals, {})
        self.assertEqual(self.core.state.tasks, {})

    def test_job_failure_preserves_work_and_stale_results_cannot_advance(self):
        self.route()
        _, old = self.send("attempt", text="8/2")
        with self.assertRaisesRegex(ArvixError, "ещё идёт"):
            self.send("attempt", text="4")
        self.at(self.core.now() + study_course.LEASE)
        status = study_course.view(self.core, TITLE)
        self.assertFalse(status["pending"])
        self.assertEqual(status["course"]["last_input"]["text"], "8/2")
        _, new = self.send("attempt", text="4 км/ч, так как 8/2")
        study_course.apply(self.core, old[1], feedback(True, "Старый вопрос"))
        self.assertTrue(study_course.view(self.core, TITLE)["pending"])
        study_course.apply(self.core, new[1], None, "Модель недоступна")
        saved = study_course.view(self.core, TITLE)["course"]
        self.assertEqual(saved["stage"], "practice")
        self.assertEqual(saved["last_input"]["text"], "4 км/ч, так как 8/2")
        self.assertIn("недоступна", saved["error"])

    def test_invalid_grade_cannot_duplicate_exercise_as_transfer(self):
        self.route()
        _, job = self.send("attempt", text="8 / 2 = 4")
        course = self.finish_job(job, feedback(True, STEP["exercise"]))
        self.assertEqual(course["stage"], "practice")
        self.assertEqual(course["last_input"]["text"], "8 / 2 = 4")
        self.assertEqual(course["turns"], [])
