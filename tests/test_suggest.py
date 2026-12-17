from contextlib import closing
from unittest.mock import patch
import json
import sqlite3
import unittest

from fszh.suggest import process, protect, restore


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
            process(db, 'v1', fresh(), 0)
            send.assert_not_called()
            process(db, 'v1', fresh(), 1)
            self.assertEqual(send.call_count, 1)
            process(db, 'v1', fresh(), 1)
            self.assertEqual(len(send.call_args.args[-1]), 1)
            process(db, 'v1', fresh(), 1)
            self.assertEqual(send.call_count, 2)
            process(db, 'v2', fresh(), 1)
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
            issues = process(db,'hello',jobs,3)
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
            process(db, 'test', jobs(), 1)
            process(db, 'test', jobs(), 1)
            self.assertEqual(send.call_args.args[-1][0]['path'], [['text', '30']])
            send.return_value['choices'][0]['message']['content'] = '{"t0":"你好"}'
            progress = jobs()
            process(db, 'test', progress, 1)
            # Row 29 has one previous attempt. Rows 0..28 already had two.
            self.assertEqual(progress[29][0]['translation'], '你好')
            self.assertEqual(db.execute('SELECT count(*) FROM failures').fetchone()[0], 30)
