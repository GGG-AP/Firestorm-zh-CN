"""Extract a reviewable version candidate from a clean Windows release."""
from collections import Counter, defaultdict
from pathlib import Path
import re

from .core import (FIELDS, TEXT_TAGS, TOKEN, digest, encode, entries, read_json,
                   structure_hash, xml)

MENU = 'skins/default/xui/en/panel_preferences_general.xml'
LABELS = 'skins/default/default_languages.xml'
SETTINGS = 'app_settings/settings.xml'
PATCHES = {
    MENU: (
        rb'<combo_box\.item\b[^>]*\bname="Traditional Chinese"[^>]*\bvalue="zh"\s*/>',
        '\n        <combo_box.item enabled="true" label="简体中文 (Simplified Chinese)" '
        'name="Simplified Chinese" value="zh-CN" />',
        './/combo_box[@name="language_combobox"]/combo_box.item[@value="zh-CN"]',
    ),
    LABELS: (
        rb'(?=</labels>)',
        '\t<label name="zh-CN" value="系统默认" />\n',
        "./label[@name='zh-CN']",
    ),
    SETTINGS: (
        rb'<key>FSEnabledLanguages</key>\s*<map>(?:(?!</map>).)*?<array>'
        rb'(?:(?!</array>).)*?<string>zh</string>',
        '\n        <string>zh-CN</string>',
        ".//key[text()='FSEnabledLanguages']/following-sibling::map[1]/array/string[text()='zh-CN']",
    ),
}


def registration(name, data):
    pattern, extra, check = PATCHES[name]
    hits = list(re.finditer(pattern, data, re.S))
    if len(hits) != 1 or xml(data).xpath(check):
        raise ValueError(f'{name} 不是匹配的干净基线，或已安装简中')
    at = hits[0].end()
    if b'\r\n' in data:
        extra = extra.replace('\n', '\r\n')
    modified = data[:at] + extra.encode() + data[at:]
    if len(xml(modified).xpath(check)) != 1:
        raise ValueError(f'无法验证 {name}')
    return {'file': name, 'original': digest(data), 'offset': at,
            'insert': extra, 'patched': digest(modified)}


def eligible(raw):
    text = raw.strip()
    return bool(re.search('[a-zA-Z]', TOKEN.sub('', text))
                and not re.fullmatch(r'(?i:true|false|Firestorm|Second Life|[\w.-]+\.(?:xml|png|tga|jpg)|[a-f0-9-]{36})', text)
                and not re.fullmatch(r'\w+_\w+', text) and '⟦' not in text)


# Authorship, legal notices and a runtime placeholder belong to the original viewer.
ABOUT_PASSTHROUGH = frozenset({
    'contrib_names', 'firestorm_names', 'fs_contrib_names',
    'fs_trans_names', 'fs_artists_names', 'licenses_editor',
})


def extract(node):
    """Keep just the named ancestry, candidate slots and mixed body fragments."""
    if node.get('name') == 'language_combobox':
        return None
    result = {'tag': node.tag}
    if 'name' in node.attrib:
        result['name'] = node.get('name')

    if (node.getroottree().getroot().get('name') == 'floater_about'
            and node.get('name') in ABOUT_PASSTHROUGH):
        return None

    def slot(raw):
        return {'source': raw, 'translation': ''}

    attrs = {k: slot(v) for k, v in node.attrib.items()
             if k in FIELDS and eligible(v)}
    if attrs:
        result['attributes'] = attrs
    children = []
    body = []
    if node.tag in TEXT_TAGS and node.text:
        raw = node.text
        body.append(slot(raw) if eligible(raw) else raw)
    for child in node:
        if isinstance(child.tag, str):
            sub = extract(child)
            if sub:
                children.append(sub)
        if node.tag in TEXT_TAGS and child.tail:
            raw = child.tail
            body.append(slot(raw) if eligible(raw) else raw)
    translated_body = any(isinstance(x, dict) for x in body)
    if not (children or attrs or translated_body):
        return None
    if translated_body or node.tag == 'notification':
        result['body'] = body
    if children:
        result['children'] = children
    return result


def group(root):
    by_key = defaultdict(list)
    if root:
        for path, field, row in entries(root):
            by_key[path, field].append(row)
    return by_key


def migrate(old, new):
    """Fail closed on ambiguous siblings. Never match on English alone."""
    previous, current = group(old), group(new)
    for key, rows in current.items():
        before = previous.get(key, [])
        for index, row in enumerate(rows):
            source = row['source'].strip()
            cause = 'new'
            if len(before) == len(rows) == 1:
                prior = before[0]
                if prior['source'].strip() == source:
                    row['translation'] = prior['translation']
                    if prior.get('reviewed'):
                        row['reviewed'] = True
                    continue
                cause = 'changed'
            elif before:
                cause = 'ambiguous'
            yield {'reason': cause, 'path': key[0], 'field': key[1], 'index': index,
                   'source': source, 'previous': before}
    for key, rows in previous.items():
        if key not in current:
            yield {'reason': 'removed', 'path': key[0], 'field': key[1], 'previous': rows}


def upstream(en):
    for path in sorted(en.glob('*.xml')):
        if path.name == 'language_settings.xml':
            continue
        root = xml(path.read_bytes())
        if root.tag != 'llsd':
            yield path.name, root


def save(out, version, docs, locale, patches):
    if not re.fullmatch(r'\d+\.\d+\.\d+\.\d+', version):
        raise ValueError('需要完整四段版本号')
    folder = out / 'catalog'
    folder.mkdir(parents=True, exist_ok=False)
    locale = locale.replace(b'\r\n', b'\n')
    xml(locale)
    (out / 'language_settings.xml').write_bytes(locale)
    baseline = {
        'format': 1, 'version': version, 'locale_sha256': digest(locale),
        'entries': sum(1 for root in docs.values() for _ in entries(root)),
        'patches': patches,
        'structure': {name: structure_hash(root) for name, root in sorted(docs.items())},
    }
    for name, root in sorted(docs.items()):
        (folder / Path(name).with_suffix('.json')).write_bytes(encode(root))
    (out / 'baseline.json').write_bytes(encode(baseline))


def upgrade(data, viewer, version, out):
    patches = [registration(name, (viewer / name).read_bytes()) for name in PATCHES]
    xui = viewer / 'skins/default/xui'
    if (xui / 'zh-CN').exists():
        raise ValueError('升级需要未安装简中的副本')
    prior = {p.stem + '.xml': read_json(p) for p in (data / 'catalog').glob('*.json')}
    docs, report = {}, []
    for name, node in upstream(xui / 'en'):
        doc = extract(node)
        if doc:
            docs[name] = doc
            old = prior.pop(name, None)
            if old and structure_hash(old) == structure_hash(doc):
                docs[name] = old
                continue
            report.extend(dict(file=name, **r) for r in migrate(old, doc))
    for name, old in prior.items():
        report.extend(dict(file=name, **r) for r in migrate(old, None))
    if not docs:
        raise ValueError('未发现 XUI 资源')
    save(out, version, docs, (xui / 'zh/language_settings.xml').read_bytes(), patches)
    (out / 'migration.json').write_bytes(encode(report))
    print('迁移结果', dict(Counter(r['reason'] for r in report)))
