from arvix.web import api

from tests.test_telegram import BotCase


class ActionIntentTest(BotCase):
    def setUp(self):
        super().setUp()
        self.task = self.core.add_task("Физика", start="18:00", duration_min=45, sphere="learning")

    def test_advice_after_bad_sleep_does_not_move_task_or_start_timer_in_web(self):
        self.brain.answers.append({"reply": "Перенёс на 20:45. Таймер идёт.", "actions": [
            {"type": "defer_task", "task": self.task.id, "start": "20:45"},
            {"type": "start_focus", "task": self.task.id, "minutes": 20},
            {"type": "profile_set", "key": "wake_target", "value": "05:30"},
        ]})
        api.chat("Спал четыре часа. Физику переносить не хочу, просто помоги решить, с чего начать.")(self.bot)
        self.assertEqual(self.core.state.tasks[self.task.id].start, "18:00")
        self.assertIsNone(self.core.store.kv_get("focus"))
        self.assertNotIn("wake_target", self.core.state.profile)
        self.assertEqual(len(self.brain.calls), 1)
        self.assertIn("<action_permissions>", self.brain.calls[0]["raw_prompt"])
        replies = api.messages_view(self.core)
        self.assertNotIn("Перенёс на 20:45", replies[-1]["text"])

    def test_explicit_focus_preserves_other_tasks_and_rejects_extra_reschedule(self):
        self.brain.answers.append({"reply": "Запускаю фокус.", "actions": [
            {"type": "defer_task", "task": self.task.id, "start": "20:45"},
            {"type": "start_focus", "task": self.task.id, "minutes": 15},
            {"type": "add_task", "title": "Математика", "start": "20:30"},
        ]})
        self.text("Запусти фокус по физике на 15 минут, а задачи не переноси.")
        self.assertEqual(self.core.store.kv_get("focus")["minutes"], 15)
        self.assertEqual(self.core.state.tasks[self.task.id].start, "18:00")
        self.assertEqual(len(self.core.state.tasks), 1)

    def test_quoted_command_or_bare_agreement_is_not_permission(self):
        for text in ('Что означает "перенеси физику"?', "Давай.", "Если понадобится, запусти таймер."):
            self.brain.answers.append({"reply": "Готово", "actions": [
                {"type": "defer_task", "task": self.task.id, "start": "20:45"},
                {"type": "start_focus", "task": self.task.id, "minutes": 15},
            ]})
            self.text(text)
            self.assertEqual(self.core.state.tasks[self.task.id].start, "18:00")
            self.assertIsNone(self.core.store.kv_get("focus"))

    def test_advice_does_not_get_consumed_as_pending_task_report(self):
        self.bot.await_set("report", task=self.task.id)
        self.brain.answers.append({"reply": "На каком шаге ты обычно застреваешь?", "actions": []})
        self.text("Просто задай один вопрос. Ничего не записывай.")
        self.assertEqual(self.core.state.tasks[self.task.id].status, "planned")
        self.assertEqual(self.bot.await_get()["kind"], "report")
        self.assertIn("На каком шаге", self.api.last)

    def test_debrief_does_not_move_a_task_based_on_a_suggestion(self):
        self.brain.answers.append({"reply": "Перенёс на 20:45.", "actions": [
            {"type": "defer_task", "task": self.task.id, "start": "20:45"},
        ]})
        self.bot.debrief_answer("Застрял в начале решения. Может быть, завтра получится.")
        self.assertEqual(self.core.state.tasks[self.task.id].start, "18:00")
        self.assertNotIn("Перенёс на 20:45", self.api.last)

    def test_stop_command_does_not_restart_a_timer_or_close_the_task(self):
        self.bot.start_focus(15, self.task.id)
        self.brain.answers.append({"reply": "Останавливаю.", "actions": [
            {"type": "stop_focus"}, {"type": "complete_task", "task": self.task.id},
        ]})
        self.text("Стоп таймер.")
        self.assertIsNone(self.core.store.kv_get("focus"))
        self.assertEqual(self.core.state.tasks[self.task.id].status, "active")


class NaturalRequestsTest(BotCase):
    """Фразы из журнала 05–06.12: Arvix отвечал «уведомление не стоит, поставь будильник» и «папка не создана»,
    потому что фильтр признавал команду только глаголом в начале фразы."""

    def setUp(self):
        super().setUp()
        self.task = self.core.add_task("Физика", start="18:00", duration_min=45, sphere="learning")

    def test_polite_request_for_a_reminder_sets_a_timed_task(self):
        self.brain.answers.append({"reply": "Ставлю на 10:30 завтра.", "actions": [
            {"type": "add_task", "title": "Промт Codex → Claude Code → деплой", "date": "2026-11-03",
             "start": "10:30", "duration_min": 30},
        ]})
        self.text("Спокойной ночи\nА ты можешь поставить уведомление на 10:30")
        tasks = [t for t in self.core.state.tasks.values() if t.title.startswith("Промт")]
        self.assertEqual([(t.local_date.isoformat(), t.start) for t in tasks], [("2026-11-03", "10:30")])

    def test_remind_me_is_permission_for_a_task(self):
        self.brain.answers.append({"reply": "Ставлю.", "actions": [
            {"type": "add_task", "title": "Задеплоить", "start": "19:00", "duration_min": 20},
        ]})
        self.text("Напомни мне сделать одну важную задачу: задеплоить сервер")
        self.assertTrue(any(t.title == "Задеплоить" for t in self.core.state.tasks.values()))

    def test_repeated_request_for_a_note_writes_it(self):
        self.brain.answers.append({"reply": "Создал план.", "actions": [
            {"type": "write_note", "path": "01_Projects/Музыка/Duvet/План.md", "text": "# Duvet\n1. Первая строка"},
        ]})
        self.text("я  же просил тебя сделать в заметках папку проекта Duvet\nи расписать все как достичь этой цели")
        self.assertTrue((self.vault / "01_Projects/Музыка/Duvet/План.md").is_file())

    def test_dictated_request_without_punctuation_counts(self):
        self.brain.answers.append({"reply": "Создал.", "actions": [
            {"type": "write_note", "path": "01_Projects/Музыка/Duvet.md", "text": "# Duvet"},
        ]})
        self.text("Посмотри в папке проекты есть файл Поэтому можешь создать папку чтобы изучать музыку")
        self.assertTrue((self.vault / "01_Projects/Музыка/Duvet.md").is_file())

    def test_polite_request_under_a_condition_is_not_permission(self):
        for text in ("Если сможешь перенести физику, будет хорошо", "Можешь не переносить физику?"):
            self.brain.answers.append({"reply": "Перенёс.", "actions": [
                {"type": "defer_task", "task": self.task.id, "start": "20:45"},
            ]})
            self.text(text)
            self.assertEqual(self.core.state.tasks[self.task.id].start, "18:00")

    def test_request_during_debrief_is_not_taken_as_the_debrief_answer(self):
        self.bot.await_set("debrief")
        self.brain.answers.append({"reply": "Поставил на завтра 10:30.", "actions": [
            {"type": "add_task", "title": "Деплой", "date": "2026-11-03", "start": "10:30", "duration_min": 30},
        ]})
        self.text("Напомни мне завтра в 10:30 скопировать промт и задеплоить")
        self.assertTrue(any(t.title == "Деплой" for t in self.core.state.tasks.values()))
        self.assertFalse(self.core.state.day(self.core.today()).debrief)
        self.assertEqual(self.bot.await_get()["kind"], "debrief")
        self.assertNotIn("Итог сохранил", self.api.last)

    def test_second_save_press_right_after_saving_is_silent(self):
        from arvix.telegram.bot import SCHEDULE_SAVED

        self.core.store.kv_set(SCHEDULE_SAVED, self.core.now().timestamp())
        sent = len(self.api.sent)
        self.press("s:save")
        self.assertEqual(len(self.api.sent), sent)
