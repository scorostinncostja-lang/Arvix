"""Run against the authenticated application with a temporary vault and simulated mentor."""
import json
import os
import tempfile
import threading
from pathlib import Path
from queue import Queue

from playwright.sync_api import expect, sync_playwright

from arvix.config import load_config
from arvix.core import Core
from arvix.store import Store
from arvix.telegram.bot import Bot
from arvix.web.hub import Hub
from arvix.web.server import Server, WebApp, make_handler
from arvix.worksheet import render
from tests.test_study_course import STEP, TITLE, feedback
from tests.test_telegram import FakeAPI, FakeBrain, OWNER


def check_drafts(page, note):
    def tab(name):
        page.locator(f'#tabs [data-tab="{name}"]').click()

    tab("chat")
    field = page.locator("#msg")
    draft = "Мой вопрос\nИ ход решения."
    field.fill(draft)
    tab("study")
    tab("chat")
    expect(field).to_have_value(draft)
    page.reload()
    tab("chat")
    expect(field).to_have_value(draft)
    # WebView Telegram или другое устройство: память браузера пуста — черновик возвращается с сервера
    page.evaluate("Object.keys(localStorage).filter((k) => k.startsWith('arvix_form')).forEach((k) => localStorage.removeItem(k))")
    page.reload()
    tab("chat")
    expect(field).to_have_value(draft)
    send = page.get_by_role("button", name="Отправить", exact=True)
    expect(send).to_be_visible()
    expect(send).not_to_have_class("round send rec")

    page.route("**/api/message", lambda route: route.fulfill(status=503, json={"error": "Связь прервана"}), times=1)
    page.get_by_role("button", name="Отправить", exact=True).click()
    expect(page.locator("#toast")).to_have_text("Связь прервана")
    expect(field).to_have_value(draft)
    pending = []
    page.route("**/api/message", lambda route: pending.append(route), times=1)
    with page.expect_request("**/api/message"):
        send.click()
    field.fill("Следующий вопрос, пока первый отправляется")
    pending[0].fulfill(status=202, json={"queued": True})
    expect(send).to_be_enabled()
    expect(field).to_have_value("Следующий вопрос, пока первый отправляется")
    page.route("**/api/message", lambda route: route.fulfill(status=202, json={"queued": True}), times=1)
    send.click()
    expect(field).to_have_value("")
    tab("study")
    tab("chat")
    expect(field).to_have_value("")

    tab("study")
    page.locator('[data-quick="add"]').click()
    page.locator("#f-title").fill("Прочитать два доказательства")
    page.reload()
    tab("study")
    page.locator('[data-quick="add"]').click()
    expect(page.locator("#f-title")).to_have_value("Прочитать два доказательства")
    page.keyboard.press("Escape")

    def edit_note():
        tab("notes")
        page.locator(f'[data-path="{note.name}"]').click()
        page.get_by_role("button", name="Править", exact=True).click()

    edit_note()
    page.locator("#e-text").fill("Мои несохранённые мысли")
    note.write_text("Новая версия из Obsidian", encoding="utf-8")
    page.reload()
    edit_note()
    expect(page.locator("#e-text")).to_have_value("Мои несохранённые мысли")
    page.get_by_role("button", name="Сохранить", exact=True).click()
    expect(page.get_by_role("heading", name="Заметка изменилась")).to_be_visible()
    assert note.read_text(encoding="utf-8") == "Новая версия из Obsidian"
    page.reload()
    tab("study")


def run_browser(url, token, pdf, note):
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome")
        page = browser.new_page(viewport={"width": 390, "height": 844}, service_workers="block")
        page.route("https://telegram.org/**", lambda route: route.abort())
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.add_init_script('localStorage.setItem("arvix_token", ' + json.dumps(token) + ')')
        page.goto(url)
        check_drafts(page, note)
        page.get_by_role("button", name="Практикум").click()
        page.locator("#st-topic-input").fill(TITLE)
        page.get_by_role("button", name="Готово", exact=True).click()
        page.get_by_label("Чему хочешь научиться").fill("Считать скорость по расстоянию и времени")
        page.get_by_label("Что уже получается").fill("Читаю точки графика")
        today = page.get_by_label("К какому сроку").get_attribute("min")
        page.get_by_label("К какому сроку").fill(today)
        page.get_by_role("button", name="Сохранить цель").click()
        expect(page.get_by_role("button", name="Собрать маршрут")).to_be_visible()
        page.locator("#course-source-pdf").set_input_files(pdf)
        page.get_by_role("button", name="Добавить PDF").click()
        expect(page.get_by_text("Материалы · 1")).to_be_visible()
        page.get_by_role("button", name="Собрать маршрут").click()
        expect(page.get_by_text(STEP["exercise"], exact=True)).to_be_visible(timeout=15_000)
        page.get_by_role("button", name="Добавить цель и занятия в план").click()
        expect(page.get_by_text("Маршрут в плане", exact=True)).to_be_visible()
        page.get_by_role("button", name="Лист PDF").click()
        expect(page.get_by_role("link", name="Открыть PDF")).to_have_attribute("target", "_blank")
        page.get_by_label("Твоя попытка").fill("2 / 8")
        page.reload()
        page.locator("[data-topic]").filter(has_text=TITLE).first.click()
        expect(page.get_by_label("Твоя попытка")).to_have_value("2 / 8")
        page.get_by_role("button", name="Отправить попытку").click()
        expect(page.locator("#sheet").get_by_text("Подсказка: Посмотри, какая величина в числителе.", exact=True)).to_be_visible(timeout=15_000)
        page.get_by_label("Твоя попытка").fill("8 / 2 = 4 км/ч")
        page.get_by_role("button", name="Отправить попытку").click()
        expect(page.get_by_text("Какова скорость: 15 км за 3 часа?")).to_be_visible(timeout=15_000)
        page.reload()
        page.locator("[data-topic]").filter(has_text=TITLE).first.click()
        expect(page.get_by_text("Какова скорость: 15 км за 3 часа?")).to_be_visible()
        page.get_by_label("Твоя попытка").fill("15 / 3 = 5 км/ч")
        page.get_by_role("button", name="Отправить попытку").click()
        page.locator("#course-reflection").fill("Делю расстояние на время и сверяю единицы измерения.")
        page.get_by_label("Записать мой вывод в Obsidian").check()
        page.get_by_role("button", name="Сохранить вывод и завершить шаг").click()
        expect(page.get_by_role("heading", name="Маршрут пройден")).to_be_visible()
        expect(page.get_by_text("Журнал попыток · 4")).to_be_visible()
        if errors:
            raise AssertionError(errors)
        browser.close()


def main():
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        os.environ["ARVIX_DATA_DIR"] = str(root / "data")
        os.environ["ARVIX_CONFIG_DIR"] = str(root / "cfg")
        vault = root / "vault"
        (vault / ".obsidian").mkdir(parents=True)
        note = vault / "Черновик.md"
        note.write_text("Исходная заметка", encoding="utf-8")
        pdf = root / "Источник.pdf"
        pdf.write_bytes(render(TITLE, ["Скорость равна пути, делённому на время."]))
        cfg = load_config()
        cfg.raw["vault"] = str(vault)
        db = root / "arvix.db"
        core = Core(cfg, Store(db))
        web_core = Core(cfg, Store(db, shared=True))
        hub = Hub()
        brain = FakeBrain()
        brain.answers.extend([{"steps": [STEP]}, feedback(), feedback(True, "Какова скорость: 15 км за 3 часа?"), feedback(True)])
        bot = Bot(core, FakeAPI(), brain, OWNER)
        app = WebApp(cfg, hub, core=web_core)
        errors = Queue()

        def run(url):
            try:
                run_browser(url, app.token, pdf, note)
            except Exception as exc:
                errors.put(exc)

        try:
            with Server(("127.0.0.1", 0), make_handler(app)) as server:
                service = threading.Thread(target=server.serve_forever)
                service.start()
                browser = threading.Thread(target=run, args=(f"http://127.0.0.1:{server.server_port}/?tab=study",))
                browser.start()
                try:
                    while browser.is_alive():
                        hub.run_pending(bot, timeout=.05)
                finally:
                    server.shutdown()
                    service.join()
                    browser.join()
            if not errors.empty():
                raise errors.get()
        finally:
            core.close()
            web_core.close()


if __name__ == "__main__":
    main()
