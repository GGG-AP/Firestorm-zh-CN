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
    def test_limit_resume_and_cache_separation(self, send):
        def respond(key, prompt, payload):
            result = {row['id']: '你好' for row in payload}
            return {'usage': {'total_tokens': 10},
                    'choices': [{'message': {'content': json.dumps(result)}}]}
        send.side_effect = respond

        def fresh():
            return {('demo', i): ({'source': 'Hello', 'translation': ''}, {'markers': {}})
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
            self.assertEqual(send.call_count, 3)
