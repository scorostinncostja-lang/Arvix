import json
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

from arvix.brain import Brain
from arvix.config import Config


class CodexBrainTest(unittest.TestCase):
    def test_learning_routes_to_codex_with_schema_and_without_shell(self):
        brain = Brain(Config({"roles": {"learning": {"provider": "codex", "codex_model": "fixture"}}}))
        schema = {"type": "object", "required": ["instruction"]}

        def answer(command, **kwargs):
            self.assertIn("shell_tool", command)
            self.assertIn("fixture", command)
            self.assertEqual(command[command.index("--image") + 1], "/fixture.jpg")
            self.assertNotIn("текст задачи", command)
            self.assertIn("текст задачи", kwargs["input"])
            Path(command[command.index("--output-last-message") + 1]).write_text(
                json.dumps({"instruction": "Первый шаг"}), encoding="utf-8")
            return subprocess.CompletedProcess(command, 0)

        with patch("arvix.codex_brain.subprocess.run", side_effect=answer):
            reply = brain.ask(system="объясни", prompt="текст задачи", schema=schema, role="learning", image=Path("/fixture.jpg"))
        self.assertEqual(reply, {"instruction": "Первый шаг"})

    def test_codex_failure_does_not_trigger_a_second_model(self):
        brain = Brain(Config({"roles": {"learning": {"provider": "codex"}}}))
        with patch("arvix.codex_brain.subprocess.run", side_effect=FileNotFoundError), patch.object(brain, "_ask") as claude:
            self.assertIsNone(brain.ask(system="", prompt="", schema={}, role="learning"))
            claude.assert_not_called()

    def test_default_learning_uses_voice_profile(self):
        brain = Brain(Config({}))
        with patch.object(brain, "_ask", return_value={}) as claude:
            brain.ask(system="", prompt="", schema={}, role="learning")
        self.assertEqual(claude.call_args.kwargs["role"], "voice")


class CodexWebSearchTest(unittest.TestCase):
    """До 06.12 голова на Codex не могла искать в интернете вовсе: web=True из разговора терялся."""

    def run_voice(self, cfg, message="Какие требования к поступлению в лицей?"):
        brain = Brain(Config({"brain": {"provider": "codex", **cfg}}))
        seen = {}

        def answer(command, **kwargs):
            seen["command"] = command
            Path(command[command.index("--output-last-message") + 1]).write_text(
                json.dumps({"reply": "ok", "actions": []}), encoding="utf-8")
            return subprocess.CompletedProcess(command, 0)

        schema = {"type": "object", "properties": {"reply": {"type": "string"}, "actions": {"type": "array"}}, "required": ["reply"]}
        with patch("arvix.codex_brain.subprocess.run", side_effect=answer):
            brain.ask(system="", prompt="", schema=schema, web=True, message=message)
        return seen["command"]

    def test_conversation_gets_cached_search_but_never_a_shell(self):
        command = self.run_voice({})
        self.assertIn('web_search="cached"', command)
        self.assertIn("shell_tool", command)
        self.assertEqual(command[command.index("--sandbox") + 1], "read-only")

    def test_owner_can_turn_search_off_and_greetings_never_search(self):
        self.assertIn('web_search="disabled"', self.run_voice({"web_tools": False}))
        self.assertIn('web_search="disabled"', self.run_voice({}, message="Привет"))
