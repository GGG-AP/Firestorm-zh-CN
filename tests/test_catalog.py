from pathlib import Path
import tempfile
import unittest

from fszh.core import ROOT, compile_catalog, entries, read_json, render, structure_hash, validate, xml
from fszh.update import (LABELS, MENU, SETTINGS, extract, migrate, registration,
                         save, upgrade)


def tree(text):
    return extract(xml(text.encode()))


class CatalogTests(unittest.TestCase):
    def test_release_checks_every_slot(self):
        data = ROOT / 'data'
        files, stats = compile_catalog(data)
        self.assertGreater(stats['entries'], 18000)
        self.assertIn('panel_fs_login.xml', files)
        self.assertNotIn('emoji_characters.xml', files)
        self.assertNotIn('language_combobox', files['panel_preferences_general.xml'].decode())
        about = xml(files['floater_about.xml'])
        self.assertIsNone(about.find(".//*[@name='licenses_editor']"))
        self.assertIsNone(about.find(".//*[@name='fs_trans_names']"))
        notices = xml(files['notifications.xml'])
        self.assertEqual(notices.find("notification[@name='JoinGroup']").text.strip(), '[MESSAGE]')
        self.assertTrue(all((n.text or '').strip() for n in notices.iter('notification')))

    def test_placeholder_only_notification(self):
        root = tree('<notification name="Invite"><tag>group</tag>[MESSAGE]'
                    '<form><button name="Join" text="Join"/></form></notification>')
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

    def test_structural_lock(self):
        node = tree('<button label="Test" name="id"/>')
        before = structure_hash(node)
        item = next(entries(node))[2]
        item.update(translation='测试', reviewed=True)
        self.assertEqual(before, structure_hash(node))
        item['source'] = 'Changed'
        self.assertNotEqual(before, structure_hash(node))

    def test_protected_symbols(self):
        validate('Pay [AMOUNT] to [USER]', '向[USER]支付[AMOUNT]')
        validate('<nolink>[HOST]</nolink> in [REALM]', '[REALM]中的<nolink>[HOST]</nolink>')
        for raw, bad in [
            ('%s %d', '%d %s'), ('[A]', '[A][A]'), ('[A]', '丢失'),
            ('first\nsecond', '一二'), ('abc', '\x01'), ('abc', '⟦1⟧'),
            ('<b>[X]</b>', '<b></b>[X]'), ('Ctrl+Enter', 'Enter'),
            ('https://example.com', 'https://example.com失效'),
        ]:
            with self.subTest(raw=raw, bad=bad), self.assertRaises(ValueError):
                validate(raw, bad)

    def test_ambiguous_never_borrows_a_translation(self):
        old = tree('<panel><text>A</text><text>B</text></panel>')
        new = tree('<panel><text>B</text><text>A</text></panel>')
        self.assertEqual([r['reason'] for r in migrate(old, new)], ['ambiguous'] * 2)

    def test_round_trip_upgrade(self):
        fixtures = {
            MENU: b'<panel><combo_box name="language_combobox"><combo_box.item name="Traditional Chinese" value="zh" /></combo_box></panel>',
            SETTINGS: b'<llsd><map><key>FSEnabledLanguages</key><map><array><string>zh</string></array></map></map></llsd>',
            LABELS: b'<labels>\r\n</labels>',
        }
        old = tree('<panel><text name="foo">A</text><text name="b">B</text>'
                   '<text name="c">C</text></panel>')
        for _, _, row in entries(old):
            row.update(translation='原译', reviewed=True)
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            for name, data in fixtures.items():
                file = base / name
                file.parent.mkdir(exist_ok=True, parents=True)
                file.write_bytes(data)
                patch = registration(name, data)
                at = patch['offset']
                modified = data[:at] + patch['insert'].encode() + data[at:]
                with self.assertRaises(ValueError):
                    registration(name, modified)
            en = (base / MENU).parent
            (en / 'test.xml').write_text(
                '<panel><text name="b">New</text><text name="d">D</text>'
                '<text name="foo">A</text></panel>', encoding='utf8')
            zh = en.parent / 'zh'
            zh.mkdir()
            (zh / 'language_settings.xml').write_bytes(b'<strings/>')
            source = base / 'old'
            save(source, '1.0.0.0', {'test.xml': old}, b'<strings/>', [])
            snapshot = (source / 'catalog/test.json').read_bytes()
            result = base / 'new'
            upgrade(source, base, '1.0.0.1', result)
            self.assertEqual(snapshot, (source / 'catalog/test.json').read_bytes())
            row = list(entries(read_json(result / 'catalog/test.json')))
            self.assertTrue(row[-1][2]['reviewed'])
            self.assertEqual(row[-1][2]['translation'], '原译')
            self.assertEqual(row[0][2]['translation'], '')
            self.assertCountEqual([r['reason'] for r in read_json(result / 'migration.json')],
                                  ['changed', 'new', 'removed'])
            with self.assertRaises(ValueError):
                compile_catalog(result)
