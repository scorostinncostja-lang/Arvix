"""D69: мышление — практики, привычки по одной, «сам → пауза → вернись», перерывы, гипотезы и личный метод.

Всё считает код: что предложить сегодня, держится ли привычка, когда напомнить вернуться, точность прогнозов.
Голова в этих путях не вызывается (FakeBrain.calls пуст), кроме ретро, которое предлагает правило метода."""

from datetime import timedelta

from arvix import thinking
from arvix.core import ArvixError
from arvix.prompt import system_prompt
from arvix.state import State
from arvix.web import api as web_api

from tests.helpers import moscow
from tests.test_no_game import GAME
from tests.test_telegram import BotCase


class PracticeCoreTest(BotCase):
    def test_transfer_from_one_form_is_saved_in_own_words_and_survives_restart(self) -> None:
        e = thinking.start(self.core, "transfer", topic="Математика ОГЭ: №20",
                           answers={"where": "делить расходы на поездку поровну", "limit": "когда доли неравные"}, finish=True)
        self.assertEqual(e["outcome"], "done")
        self.assertEqual(e["filled_day"], "2026-11-02")
        note = (self.vault / e["note_path"]).read_text(encoding="utf-8")
        self.assertIn("делить расходы на поездку поровну", note)
        self.assertIn("Математика ОГЭ: №20", note)
        rebuilt = State.rebuild(self.core.store.read())
        self.assertEqual(rebuilt.thinking[e["id"]]["answers"], self.core.state.thinking[e["id"]]["answers"])
        self.assertEqual(rebuilt.thinking[e["id"]]["outcome"], "done")
        self.assertEqual(self.brain.calls, [])

    def test_required_words_and_unknown_kind_are_refused(self) -> None:
        with self.assertRaises(ArvixError):
            thinking.start(self.core, "lecture")
        e = thinking.start(self.core, "transfer")
        with self.assertRaises(ArvixError):
            thinking.answer(self.core, e["id"], "where", "да")  # одно слово — не мысль
        with self.assertRaises(ArvixError):
            thinking.close(self.core, e["id"])  # обязательное не заполнено

    def test_cycle_needs_own_first_move_before_pause_and_second(self) -> None:
        e = thinking.start(self.core, "cycle", prompt="задача про два поезда")
        with self.assertRaises(ArvixError):
            thinking.pause(self.core, e["id"], 10)
        with self.assertRaises(ArvixError):
            thinking.answer(self.core, e["id"], "second", "теперь вижу ошибку")
        thinking.answer(self.core, e["id"], "first", "скорость сближения — сумма скоростей")
        e = thinking.pause(self.core, e["id"], 10)
        self.assertEqual(e["pause_until"][11:16], "10:10")
        self.assertEqual(thinking.returns_due(self.core, moscow(2026, 11, 2, 10, 5)), [])
        self.assertEqual([x["id"] for x in thinking.returns_due(self.core, moscow(2026, 11, 2, 10, 11))], [e["id"]])
        self.assertEqual(thinking.returns_due(self.core, moscow(2026, 11, 2, 11, 30)), [])  # поздно — уже не «вернись»

    def test_hypothesis_waits_for_its_date_and_feeds_calibration(self) -> None:
        e = thinking.start(self.core, "hypothesis", answers={
            "claim": "вечером решаю хуже, чем утром", "counter": "вечерний пробник не хуже утреннего",
            "confidence": "80 %", "check": "через неделю"}, finish=True)
        self.assertIsNone(e.get("outcome"))  # заполнена, но ждёт срока
        self.assertEqual(e["answers"]["confidence"], "80")
        self.assertEqual(e["answers"]["check"], "2026-11-09")
        self.assertEqual(thinking.due_checks(self.core, self.core.today()), [])
        self.at(moscow(2026, 11, 9, 18, 0))
        due = thinking.due_checks(self.core, self.core.today())
        self.assertEqual([x["id"] for x in due], [e["id"]])
        with self.assertRaises(ArvixError):
            thinking.close(self.core, e["id"], result="maybe")
        thinking.close(self.core, e["id"], result="no")
        cal = thinking.calibration(self.core)
        self.assertEqual((cal["n"], cal["hits"], cal["confidence"]), (1, 0, 80))
        self.assertAlmostEqual(cal["brier"], 0.64)

    def test_check_date_and_percent_are_validated(self) -> None:
        e = thinking.start(self.core, "hypothesis")
        for bad in ("вчера", "2025-01-01", "через 500 дней"):
            with self.assertRaises(ArvixError):
                thinking.answer(self.core, e["id"], "check", bad)
        with self.assertRaises(ArvixError):
            thinking.answer(self.core, e["id"], "confidence", "100")
        self.assertEqual(thinking.answer(self.core, e["id"], "check", "15.11")["answers"]["check"], "2026-11-15")

    def test_dump_goes_to_inbox(self) -> None:
        e = thinking.start(self.core, "dump", answers={"dump": "купить тетрадь\nпозвонить бабушке"}, finish=True)
        self.assertEqual(e["outcome"], "done")
        inbox = (self.vault / self.core.cfg.vault_paths["inbox"]).read_text(encoding="utf-8")
        self.assertIn("позвонить бабушке", inbox)


class HabitProgramTest(BotCase):
    def test_one_habit_at_a_time_and_only_when_previous_holds(self) -> None:
        offer = thinking.habit_offer(self.core, self.core.today())
        self.assertEqual(offer["kind"], "transfer")  # первая — «Где ещё?»
        thinking.set_habit(self.core, "transfer", "active")
        self.assertIsNone(thinking.habit_offer(self.core, self.core.today()))  # не держится — новую не даём
        for day in range(2, 8):  # шесть дней практики
            self.at(moscow(2026, 11, day, 19, 0))
            thinking.start(self.core, "transfer", answers={"where": f"пример номер {day}"}, finish=True)
        self.at(moscow(2026, 11, 8, 19, 0))
        self.assertTrue(thinking.holds(self.core, "transfer", self.core.today()))
        offer = thinking.habit_offer(self.core, self.core.today())
        self.assertEqual(offer["kind"], "explain")
        thinking.set_habit(self.core, "explain", "later")
        self.assertIsNone(thinking.habit_offer(self.core, self.core.today()))  # «позже» — неделю не предлагаем
        for day in range(9, 16):  # «Где ещё?» продолжает держаться
            self.at(moscow(2026, 11, day, 19, 0))
            thinking.start(self.core, "transfer", answers={"where": f"пример номер {day}"}, finish=True)
        self.assertEqual(thinking.habit_offer(self.core, self.core.today())["kind"], "explain")
        self.at(moscow(2026, 11, 30, 19, 0))  # бросил «Где ещё?» на две недели — новую не предлагаем, сначала вернуть эту
        self.assertFalse(thinking.holds(self.core, "transfer", self.core.today()))
        self.assertIsNone(thinking.habit_offer(self.core, self.core.today()))

    def test_transfer_is_proposed_only_after_real_study(self) -> None:
        thinking.set_habit(self.core, "transfer", "active")
        self.at(moscow(2026, 11, 2, 18, 0))
        self.assertEqual([i["type"] for i in thinking.pick(self.core)], [])  # учёбы не было — повода нет
        task = self.core.add_task("Математика ОГЭ: №20, 2 задачи", sphere="learning", start="16:00")
        self.core.complete_task(task.id, report="решил обе", source="telegram")
        items = thinking.pick(self.core)
        self.assertEqual(items[0]["kind"], "transfer")
        self.assertEqual(items[0]["topic"], "Математика ОГЭ: №20")
        thinking.start(self.core, "transfer", topic=items[0]["topic"], answers={"where": "раздел денег поровну"}, finish=True)
        self.assertEqual(thinking.pick(self.core), [])  # сделано сегодня — больше не просим


class SchedulerTest(BotCase):
    def setUp(self) -> None:
        super().setUp()
        thinking.set_habit(self.core, "transfer", "active")
        task = self.core.add_task("Физика: закон Ома", sphere="learning", start="15:00")
        self.core.complete_task(task.id, report="5 задач", source="telegram")

    def test_practice_of_the_day_once_and_answer_in_chat(self) -> None:
        self.at(moscow(2026, 11, 2, 17, 40))
        self.scheduler.practice(self.core.now())
        self.assertIn("Где ещё работает тот же приём", self.api.last)
        self.assertIn("Физика", self.api.last)
        self.at(moscow(2026, 11, 2, 18, 0))
        self.scheduler.practice(self.core.now())
        self.assertEqual(sum("Мышление" in t for t in self.api.texts), 1)  # раз в день
        self.press("th:go:0")
        self.assertIn("Где ещё работает этот же приём?", self.api.last)
        self.text("когда толкаешь тележку в магазине — чем тяжелее, тем медленнее")
        self.assertIn("Где он сломается", self.api.last)
        self.text("—")
        self.assertIn("Записал: Где ещё?", self.api.last)
        done = [e for e in self.core.state.thinking.values() if e.get("outcome") == "done"]
        self.assertEqual(len(done), 1)
        self.assertEqual(self.brain.calls, [])

    def test_no_practice_in_red_mode_during_focus_or_at_night(self) -> None:
        self.at(moscow(2026, 11, 2, 17, 40))
        self.core.store.kv_set("focus", {"until": "2026-11-02T18:00:00+03:00"})
        self.scheduler.practice(self.core.now())
        self.assertFalse(any("Мышление" in t for t in self.api.texts))
        self.core.store.kv_del("focus")
        self.core.sos(True, source="telegram")
        self.at(moscow(2026, 11, 2, 18, 0))
        self.scheduler.tick()
        self.assertFalse(any("Мышление" in t for t in self.api.texts))

    def test_cycle_in_telegram_first_pause_return(self) -> None:
        self.text("подумаю сам над задачей про бассейн и две трубы")
        self.assertIn("Первая мысль", self.api.last)
        self.text("первая труба наполняет за 3 часа, значит за час — треть бассейна")
        buttons = self.api.sent[-1][1]
        self.assertIn("Пауза 10 мин", [b for row in buttons for b, _ in row])
        pid = next(iter(self.core.state.thinking))
        self.press(f"th:p:{pid}:10")
        self.assertIn("Пауза до 10:10", self.api.last)
        self.at(moscow(2026, 11, 2, 10, 11))
        self.scheduler.returns(self.core.now())
        self.assertIn("Пауза кончилась", self.api.last)
        self.assertIn("треть бассейна", self.api.last)
        self.scheduler.returns(self.core.now())
        self.assertEqual(sum("Пауза кончилась" in t for t in self.api.texts), 1)
        self.text("складываю доли за час: 1/3 + 1/6 = 1/2, значит два часа")
        self.assertIn("Где ещё сработает этот ход", self.api.last)
        self.text("так же считать совместную работу двух людей")
        e = self.core.state.thinking[pid]
        self.assertEqual(e["outcome"], "done")
        self.assertEqual(e["pause_min"], 10)
        self.assertEqual(self.brain.calls, [])

    def test_return_ping_does_not_steal_a_pending_debrief_answer(self) -> None:
        e = thinking.start(self.core, "cycle", prompt="задача 22", answers={"first": "выпишу дано и что ищем"})
        thinking.pause(self.core, e["id"], 5)
        self.bot.await_set("debrief")
        self.at(moscow(2026, 11, 2, 10, 6))
        self.scheduler.returns(self.core.now())
        self.assertIn("Пауза кончилась", self.api.last)
        self.assertEqual(self.bot.await_get()["kind"], "debrief")  # ответ на разбор не уйдёт в практику
        self.press(f"th:back:{e['id']}")
        self.assertEqual(self.bot.await_get()["kind"], "practice")

    def test_question_during_practice_goes_to_the_head(self) -> None:
        self.text("/think №18 из варианта")
        self.brain.answers.append({"reply": "Попробуй начать с рисунка.", "actions": []})
        self.text("а можно просто подсказку, без записи?")
        self.assertIn("рисунка", self.api.last)
        self.assertIsNone(self.bot.await_get())

    def test_break_after_focus_and_return_ping(self) -> None:
        task = self.core.add_task("Математика: вариант", sphere="learning", start="10:00", duration_min=90)
        self.bot.start_focus(50, task.id, source="web")
        self.at(moscow(2026, 11, 2, 10, 51))
        self.bot.focus_tick(self.core.now())
        brk = thinking.break_view(self.core)
        self.assertEqual(brk["minutes"], 10)
        self.assertEqual(web_api.state_view(self.core)["break"]["minutes"], 10)
        self.at(moscow(2026, 11, 2, 11, 2))
        self.scheduler.returns(self.core.now())
        self.assertIn("Перерыв всё", self.api.last)
        self.assertIn("Математика: вариант", self.api.last)
        self.assertIsNone(thinking.break_view(self.core))

    def test_new_focus_ends_the_break_without_ping(self) -> None:
        self.bot.start_focus(25, topic="физика", source="web")
        self.at(moscow(2026, 11, 2, 10, 26))
        self.bot.focus_tick(self.core.now())
        self.assertEqual(thinking.break_view(self.core)["minutes"], 5)
        self.bot.start_focus(25, topic="физика", source="web")
        self.assertIsNone(thinking.break_view(self.core))

    def test_breaks_can_be_switched_off(self) -> None:
        self.core.cfg.raw.setdefault("thinking", {})["breaks"] = False
        self.assertIsNone(thinking.start_break(self.core, 60))


class HypothesisButtonsTest(BotCase):
    def test_due_hypothesis_is_checked_by_button(self) -> None:
        e = thinking.start(self.core, "hypothesis", answers={
            "claim": "музыка мешает решать", "counter": "с музыкой решил столько же",
            "confidence": "70", "check": "завтра"})
        self.at(moscow(2026, 11, 3, 17, 40))
        self.scheduler.practice(self.core.now())
        self.assertIn("Срок проверить гипотезу", self.api.last)
        self.press(f"th:r:{e['id']}:yes")
        self.assertIn("сбылось 1 из 1", self.api.last)
        self.assertEqual(self.core.state.thinking[e["id"]]["result"], "yes")


class MethodTest(BotCase):
    def test_rule_needs_real_evidence_and_owner_decides(self) -> None:
        with self.assertRaises(ArvixError):
            thinking.propose_rule(self.core, "трудное — сначала 15 минут сам", "после паузы решаю", [])
        with self.assertRaises(ArvixError):
            thinking.propose_rule(self.core, "трудное — сначала 15 минут сам", "после паузы решаю", [999999])
        e = thinking.start(self.core, "transfer", answers={"where": "делить пиццу на доли"}, finish=True)
        self.brain.answers.append({"message": "Неделя ровная.", "directives": [],
                                   "method": {"text": "после учёбы — одна минута «где ещё?»", "why": "переносы удаются",
                                              "evidence": [self.core.state.thinking[e["id"]]["event_id"]]}})
        self.assertTrue(self.bot.run_retro())
        self.assertIn("Предлагаю правило в твой метод", self.api.last)
        rid = next(iter(self.core.state.method_rules))
        self.press(f"th:mr:{rid}:yes")
        self.assertEqual(self.core.state.method_rules[rid]["status"], "active")
        self.assertIn("МОЙ МЕТОД (его правила — следуй им): после учёбы — одна минута «где ещё?»",
                      system_prompt(self.core, message="привет"))
        note = (self.vault / self.core.cfg.vault_paths["method"]).read_text(encoding="utf-8")
        self.assertIn("после учёбы — одна минута «где ещё?»", note)
        self.assertIn("Мышление за неделю", self.brain.calls[0]["raw_prompt"])


class VoiceRulesTest(BotCase):
    def test_teacher_explains_and_thinking_rules_leave_in_red(self) -> None:
        normal = system_prompt(self.core, message="объясни закон Ома")
        self.assertIn("объясняешь сразу", normal)
        self.assertIn("<thinking>", normal)
        self.assertIn("МЫСЛИТЕЛЬ НЕДЕЛИ", normal)
        self.assertNotIn("НЕ даёшь готовый ответ первым сообщением", normal)
        self.core.sos(True, source="telegram")
        red = system_prompt(self.core, message="объясни закон Ома")
        self.assertIn("объясняешь сразу", red)  # объяснить можно и в мягкий день
        self.assertNotIn("<thinking>", red)
        self.assertNotIn("МЫШЛЕНИЕ", red)
        self.assertNotIn("МЫСЛИТЕЛЬ", red)

    def test_explain_cue_at_learning_block_start(self) -> None:
        thinking.set_habit(self.core, "explain", "active")
        task = self.core.add_task("Физика: закон Ома", sphere="learning", start="10:05")
        self.core.cfg.raw.setdefault("guide", {})["auto"] = False
        self.at(moscow(2026, 11, 2, 10, 6))
        self.scheduler.reminders(self.core.now())
        self.assertIn("по памяти: что помнишь о «Физика: закон Ома»", self.api.last)
        self.assertIn(task.title, self.api.last)

    def test_think_action_needs_an_explicit_request(self) -> None:
        self.brain.answers.append({"reply": "Давай.", "actions": [{"type": "think", "text": "задача 18"}]})
        self.text("какая погода в лагере?")
        self.assertEqual(self.core.state.thinking, {})
        self.brain.answers.append({"reply": "Запускаю.", "actions": [{"type": "think", "text": "задача 18 про проценты"}]})
        self.text("хочу подумать сам над задачей 18")
        self.assertEqual(len(self.core.state.thinking), 1)
        self.assertIn("Первая мысль", self.api.last)


class LessonExpiryTest(BotCase):
    def test_forgotten_lesson_does_not_follow_into_the_next_day(self) -> None:
        self.brain.answers.append({"reply": "Какой переход труднее?", "actions": []})
        self.text("научи меня играть на гитаре")
        self.assertEqual(self.bot.lesson_topic(), "играть на гитаре")
        self.at(moscow(2026, 11, 3, 10, 0))
        self.assertIsNone(self.bot.lesson_topic())
        self.brain.answers.append({"reply": "Ок.", "actions": []})
        self.text("привет")
        self.assertNotIn("Режим обучения", self.brain.calls[-1]["raw_prompt"])


class AppTest(BotCase):
    def test_app_view_and_ops_show_facts_only(self) -> None:
        r = thinking.handle(self.bot, {"op": "start", "kind": "cycle", "prompt": "задача 22"})
        pid = r["open"][0]["id"]
        self.assertEqual(r["open"][0]["next"], "first")
        r = thinking.handle(self.bot, {"op": "answers", "id": pid, "answers": {"first": "выпишу дано и найду, что ищем"}})
        r = thinking.handle(self.bot, {"op": "pause", "id": pid, "minutes": 5})
        self.assertTrue(r["open"][0]["pausing"])
        self.at(moscow(2026, 11, 2, 10, 6))
        r = thinking.handle(self.bot, {"op": "answers", "id": pid, "finish": True,
                                       "answers": {"second": "забыл перевести минуты в часы", "where": "в задачах на движение"}})
        self.assertEqual(r["open"], [])
        self.assertEqual(r["recent"][0]["answers"]["where"], "в задачах на движение")
        r = thinking.handle(self.bot, {"op": "habit", "kind": "transfer", "status": "active"})
        self.assertTrue(r["habits"][0]["active"])
        view = web_api.state_view(self.core)
        self.assertIn("practice", view)
        self.assertIsNone(GAME.search(repr(view)), repr(view)[:300])
        self.assertIsNone(GAME.search(thinking.method_text(self.core)))
        gentle_view = (self.core.sos(True, source="telegram"), web_api.state_view(self.core))[1]
        self.assertNotIn("practice", gentle_view)

    def test_unknown_op_and_too_many_open(self) -> None:
        with self.assertRaises(ArvixError):
            thinking.handle(self.bot, {"op": "explode"})
        for i in range(thinking.MAX_OPEN):
            thinking.start(self.core, "cycle", prompt=f"задача {i}")
        with self.assertRaises(ArvixError):
            thinking.start(self.core, "cycle", prompt="ещё одна")

    def test_thinker_of_week_is_stable_and_sourced(self) -> None:
        a = thinking.thinker_of_week(self.core.today())
        self.assertIs(a, thinking.thinker_of_week(self.core.today() + timedelta(days=1)))
        self.assertTrue(all(t.source and t.experiment for t in thinking.THINKERS))
        e = thinking.start(self.core, "thinker", answers={"principle": "решённая задача — заготовка",
                                                          "where": "в физике и алгебре", "experiment": "после каждой задачи минута"})
        self.assertEqual(e["thinker"], a.id)
        self.at(moscow(2026, 11, 9, 18, 0))
        self.assertEqual(thinking.due_checks(self.core, self.core.today())[0]["id"], e["id"])
        done = thinking.close(self.core, e["id"], result="за неделю нашёл три переноса")
        self.assertIn(a.name, (self.vault / done["note_path"]).read_text(encoding="utf-8"))
