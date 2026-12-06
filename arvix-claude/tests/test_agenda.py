"""Повестка, проверки раз в день, приветствие и заметка целиком — по журналу 04–06.12:
«Привет» → «Чем займёмся?», хвост про цели в каждом ответе, «сам файл я не открыл»."""

from arvix.context import agenda, build_context
from arvix.prompt import voice_prompt

from tests.helpers import moscow
from tests.test_telegram import BotCase


class AgendaTest(BotCase):
    def test_no_schedule_is_named_and_reminders_are_not_denied(self):
        self.assertIn("распорядка нет", " ".join(agenda(self.core)))
        text = build_context(self.core)
        self.assertNotIn("напоминания не создаются", text)
        self.assertIn("add_task", text)

    def test_next_late_and_loose_tasks(self):
        self.core.add_task("Письмо в школу", start="09:00", duration_min=30)
        self.core.add_task("Физика", start="19:00", duration_min=45)
        self.core.add_task("Гитара", duration_min=15)
        todo = " | ".join(agenda(self.core))  # сейчас 10:00
        self.assertIn("время вышло, не отмечено: 09:00 Письмо в школу", todo)
        self.assertIn("следующее: 19:00 Физика (через 9ч00м)", todo)
        self.assertIn("без времени: Гитара", todo)
        self.assertIn("ПОВЕСТКА", build_context(self.core))

    def test_evening_shows_the_first_block_of_tomorrow_from_the_template(self):
        self.core.set_template([1], "study", [
            {"start": "08:30", "duration": 330, "title": "Школа", "fixed": True},
            {"start": "15:30", "duration": 25, "title": "Письмо в приёмную"},
        ])  # сегодня пн, задач нет; вторник — из шаблона, школа — занятое время, не дело
        self.assertIn("завтра первое: 15:30 Письмо в приёмную", " ".join(agenda(self.core)))

    def test_close_goal_deadline(self):
        self.core.set_goal("Подать заявку", why="поступить", kind="main", deadline="2026-11-09", metric="заявка отправлена")
        self.assertIn("срок близко: «Подать заявку» — через 7 дн", " ".join(agenda(self.core)))

    def test_red_mode_has_no_agenda(self):
        self.core.add_task("Физика", start="19:00", duration_min=45)
        self.core.sos(True)
        self.assertNotIn("ПОВЕСТКА", build_context(self.core))


class AuditOnceTest(BotCase):
    def setUp(self):
        super().setUp()
        self.core.set_goal("Выучить английский", why="учёба", kind="yearly")  # без срока и метрики → ПРОВЕРИТЬ

    def test_conversation_sees_each_issue_once_a_day(self):
        first = voice_prompt(self.core, message="Привет")[1]
        second = voice_prompt(self.core, message="Что по физике?")[1]
        self.assertIn("ПРОВЕРИТЬ", first)
        self.assertNotIn("ПРОВЕРИТЬ", second)
        self.assertIn("ПРОВЕРИТЬ", voice_prompt(self.core, message="Какие сроки у целей?")[1])
        self.at(moscow(2026, 11, 3, 10, 0))
        self.assertIn("ПРОВЕРИТЬ", voice_prompt(self.core, message="Привет")[1])

    def test_analyst_context_still_sees_everything(self):
        voice_prompt(self.core, message="Привет")
        self.assertIn("ПРОВЕРИТЬ", build_context(self.core))


class GreetingTest(BotCase):
    def test_codex_greeting_gets_the_agenda_not_an_empty_prompt(self):
        self.brain.provider = "codex"
        self.core.add_task("Физика", start="19:00", duration_min=45)
        self.brain.answers.append({"reply": "Привет. В 19:00 физика.", "actions": []})
        self.text("Привет")
        call = self.brain.calls[-1]
        self.assertIn("следующее: 19:00 Физика", call["raw_prompt"])
        self.assertIn("Не спрашивай «чем займёмся?»", call["raw_system"])

    def test_codex_greeting_in_red_has_no_tasks(self):
        self.brain.provider = "codex"
        self.core.add_task("Физика", start="19:00", duration_min=45)
        self.core.sos(True)
        self.brain.answers.append({"reply": "Привет.", "actions": []})
        self.text("Привет")
        call = self.brain.calls[-1]
        self.assertNotIn("Физика", call["raw_prompt"])
        self.assertIn("не призывай к продуктивности", call["raw_system"])


class NoteBodyTest(BotCase):
    def test_named_note_goes_into_the_prompt_whole(self):
        self.core.cfg.raw["vault"] = str(self.vault)
        folder = self.vault / "01_Projects"
        folder.mkdir()
        (folder / "bôa — Duvet (Acoustic).md").write_text("# Duvet\nКуплет: Am F C G\n" + "строка\n" * 50, encoding="utf-8")
        block = self.bot.notes_block("Посмотри в папке проекты заметку Duvet")
        self.assertIn('<note path="01_Projects/bôa — Duvet (Acoustic).md">', block)
        self.assertIn("Куплет: Am F C G", block)
