"""Черновик чата приложения — как в Telegram: переживает смену вкладки, перезагрузку, выход и другое устройство.

Владелец 06.12: «напишу в чат Arvix, переключусь, выйду, обновлю страницу — текст исчезает». Память браузера
(WebView Telegram, приватный режим, другое устройство) ненадёжна — черновик лежит и на сервере (runtime, не журнал)."""

import json
import threading
from urllib.request import Request, urlopen

from arvix.core import ArvixError, Core
from arvix.store import Store
from arvix.web.hub import Hub
from arvix.web.server import Server, WebApp, make_handler
from tests.test_telegram import BotCase


class ChatDraftTest(BotCase):
    def test_last_edit_wins_and_a_late_request_does_not_erase_newer_text(self) -> None:
        self.core.set_chat_draft("первая мысль", 1_000)
        self.core.set_chat_draft("первая мысль и вторая", 2_000)
        self.core.set_chat_draft("первая", 1_500)  # опоздавший запрос со старым текстом
        self.assertEqual(self.core.chat_draft(), {"text": "первая мысль и вторая", "at": 2_000})
        self.core.set_chat_draft("", 3_000)  # отправил с другого устройства — черновик пуст везде
        self.assertEqual(self.core.chat_draft()["text"], "")
        with self.assertRaises(ArvixError):
            self.core.set_chat_draft("x", "когда-то")

    def test_clock_far_ahead_does_not_win_forever(self) -> None:
        far = int(self.core.now().timestamp() * 1000) + 10 * 86_400_000
        self.core.set_chat_draft("с устройства с убежавшими часами", far)
        self.core.set_chat_draft("правка через минуту", int(self.core.now().timestamp() * 1000) + 120_000)
        self.assertEqual(self.core.chat_draft()["text"], "правка через минуту")

    def test_draft_is_not_a_journal_event(self) -> None:
        before = self.core.state.last_event_id
        self.core.set_chat_draft("ещё не сказанное", 5_000)
        self.assertEqual(self.core.state.last_event_id, before)

    def test_http_round_trip_between_devices(self) -> None:
        hub = Hub()
        app = WebApp(self.core.cfg, hub, core=Core(self.core.cfg, Store(self.tmp / "arvix.db", shared=True)))  # как в службе
        headers = {"Authorization": "Bearer " + app.token, "Content-Type": "application/json"}
        with Server(("127.0.0.1", 0), make_handler(app)) as server:
            thread = threading.Thread(target=server.serve_forever)
            thread.start()
            try:
                base = f"http://127.0.0.1:{server.server_port}/api/"
                body = json.dumps({"text": "Объясни закон Ома, но", "at": 7_000}).encode()
                with urlopen(Request(base + "draft", data=body, headers=headers, method="POST"), timeout=5) as res:
                    self.assertEqual(res.status, 202)
                hub.run_pending(self.bot, timeout=1)
                with urlopen(Request(base + "messages", headers=headers), timeout=5) as res:  # другое устройство
                    self.assertEqual(json.loads(res.read())["draft"], {"text": "Объясни закон Ома, но", "at": 7_000})
            finally:
                server.shutdown()
                thread.join()
                app.core.close()
