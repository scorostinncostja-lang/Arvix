import json
import shutil
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

from arvix.brain import Brain, VOICE_SCHEMA
from arvix.config import Config
from arvix.core import ArvixError, NoteConflict
from arvix.codex_brain import strict_schema, omit_nulls, valid
from arvix.note_trash import apply_receipts
from arvix.routing import route
from arvix.vault import sha
from tests.helpers import ArvixCase, moscow
from tests.test_telegram import BotCase


class RoutingTest(unittest.TestCase):
    def test_only_whole_unambiguous_greetings_are_fast(self):
        for message in ('привет', 'Доброе утро!', 'я проснулся'):
            self.assertEqual(route(message), ('fast', 'low'))
        for message in ('Привет, составь план', 'да', '15', 'помоги', 'мне плохо', 'я проснулся и не хочу жить'):
            self.assertNotEqual(route(message)[0], 'fast')
        self.assertEqual(route('Продумай план недели'), ('voice', 'high'))
        self.assertEqual(route('привет', image=True), ('learning', 'high'))
        self.assertEqual(route(None, role='analyst'), ('analyst', 'high'))

    def test_strict_schema_keeps_optional_semantics(self):
        converted = strict_schema(VOICE_SCHEMA)
        self.assertFalse(converted['additionalProperties'])
        self.assertEqual(set(converted['required']), set(converted['properties']))
        self.assertNotIn('additionalProperties', VOICE_SCHEMA)
        self.assertEqual(omit_nulls({'a': None, 'items': [{'a': None, 'b': 1}]}), {'items': [{'b': 1}]})
        self.assertFalse(valid({'reply': [], 'actions': []}, VOICE_SCHEMA))

    def test_codex_all_roles_and_all_images(self):
        b = Brain(Config({'brain': {'provider': 'codex'}, 'roles': {'learning': {'codex_model': 'test-strong'}}}))
        def answer(cmd, **kwargs):
            self.assertEqual(cmd.count('--image'), 2)
            self.assertIn('test-strong', cmd)
            self.assertIn('model_reasoning_effort="high"', cmd)
            Path(cmd[cmd.index('--output-last-message') + 1]).write_text('{"reply":"ok"}')
            return subprocess.CompletedProcess(cmd, 0, stdout='')
        with patch('arvix.codex_brain.subprocess.run', side_effect=answer), patch.object(b, '_ask') as claude:
            self.assertEqual(b.ask(system='', prompt='', schema={'type':'object','required':['reply']}, images=[Path('/one.png'), Path('/two.png')]), {'reply':'ok'})
            claude.assert_not_called()


class TrashTest(ArvixCase):
    def test_delete_moves_note_and_emits_event(self):
        self.core.save_note('a.md', 'original', base_sha=None)
        result = self.core.delete_note('a.md', base_sha=sha('original'))
        self.assertFalse((self.vault/'a.md').exists())
        self.assertEqual((self.vault/result['trash']).read_text(), 'original')
        self.assertEqual(self.core.store.read()[-1].kind, 'note_deleted')

    def test_wrong_version_and_outside_path_do_not_delete(self):
        self.core.save_note('a.md', 'changed', base_sha=None)
        with self.assertRaises(NoteConflict): self.core.delete_note('a.md', base_sha=sha('old'))
        with self.assertRaises(ArvixError): self.core.delete_note('../other.md', base_sha='x')
        self.assertTrue((self.vault/'a.md').exists())

    def test_replica_deletion_and_concurrent_edit_are_preserved(self):
        for content in ('original', 'changed'):
            with self.subTest(content=content):
                replica = self.tmp/content
                replica.mkdir()
                self.core.save_note(content+'.md', 'original', base_sha=None)
                r = self.core.delete_note(content+'.md', base_sha=sha('original'))
                (replica/(content+'.md')).write_text(content)
                (replica/'.arvix-deletions').mkdir()
                shutil.copy(self.vault/'.arvix-deletions'/(r['id']+'.json'), replica/'.arvix-deletions')
                result = apply_receipts(replica)
                self.assertFalse((replica/(content+'.md')).exists())
                self.assertEqual(result[0]['conflict'], content == 'changed')
                self.assertEqual(apply_receipts(replica), [])
                # Explicitly recreating a note after receipt processing is respected.
                (replica/(content+'.md')).write_text('restored')
                apply_receipts(replica)
                self.assertEqual((replica/(content+'.md')).read_text(), 'restored')

    def test_trash_symlink_cannot_escape_vault(self):
        (self.vault/'.trash').symlink_to(self.tmp, target_is_directory=True)
        self.core.save_note('a.md', 'original', base_sha=None)
        with self.assertRaises(ArvixError): self.core.delete_note('a.md', base_sha=sha('original'))
        self.assertTrue((self.vault/'a.md').exists())


class PlanningTest(BotCase):
    def test_empty_day_is_not_silent_and_deduplicates(self):
        self.at(moscow(2026, 11, 2, 10))
        self.scheduler.plan_check(self.core.now())
        self.assertIn('Собрать план', str(self.api.sent))
        sent = len(self.api.sent)
        self.at(moscow(2026, 11, 2, 12))
        self.scheduler.plan_check(self.core.now())
        self.assertEqual(len(self.api.sent), sent)
        self.assertFalse(self.core.state.tasks_on(self.core.today()))

    def test_plan_check_respects_rest_focus_and_existing_tasks(self):
        self.at(moscow(2026, 11, 2, 10))
        self.core.state.day(self.core.today()).day_type = 'recovery'
        self.scheduler.plan_check(self.core.now())
        self.assertFalse(self.api.sent)
        self.core.state.day(self.core.today()).day_type = None
        self.core.store.kv_set('focus', {'until': 'x'})
        self.scheduler.plan_check(self.core.now())
        self.assertFalse(self.api.sent)
        self.core.store.kv_del('focus')
        self.core.add_task('Дело', start='15:00')
        self.scheduler.plan_check(self.core.now())
        self.assertFalse(self.api.sent)

    def test_build_asks_one_schedule_question(self):
        self.bot.on_schedule_button('build')
        self.assertEqual(self.bot.await_get()['kind'], 'schedule_edit')
        self.assertIn('Когда на неделе', self.api.last)


class ScheduleRefreshTest(ArvixCase):
    def test_changed_schedule_replaces_future_blocks_today_without_duplicates(self):
        self.core.set_template([0], "study", [{"title":"Old", "start":"15:00", "duration":30}])
        self.core.refresh()
        self.assertEqual(len([t for t in self.core.state.tasks_on(self.core.today()) if t.is_open]), 1)
        manual = self.core.add_task("Manual", start="17:00")
        blocks = [{"title":"New", "start":"16:00", "duration":20}]
        self.core.set_template([0], "study", blocks)
        self.core.refresh()
        self.core.set_template([0], "study", blocks)
        self.core.refresh()
        opened = [t.title for t in self.core.state.tasks_on(self.core.today()) if t.is_open]
        self.assertCountEqual(opened, ["Manual", "New"])
        self.assertEqual(self.core.state.tasks[manual.id].status, "planned")


class InkSaveRaceTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'Node is needed for the browser save regression')
    def test_writing_during_save_remains_dirty_and_survives_retry(self):
        script = Path(__file__).with_name('test_ink_save_race.js')
        result = subprocess.run(['node', str(script)], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
