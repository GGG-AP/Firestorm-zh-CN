from contextlib import closing
from http.client import IncompleteRead
from pathlib import Path
import tempfile
from urllib.error import HTTPError
from unittest.mock import patch
import json
import sqlite3
import unittest

from fszh.core import entries, xml
from fszh.suggest import process, protect, restore, send, translate
from fszh.update import extract, save


class SuggestionTests(unittest.TestCase):
    def test_round_trip(self):
        text = 'Hello [NAME], payment [AMOUNT]'
        _, tokens = protect(text)
        self.assertEqual(restore(text, tokens, '⟦1⟧ 已支付给 ⟦0⟧'), '[AMOUNT] 已支付给 [NAME]')
        with self.assertRaises(ValueError):
            restore(text, tokens, '⟦0⟧')

    @patch.dict('os.environ', {'DEEPSEEK_API_KEY': 'sk-' + 'fixture'})
    @patch('fszh.suggest.send')
    def test_limit_resume_and_glossary_change(self, send):
        def respond(key, prompt, payload):
            result = {row['id']: '你好' for row in payload}
            return {'usage': {'total_tokens': 10},
                    'choices': [{'message': {'content': json.dumps(result)}}]}
        send.side_effect = respond

        def fresh():
            return {('demo', i): ({'source': 'Hello', 'translation': ''}, {'markers': {}, 'file':'demo.xml', 'path':[['text', str(i)]], 'field':'#'})
                    for i in range(31)}
        with closing(sqlite3.connect(':memory:')) as db:
            process(db, 'v1', fresh(), 0, [])
            send.assert_not_called()
            process(db, 'v1', fresh(), 1, [])
            self.assertEqual(send.call_count, 1)
            process(db, 'v1', fresh(), 1, [])
            self.assertEqual(len(send.call_args.args[-1]), 1)
            process(db, 'v1', fresh(), 1, [])
            self.assertEqual(send.call_count, 2)
            process(db, 'v2', fresh(), 1, [])
            self.assertEqual(send.call_count, 2)

    @patch.dict('os.environ', {'DEEPSEEK_API_KEY': 'sk-' + 'fixture'})
    @patch('fszh.suggest.send')
    def test_bad_batch_missing_and_duplicate_ids_do_not_stop_run(self, send):
        def reply(body):
            return {'usage': {'total_tokens': 10}, 'choices': [{'message': {'content': body}}]}
        send.side_effect = [reply('{bad'), reply('{"t0":"好","t1":"错误","t1":"重复"}'),
                            reply('{"t0":"最后"}')]
        jobs = {i: ({'source':'Hello','translation':''},
                    {'file':'a','field':'label','path':[['button',str(i)]],'markers':{}})
                for i in range(61)}
        with closing(sqlite3.connect(':memory:')) as db:
            issues = []
            process(db, 'hello', jobs, 3, issues)
        self.assertEqual(len(issues), 59)
        self.assertEqual(jobs[30][0]['translation'], '好')
        self.assertEqual(jobs[31][0]['translation'], '')
        self.assertEqual(jobs[60][0]['translation'], '最后')

    @patch.dict('os.environ', {'DEEPSEEK_API_KEY': 'sk-' + 'fixture'})
    @patch('fszh.suggest.send')
    def test_small_limit_defers_bad_rows_and_retries_later(self, send):
        def jobs():
            return {i: ({'source': 'Hello', 'translation': ''},
                        {'file': 'x', 'field': 'text', 'path': [['text', str(i)]], 'markers': {}})
                    for i in range(31)}
        send.return_value = {'usage': {'total_tokens': 10},
                             'choices': [{'message': {'content': '{}'}}]}
        with closing(sqlite3.connect(':memory:')) as db:
            process(db, 'test', jobs(), 1, [])
            process(db, 'test', jobs(), 1, [])
            self.assertEqual(send.call_args.args[-1][0]['path'], [['text', '30']])
            send.return_value['choices'][0]['message']['content'] = '{"t0":"你好"}'
            progress = jobs()
            process(db, 'test', progress, 1, [])
            # Row 29 has one previous attempt. Rows 0..28 already had two.
            self.assertEqual(progress[29][0]['translation'], '你好')
            self.assertEqual(db.execute('SELECT count(*) FROM failures').fetchone()[0], 30)

    @patch('fszh.suggest.request.build_opener')
    def test_http_errors_are_actionable_without_showing_credentials(self, opener):
        for status, hint in [(401, '密钥'), (402, '余额'), (429, '受限'), (503, '繁忙')]:
            opener.return_value.open.side_effect = HTTPError('url', status, 'private', {}, None)
            with self.assertRaisesRegex(ValueError, hint) as caught:
                send('private', 'prompt', [])
            self.assertNotIn('private', str(caught.exception))
        opener.return_value.open.side_effect = IncompleteRead(b'')
        with self.assertRaisesRegex(ValueError, '网络'):
            send('private', 'prompt', [])


@patch.dict('os.environ', {'DEEPSEEK_API_KEY': 'sk-fixture'})
@patch('fszh.suggest.send')
class CacheTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name)
        self.cache = self.data / 'cache.sqlite'
        body = ''.join(f'<text name="t{i}">Hello</text>' for i in range(31))
        doc = extract(xml(f'<panel>{body}</panel>'.encode()))
        save(self.data, 'local', {'demo.xml': doc}, b'<strings/>')

    def test_missing_or_corrupt_cache(self, api):
        translate(self.data, None, self.cache, 0)
        self.assertFalse(self.cache.exists())
        self.cache.write_bytes(b'not sqlite')
        for limit in (0, 2):
            docs, issues = translate(self.data, None, self.cache, limit)
            self.assertIn('demo.json', docs)
            self.assertIn('缓存', issues[0]['reason'])
        self.assertEqual(self.cache.read_bytes(), b'not sqlite')
        with self.assertRaisesRegex(ValueError, '缓存'):
            translate(self.data, None, self.cache, 1, cache_only=True)
        api.assert_not_called()

    def test_read_only_hits_and_no_spend_on_misses(self, api):
        api.return_value = {'choices': [{'message': {'content': '{"t0":"你好"}'}}]}
        translate(self.data, None, self.cache, 1)
        api.reset_mock()
        docs, issues = translate(self.data, None, self.cache, 0)
        self.assertEqual(issues, [])
        self.assertEqual(next(entries(docs['demo.json']))[2]['translation'], '你好')
        db = sqlite3.connect(self.cache.as_uri() + '?mode=ro', uri=True)
        with patch('fszh.suggest.sqlite3.connect', return_value=db):
            docs, issues = translate(self.data, None, self.cache, 2)
        self.assertEqual(next(entries(docs['demo.json']))[2]['translation'], '你好')
        self.assertIn('缓存', issues[0]['reason'])
        api.assert_not_called()

    def test_failed_commit_preserves_answer_and_stops_spending(self, api):
        with closing(sqlite3.connect(self.cache)) as db:
            db.executescript("""
                CREATE TABLE suggestions (id TEXT PRIMARY KEY, translation TEXT);
                CREATE TRIGGER fail BEFORE INSERT ON suggestions
                BEGIN SELECT RAISE(ABORT, 'fixture'); END;
            """)
        api.return_value = {'usage': {'total_tokens': 42},
                            'choices': [{'message': {'content': '{"t0":"好了"}'}}]}
        docs, issues = translate(self.data, None, self.cache, 2)
        api.assert_called_once()
        self.assertIn('fixture', issues[-1]['reason'])
        self.assertEqual(next(entries(docs['demo.json']))[2]['translation'], '好了')
