"""Optional paid translation for *empty* draft slots. No automatic submission."""
from collections import defaultdict
from contextlib import closing
import json
import os
import re
import sqlite3
from pathlib import Path
import tempfile
from urllib import error, request

from .core import (ROOT, SAFE_FILE, TOKEN, digest, encode, entries, read_json, unique, validate,
                   xml, structure_hash)

MODEL = 'deepseek-flash'
ENDPOINT = 'https://api.deepseek.com/chat/completions'
MARK = re.compile(r'⟦\d+⟧')


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def reference(root, filename):
    values = defaultdict(list)
    if not root or not (root / filename).is_file():
        return values

    def visit(node, path):
        path += ((node.tag, node.get('name', '')),)
        for key, val in node.attrib.items():
            values[path, key].append(val)
        body = (node.text or '') + ''.join(c.tail or '' for c in node)
        if body.strip():
            values[path, '#'].append(body.strip())
        for child in node:
            if isinstance(child.tag, str):
                visit(child, path)

    visit(xml((root / filename).read_bytes()), ())
    return values


def protect(text):
    markers = {}

    def mask(match):
        token = f'⟦{len(markers)}⟧'
        markers[token] = match[0]
        return token

    return TOKEN.sub(mask, text), markers


def restore(source, markers, value):
    if not isinstance(value, str) or len(value) > 4 * len(source) + 40:
        raise ValueError('返回类型或长度异常')
    if sorted(MARK.findall(value)) != sorted(markers):
        raise ValueError('标记不完整')
    restored = MARK.sub(lambda m: markers[m[0]], value.strip())
    validate(source, restored)
    return restored


def collect(folder, reference_dir):
    baseline = read_json(folder / 'baseline.json')
    docs, tasks = {}, {}
    for name, checksum in baseline['structure'].items():
        if not SAFE_FILE.fullmatch(name):
            raise ValueError('非法目录名')
        path = folder / 'catalog' / (name[:-4] + '.json')
        root = docs[path.name] = read_json(path)
        if checksum != structure_hash(root):
            raise ValueError(f'{name} 结构变化')
        refs = None
        for index, (trail, field, item) in enumerate(entries(root)):
            if item['translation'] or item.get('reviewed'):
                continue
            if refs is None:
                refs = reference(reference_dir, name)
            matches = refs[trail, '#' if field.startswith('#') else field]
            original = item['source'].strip()
            masked, markers = protect(original)
            row = {'file': name, 'path': trail, 'field': field, 'en': masked,
                   'zh': matches[0] if len(matches) == 1 else '', 'markers': markers}
            # The prompt is versioned separately; changing it never invalidates accepted text.
            tasks[name, index] = (item, row)
    return docs, tasks


def batches(todo):
    group = []
    size = 0
    for task in todo:
        n = len(json.dumps(task[2], ensure_ascii=False))
        if group and (len(group) >= 30 or size + n > 5500):
            yield group
            group, size = [], 0
        group.append(task)
        size += n
    if group:
        yield group


def send(key, prompt, payload):
    body = {
        'model': MODEL, 'thinking': {'type': 'disabled'}, 'max_tokens': 8192,
        'response_format': {'type': 'json_object'},
        'messages': [{'role': 'system', 'content': prompt},
                     {'role': 'user', 'content': json.dumps(payload, ensure_ascii=False)}],
    }
    req = request.Request(ENDPOINT, encode(body), {
        'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json',
    })
    try:
        with request.build_opener(NoRedirect).open(req, timeout=120) as resp:
            return json.load(resp)
    except error.HTTPError as exc:
        raise ValueError(f'服务返回 HTTP {exc.code}，已停止') from None
    except (OSError, ValueError):
        raise ValueError('网络或响应异常，已停止。请先检查用量') from None


def process(db, prompt, tasks, limit):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS suggestions (id TEXT PRIMARY KEY, translation TEXT);
        CREATE TABLE IF NOT EXISTS usage (ts DEFAULT CURRENT_TIMESTAMP, tokens INTEGER);
    """)
    saved = dict(db.execute('SELECT * FROM suggestions'))
    todo = []
    for slot, (item, row) in tasks.items():
        key = digest(encode([MODEL, prompt, slot, row]))
        if key in saved:
            validate(item['source'].strip(), saved[key])
            item['translation'] = saved[key]
        else:
            todo.append((key, item, row))
    print(f'已缓存 {len(tasks)-len(todo)}，待译 {len(todo)}，本次请求上限 {limit}')
    if not limit or not todo:
        return
    secret = os.environ.get('DEEPSEEK_API_KEY', '')
    if not re.fullmatch(r'sk-[!-~]+', secret):
        raise ValueError('请在本机环境配置 DEEPSEEK_API_KEY')
    for i, group in enumerate(batches(todo)):
        if i >= limit:
            break
        payload = [dict(id=f't{j}', **task[2]) for j, task in enumerate(group)]
        response = send(secret, prompt, payload)
        try:
            tokens = int(response['usage']['total_tokens'])
            content = response['choices'][0]['message']['content']
            if not isinstance(content, str):
                raise TypeError
        except (KeyError, ValueError, TypeError, IndexError):
            raise ValueError('API 返回内容不完整，请检查用量') from None
        with db:
            db.execute('INSERT INTO usage(tokens) VALUES (?)', (tokens,))
        result = json.loads(content, object_pairs_hook=unique)
        if not isinstance(result, dict) or set(result) != {r['id'] for r in payload}:
            raise ValueError('返回编号不完整，已停止')
        count = 0
        with db:
            for j, (key, item, row) in enumerate(group):
                try:
                    translated = restore(item['source'].strip(), row['markers'], result[f't{j}'])
                except ValueError as exc:
                    print(row['file'], row['path'][-1], exc)
                    continue
                db.execute('INSERT OR IGNORE INTO suggestions VALUES (?,?)', (key, translated))
                item['translation'] = translated
                count += 1
        print(f'请求 {i+1} · {tokens} tokens · 通过 {count}/{len(group)}')
        if not count:
            raise ValueError('整批未通过，已停止')


def suggest(args):
    if args.limit < 1:
        raise ValueError('--limit 必须为正数')
    if args.export and args.export.exists():
        raise FileExistsError(args.export)
    home = ROOT / 'translation'
    prompt = (home / 'prompt.txt').read_text(encoding='utf-8') + json.dumps(
        read_json(home / 'glossary.json'), ensure_ascii=False)
    docs, tasks = collect(args.data, args.reference)
    if not tasks:
        print('没有空白译文，无需请求。')
        return
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(args.out)) as db:
        process(db, prompt, tasks, args.limit if args.send else 0)
    if args.export:
        args.export.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=args.export.parent) as tmp:
            target = Path(tmp) / 'candidate'
            (target / 'catalog').mkdir(parents=True)
            for name in ['baseline.json', 'language_settings.xml', 'migration.json']:
                src = args.data / name
                if src.is_file():
                    (target / name).write_bytes(src.read_bytes())
            for filename, doc in docs.items():
                (target / 'catalog' / filename).write_bytes(encode(doc))
            target.rename(args.export)
        print('候选副本', args.export)
