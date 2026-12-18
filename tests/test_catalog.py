from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from fszh.core import (ROOT, FIELDS, Checks, compile_catalog, entries, read_json, render,
                       review_state, structure_hash, validate, xml)
from fszh.update import detect_version, extract, migrate, save, upgrade
from fszh.suggest import collect
from fszh.audit import summarize


def tree(text):
    return extract(xml(text.encode()))


class CatalogTests(unittest.TestCase):
    def test_release_checks_every_slot(self):
        data = ROOT / 'data'
        files, stats = compile_catalog(data)
        self.assertEqual(stats['skipped_files'], 0)
        self.assertEqual(stats['entries'], read_json(data / 'baseline.json')['entries'])
        self.assertIn('strings.xml', files)
        self.assertIn('panel_fs_login.xml', files)
        self.assertNotIn('emoji_characters.xml', files)
        self.assertNotIn('language_combobox', files['panel_preferences_general.xml'].decode())
        about = xml(files['floater_about.xml'])
        self.assertIsNone(about.find(".//*[@name='licenses_editor']"))
        self.assertIsNone(about.find(".//*[@name='fs_trans_names']"))
        notices = xml(files['notifications.xml'])
        self.assertEqual(notices.find("notification[@name='JoinGroup']").text.strip(), '[MESSAGE]')
        self.assertTrue(all((n.text or '').strip() for n in notices.iter('notification')))

    @patch('fszh.update.subprocess.run')
    def test_version_detection_is_optional(self, run):
        with tempfile.TemporaryDirectory() as tmp:
            viewer = Path(tmp)
            (viewer / 'Firestorm-Releasex64.exe').touch()
            with patch('fszh.update.os.name', 'nt'):
                run.return_value.stdout = '7.2.5.81788\n'
                self.assertEqual(detect_version(viewer), '7.2.5.81788')
                self.assertGreater(run.call_args.kwargs['timeout'], 0)
                run.return_value.stdout = 'unknown'
                self.assertEqual(detect_version(viewer), 'local')
                for error in (subprocess.TimeoutExpired('powershell.exe', 5), FileNotFoundError(),
                              subprocess.CalledProcessError(1, 'powershell.exe')):
                    run.side_effect = error
                    self.assertEqual(detect_version(viewer), 'local')

    def test_placeholder_only_notification(self):
        root = tree('<notification name="Invite"><tag>group</tag>[MESSAGE]'
                    '<form name="form"><button name="Join" text="Join"/></form></notification>')
        items = list(entries(root))
        self.assertEqual(len(items), 1)
        items[0][2]['translation'] = '加入'
        result = render(root)
        self.assertEqual(result.text, '[MESSAGE]')
        self.assertEqual(result.find('form/button').get('text'), '加入')
        self.assertIsNone(result.find('tag'))

    def test_xml_escape_preserves_program_attributes(self):
        root = tree('<panel name="abc" width="100"><button name="go" label="Go" value="Go"/>'
                    '<text name="t"> Hello &amp; bye </text></panel>')
        for path, key, row in entries(root):
            row['translation'] = '前往' if key == 'label' else '你好 & 再见'
        node = render(root)
        self.assertEqual(node.find('text').text, ' 你好 & 再见 ')
        self.assertEqual(dict(node.find('button').attrib), {'name': 'go', 'label': '前往'})
        self.assertIsNone(node.get('width'))

    def test_structure_comparison_ignores_translations(self):
        node = tree('<button label="Test" name="id"/>')
        before = structure_hash(node)
        item = next(entries(node))[2]
        item.update(translation='测试', reviewed=True)
        self.assertEqual(before, structure_hash(node))
        item['source'] = 'Changed'
        self.assertNotEqual(before, structure_hash(node))

    def test_protected_symbols(self):
        rules = read_json(ROOT / 'tests/validation_cases.json')
        self.assertEqual(FIELDS, set(rules['fields']))
        for raw, text, valid in rules['cases']:
            with self.subTest(raw=raw, text=text):
                if valid:
                    validate(raw, text)
                else:
                    with self.assertRaises(ValueError):
                        validate(raw, text)
        with self.assertRaises(ValueError):
            validate('abc', '\x01')

    def test_review_flags_and_previous_are_independent(self):
        self.assertEqual(review_state({}), '')
        self.assertEqual(review_state({'reviewed': False}), '')
        self.assertEqual(review_state({'reviewed': True}), '已复核')
        for value in ('true', 1, 0, None):
            self.assertEqual(review_state({'reviewed': value}), '标记异常')
        old = tree('<panel><text name="a">A</text><text name="b">B</text>'
                   '<text name="c">C</text></panel>')
        a, b, c = [r for _, _, r in entries(old)]
        prior = [{'source': 'Earlier', 'translation': '人工成果'}]
        a.update(reviewed='true', previous=prior)
        b.update(reviewed=1, translation='可用')
        c.update(reviewed=False)
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            save(data, 'local', {'demo.xml': old}, b'<strings/>')
            _, tasks = collect(data, None)
            self.assertEqual([row['source'] for row, _ in tasks.values()], ['C'])
            rows, _ = summarize(data)
            self.assertEqual({r[0] for r in rows if '标记异常' in r[1]}, {'A', 'B'})
            files, stats = compile_catalog(data)
            self.assertEqual(stats['reviewed'], 0)
            self.assertEqual(xml(files['demo.xml'])[0].text, '可用')
        for source in ('Changed', 'Again'):
            new = tree(f'<panel><text name="a">{source}</text><text name="b">New</text></panel>')
            list(migrate(old, new))
            a, b = [r for _, _, r in entries(new)]
            self.assertEqual(a['previous'], prior)
            self.assertEqual(review_state(a), '待复核')
            self.assertNotIn('previous', b)
            old = new

    def test_repeated_keys_use_exact_unique_english(self):
        old = tree('<panel><text name="t">A</text><text name="t">B</text></panel>')
        new = tree('<panel><text name="t">B</text><text name="t">A</text></panel>')
        for _, _, row in entries(old):
            row['translation'] = row['source'] + '译'
        self.assertEqual(list(migrate(old, new)), [])
        self.assertEqual([r['translation'] for _, _, r in entries(new)], ['B译', 'A译'])

    def test_ambiguous_never_borrows_a_translation(self):
        old = tree('<panel><text name="t">A</text><text name="t">A</text></panel>')
        new = tree('<panel><text name="t">B</text><text name="t">A</text></panel>')
        self.assertEqual([r['reason'] for r in migrate(old, new)], ['ambiguous'] * 2)

    def test_skip_unreachable_controls_before_translation(self):
        doc = tree('<panel><text>Unreachable</text><text name="a">Ready</text></panel>')
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            save(base, '1.0.0.0', {'one.xml': doc}, b'<strings/>')
            _, tasks = collect(base, None)
            self.assertEqual([item['source'] for item, _ in tasks.values()], ['Ready'])

    def test_native_value_and_mixed_body(self):
        root = tree('<panel><combo_box.item value="abc" label="Option"/>'
                    '<text name="tip" tool_tip="Hover">[COUNT]</text></panel>')
        for _, _, row in entries(root):
            row['translation'] = '翻译'
        result = render(root)
        self.assertEqual(result.find('combo_box.item').get('value'), 'abc')
        self.assertEqual(result.find('text').text, '[COUNT]')

    def test_skip_bad_fields_keep_siblings_and_body(self):
        node = tree('<panel><text name="a" tool_tip="Click">Hi [NAME]</text>'
                    '<button name="b" label="Empty"/><text name="c">Hello</text></panel>')
        for _, _, row in entries(node):
            row['translation'] = {'Click': '点击', 'Hello': '你好', 'Hi [NAME]': '漏了变量'}.get(row['source'], '')
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            save(base, '1.0.0.0', {'one.xml':node}, b'<strings/>')
            (base / 'catalog/bad.json').write_text('{bad', encoding='utf8')
            checks = Checks()
            result, stats = compile_catalog(base, checks)
            self.assertEqual(stats['fallback'], 2)
            self.assertEqual(stats['skipped_files'], 1)
            self.assertNotIn('bad.xml', result)
            good = xml(result['one.xml'])
            self.assertEqual(good[0].text, 'Hi [NAME]')
            self.assertEqual(good[0].get('tool_tip'), '点击')
            self.assertIsNone(good.find('button'))
            self.assertEqual(good[1].text, '你好')
            self.assertIn('漏了变量', (base / 'catalog/one.json').read_text(encoding='utf8'))

    def test_bad_notification_isolated_from_the_rest_of_the_file(self):
        root = tree('<notifications><notification name="broken"><button name="a" label="Yes"/>'
                    '</notification><notification name="good">Hello</notification></notifications>')
        for _, _, row in entries(root):
            row['translation'] = '你好'
        checks = Checks()
        result = render(root, checks=checks, filename="notifications.xml")
        self.assertEqual(len(checks.warnings), 1)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].get('name'), 'good')

    def test_round_trip_upgrade(self):
        old = tree('<panel><text name="foo">A</text><text name="b">B</text>'
                   '<text name="c">C</text></panel>')
        for _, _, row in entries(old):
            row.update(translation='原译', reviewed=True)
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            en = base / 'skins/default/xui/en'
            en.mkdir(parents=True)
            (en.parent / 'zh-CN').mkdir()
            (en / 'test.xml').write_text(
                '<panel><text name="b">New</text><text name="d">D</text>'
                '<text name="foo">A</text></panel>', encoding='utf8')
            source = base / 'old'
            save(source, '1.0.0.0', {'test.xml': old}, b'<strings/>')
            snapshot = (source / 'catalog/test.json').read_bytes()
            result = base / 'new'
            upgrade(source, base, '1.0.0.1', result)
            self.assertEqual(snapshot, (source / 'catalog/test.json').read_bytes())
            row = list(entries(read_json(result / 'catalog/test.json')))
            self.assertTrue(row[-1][2]['reviewed'])
            self.assertEqual(row[-1][2]['translation'], '原译')
            self.assertEqual(row[0][2]['previous'], [{'source':'B', 'translation':'原译'}])
            self.assertEqual(row[0][2]['translation'], '')
            self.assertCountEqual([r['reason'] for r in read_json(result / 'migration.json')],
                                  ['changed', 'new', 'removed'])
            self.assertEqual(read_json(result / 'retired.json')[0]['previous'][0]['source'], 'C')
            again = base / 'again'
            upgrade(result, base, '1.0.0.2', again)
            self.assertEqual(read_json(again / 'migration.json'), [])
            self.assertEqual((again / 'retired.json').read_bytes(), (result / 'retired.json').read_bytes())
            pending = [r for r in summarize(again)[0] if '待复核' in r[1]]
            self.assertEqual(pending[0][3][0][5], [{'source': 'B', 'translation': '原译'}])
            _, tasks = collect(again, None)
            self.assertEqual([item['source'] for item, _ in tasks.values()], ['D'])
            files, stats = compile_catalog(again)
            self.assertEqual(stats['fallback'], 2)
            self.assertEqual(xml(files['test.xml'])[0].text, '原译')
