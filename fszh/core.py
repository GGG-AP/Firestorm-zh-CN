"""Catalog format, protected-token invariants and offline rendering."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re

from lxml import etree as ET

ROOT = Path(__file__).resolve().parents[1]
FIELDS = frozenset("""
    label label_selected title short_title tool_tip text yestext notext
    canceltext ignoretext description longdescription default_text unit_label
""".split())
TEXT_TAGS = frozenset("""
    string text notification floater.string panel.string label text_editor
    message combo_item tooltip playtip global panel_camera_item.text footer
""".split())
TOKEN = re.compile(
    r'https?://[^\s<>"]+|secondlife://\S+|\[[^\]\n]+\]|\{[^{}\n]+\}|<[^<>\n]+>'
    r'|\$\w+|%(?:\d+\$)?[-+0 #]*\d*(?:\.\d+)?[hl]*[a-zA-Z%]|\\[nrt]|[\n\t&]'
    r'|(?:Ctrl|Shift|Alt|Cmd)\+[\w+]+|bobsmith123'
)
MOVABLE = re.compile(r'\[[A-Za-z_]\w*\]|secondlife:///app/[^\s<>]+')
SAFE_FILE = re.compile(r'[a-zA-Z0-9_. -]+\.xml')


def digest(data):
    return sha256(data).hexdigest()


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f'重复键 {key}')
        result[key] = value
    return result


def read_json(path):
    try:
        return json.loads(path.read_text(encoding='utf-8-sig'), object_pairs_hook=unique)
    except ValueError as error:
        raise ValueError(f'{path.name}: {error}') from error


def encode(data):
    return (json.dumps(data, ensure_ascii=False, indent=2) + '\n').encode()


def xml(data):
    node = ET.fromstring(data, ET.XMLParser(resolve_entities=False, no_network=True))
    if node.getroottree().docinfo.doctype:
        raise ValueError('不接受含 DTD 的资源')
    return node


def signature(s):
    """Named variables can move within the same markup scope. Formats cannot."""
    order = []
    scopes = Counter()
    stack = []
    for token in TOKEN.findall(s):
        if MOVABLE.fullmatch(token):
            scopes[tuple(stack), token] += 1
            continue
        order.append(token)
        if token.startswith('</') and stack:
            stack.pop()
        elif token.startswith('<') and not token.endswith('/>'):
            stack.append(len(order))
    return order, scopes


def validate(source, value):
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise ValueError('空译文或首尾多出空白')
    if '⟦' in value or '⟧' in value or '\r' in value:
        raise ValueError('残留临时标记或回车')
    if signature(source) != signature(value):
        raise ValueError('变量、链接、格式或标签范围变化')
    # XML 1.0 character validation, including unpaired surrogates.
    ET.Element('test').text = value


def entries(node, parent=()):
    path = parent + ((node['tag'], node.get('name', '')),)
    for field, item in node.get('attributes', {}).items():
        yield path, field, item
    for index, item in enumerate(node.get('body', [])):
        if isinstance(item, dict):
            yield path, f'#{index}', item
    for child in node.get('children', []):
        yield from entries(child, path)


def structure_hash(node):
    """Protect the source and XUI shape while translations and review flags evolve."""
    def source_only(obj):
        if 'source' in obj:
            return {'source': obj['source']}
        return obj
    skeleton = json.loads(encode(node), object_hook=source_only)
    return digest(encode(skeleton))


def render(node):
    out = ET.Element(node['tag'])
    if 'name' in node:
        out.set('name', node['name'])
    changed = False
    for key, item in node.get('attributes', {}).items():
        if key not in FIELDS:
            raise ValueError(f'不允许翻译 {key}')
        if item['source'].strip() != item['translation']:
            out.set(key, fill(item))
            changed = True
    for child in node.get('children', []):
        partial = render(child)
        if partial is not None:
            out.append(partial)
            changed = True
    body = node.get('body', [])
    modified = any(isinstance(x, dict) and x['source'].strip() != x['translation']
                   for x in body)
    # A translated form may still have a variable-only message after a <tag>.
    # Carry the complete message whenever emitting its notification.
    if modified or (changed and node['tag'] == 'notification'):
        out.text = ''.join(fill(x) if isinstance(x, dict) else x for x in body)
        if node['tag'] == 'notification':
            original = ''.join(x['source'] if isinstance(x, dict) else x for x in body)
            if not out.text.strip() or signature(original.strip()) != signature(out.text.strip()):
                raise ValueError(f"通知正文或标记不完整 {node.get('name')}")
        changed = True
    return out if changed else None


def fill(item):
    raw = item['source']
    return raw.replace(raw.strip(), item['translation'], 1)


def compile_catalog(data):
    baseline = read_json(data / 'baseline.json')
    if baseline['format'] != 1:
        raise ValueError('未知的目录版本')
    folder = data / 'catalog'
    paths = {path.stem + '.xml': path for path in folder.glob('*.json')}
    if set(paths) != set(baseline['structure']):
        raise ValueError(f"文件增删 {sorted(set(paths) ^ set(baseline['structure']))[:5]}")
    result = {}
    stats = Counter()
    problems = []
    for name, file in sorted(paths.items()):
        if not SAFE_FILE.fullmatch(name):
            raise ValueError(name)
        root = read_json(file)
        if structure_hash(root) != baseline['structure'][name]:
            raise ValueError(f'{name} 英文或控件结构被更改，请在升级流程中处理')
        for path, field, item in entries(root):
            try:
                if set(item) - {'source', 'translation', 'reviewed'}:
                    raise ValueError('字段名有误')
                if type(item.get('reviewed', False)) is not bool:
                    raise ValueError('reviewed 必须为布尔值')
                text = item.get('translation')
                validate(item['source'].strip(), text)
                stats['entries'] += 1
                stats['reviewed'] += int(item.get('reviewed', False))
                stats['unchanged'] += int(text == item['source'].strip())
            except ValueError as error:
                problems.append(f'{name} {path[-1]} {field}: {error}')
        if problems:
            continue
        partial = render(root)
        if partial is not None:
            payload = ET.tostring(partial, encoding='utf-8', xml_declaration=True, pretty_print=True)
            xml(payload)
            result[name] = payload
    if problems:
        raise ValueError(f'发现 {len(problems)} 项问题\n' + '\n'.join(problems[:15]))
    locale = (data / 'language_settings.xml').read_bytes()
    if digest(locale) != baseline['locale_sha256'] or xml(locale).tag != 'strings':
        raise ValueError('区域格式配置与基线不符')
    result['language_settings.xml'] = locale
    if not stats['entries'] or stats['entries'] != baseline['entries']:
        raise ValueError('词条数量与基线不符')
    return result, stats
