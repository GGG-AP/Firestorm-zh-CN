"""Catalog format, protected-token invariants and offline rendering."""
from collections import Counter
from dataclasses import dataclass, field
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
    identity = node.get('name') or ('@value=' + node['value'] if node.get('value') else '')
    path = parent + ((node['tag'], identity),)
    for field, item in node.get('attributes', {}).items():
        yield path, field, item
    for index, item in enumerate(node.get('body', [])):
        if isinstance(item, dict):
            yield path, f'#{index}', item
    for child in node.get('children', []):
        yield from entries(child, path)


def targetable(path):
    # The root can be nameless. Every child needs name or value for native matching.
    return all(identity for tag, identity in path[1:])


def review_state(item):
    """Only JSON booleans are flags. Python also equates 0 and 1 with booleans."""
    flag = item.get('reviewed', False)
    if flag is True:
        return '已复核'
    if flag is not False:
        return '标记异常'
    return '待复核' if item.get('previous') else ''


def structure_hash(node):
    """Protect the source and XUI shape while translations and review flags evolve."""
    def source_only(obj):
        if 'source' in obj:
            return {'source': obj['source']}
        return obj
    skeleton = json.loads(encode(node), object_hook=source_only)
    return digest(encode(skeleton))


@dataclass
class Checks:
    stats: Counter = field(default_factory=Counter)
    warnings: list = field(default_factory=list)

    def warn(self, where, reason):
        self.warnings.append({'location': where, 'reason': str(reason)})

    def display(self):
        for problem in self.warnings[:4]:
            print(f"  {problem['location']} · {problem['reason']}")
        if len(self.warnings) > 4:
            print(f'  …另有 {len(self.warnings) - 4} 项，详见报告')


def fill(item):
    raw = item['source']
    return raw.replace(raw.strip(), item['translation'], 1)


def render(node, *, english=False, checks=None, filename=""):
    """Emit only changed attributes/branches. Matching a node also replaces its value."""
    out = ET.Element(node['tag'])
    if node.get('name'):
        out.set('name', node['name'])
    elif node.get('value'):
        out.set('value', node['value'])
    changed = False
    for key, item in node.get('attributes', {}).items():
        if key not in FIELDS:
            raise ValueError(f'不允许翻译 {key}')
        if item['source'].strip() != item['translation']:
            out.set(key, item['source'] if english else fill(item))
            changed = True
    for child in node.get('children', []):
        if not child.get('name') and not child.get('value'):
            continue  # LLXMLNode cannot match an anonymous child.
        partial = render(child, english=english, checks=checks, filename=filename)
        if partial is not None:
            out.append(partial)
            changed = True
    body = node.get('body', [])
    modified = any(isinstance(x, dict) and x['source'].strip() != x['translation']
                   for x in body)
    if not (modified or changed):
        return None
    if body:
        original = ''.join(x['source'] if isinstance(x, dict) else x for x in body)
        text = ''.join(fill(x) if isinstance(x, dict) else x for x in body)
        if signature(original.strip()) != signature(text.strip()):
            if checks is not None:
                checks.warn(f"{filename} / {node.get('name', node['tag'])}", '正文组合后标记不符，使用英文')
            text = original
        if text.strip():
            out.text = original if english else text
    if node['tag'] == 'notification' and not out.text:
        if checks is not None:
            checks.warn(f"{filename} / {node.get('name')}", '通知缺少正文，保留整条英文通知')
        return None
    return out


def load_catalog(folder):
    files = sorted((folder / 'catalog').glob('*.json'))
    if not files:
        raise ValueError('缺少译文目录')
    for path in files:
        name = path.stem + '.xml'
        if not SAFE_FILE.fullmatch(name):
            raise ValueError(f'文件名不安全 {name}')
        yield name, path


def prepare(root, name, checks):
    """Normalize a disposable copy in memory only. Never rewrite a contributor's data."""
    for path, key, item in entries(root):
        where = name + ' / ' + ' / '.join(n or t for t, n in path) + ' / ' + key
        source = item['source'].strip()
        text = item.get('translation')
        checks.stats['entries'] += 1
        if not targetable(path):
            checks.stats['unreachable'] += 1
            continue
        state = review_state(item)
        if state == '已复核':
            checks.stats['reviewed'] += 1
        if state == '标记异常':
            checks.warn(where, 'reviewed 应为布尔值，自动翻译将跳过此项')
        if set(item) - {'source', 'translation', 'reviewed', 'previous'}:
            checks.warn(where, '未知字段')
        if item.get('previous') and state != '已复核':
            checks.warn(where, '人工译文待复核')
        elif not text:
            checks.warn(where, '缺译')
        else:
            try:
                validate(source, text)
                checks.stats['unchanged'] += int(text == source)
                continue
            except (ValueError, TypeError) as error:
                checks.warn(where, error)
        checks.stats['fallback'] += 1
        item['translation'] = source


def compile_catalog(data, checks=None, references=None):
    checks = checks if checks is not None else Checks()
    baseline = read_json(data / 'baseline.json')
    if baseline['format'] not in (1, 2):
        raise ValueError('未知的目录版本')
    result = {}
    for name, file in load_catalog(data):
        try:
            root = read_json(file)
            prepare(root, name, checks)
            partial = render(root, checks=checks, filename=name)
            if partial is not None:
                payload = ET.tostring(partial, encoding='utf-8', xml_declaration=True, pretty_print=True)
                xml(payload)
                if references is not None:
                    # Mirror only translated slots, never package the full client.
                    ET.SubElement(references, 'file', name=name).append(render(root, english=True))
                result[name] = payload
        except (ValueError, TypeError, KeyError, AttributeError, OSError, ET.XMLSyntaxError) as error:
            checks.warn(name, f'跳过此文件，使用英文 · {error}')
            checks.stats['skipped_files'] += 1
    if not result:
        raise ValueError('没有可用的简中覆盖层，拒绝生成空包')
    try:
        locale = (data / 'language_settings.xml').read_bytes()
        if xml(locale).tag != 'strings':
            raise ValueError('根节点不匹配')
        result['language_settings.xml'] = locale
    except (FileNotFoundError, ValueError, ET.XMLSyntaxError) as error:
        checks.warn('language_settings.xml', f'沿用客户端格式 · {error}')
    if checks.stats['entries'] != baseline.get('entries'):
        checks.warn('baseline.json', '实际条目数与记录不同，请检查是否遗漏文件')
    return result, checks.stats
