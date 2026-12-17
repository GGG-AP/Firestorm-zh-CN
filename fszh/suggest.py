"""Optional translation of unprotected gaps. Only explicit --send uses the API."""
from collections import defaultdict
from contextlib import closing
import json
import os
import re
import sqlite3
from pathlib import Path
import tempfile
from urllib import error, request

from .core import ROOT, TOKEN, digest, encode, entries, load_catalog, read_json, targetable, validate, xml
from .update import protected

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
        identity = node.get('name') or ('@value=' + node.get('value') if node.get('value') else '')
        path += ((node.tag, identity),)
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
    docs, tasks = {}, {}
    for name, path in load_catalog(folder):
        root = docs[path.name] = read_json(path)
        refs = None
        for index, (trail, field, item) in enumerate(entries(root)):
            if item.get('translation') or protected(item) or not targetable(trail):
                continue
            if refs is None:
                try:
                    refs = reference(reference_dir, name)
                except (SyntaxError, OSError, ValueError):
                    print(name, '繁中参考不可用，仅使用英文')
                    refs = defaultdict(list)
            matches = refs[trail, '#' if field.startswith('#') else field]
            original = item['source'].strip()
            masked, markers = protect(original)
            row = {'file': name, 'path': trail, 'field': field, 'en': masked,
                   'zh': matches[0] if len(matches) == 1 else '', 'markers': markers}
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


def results(content):
    # Quarantine duplicate IDs individually. A malformed answer should not lose other batches.
    def keyed(pairs):
        obj = {}
        for key, val in pairs:
            obj[key] = None if key in obj else val
        return obj
    try:
        obj = json.loads(content, object_pairs_hook=keyed)
        return obj if isinstance(obj, dict) else {}
    except (TypeError, ValueError):
        return {}


def process(db, prompt, tasks, limit):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS suggestions (id TEXT PRIMARY KEY, translation TEXT);
        CREATE TABLE IF NOT EXISTS failures (id TEXT PRIMARY KEY, attempts INTEGER);
        CREATE TABLE IF NOT EXISTS usage (ts DEFAULT CURRENT_TIMESTAMP, tokens INTEGER);
    """)
    saved = dict(db.execute('SELECT * FROM suggestions'))
    todo, shared, issues = [], defaultdict(list), []
    for item, row in tasks.values():
        # Location + source are stable across reordered siblings and glossary edits.
        key = digest(encode([row['file'], row['path'], row['field'], item['source'].strip()]))
        if key in saved:
            try:
                validate(item['source'].strip(), saved[key])
                item['translation'] = saved[key]
                continue
            except ValueError:
                pass
        if not shared[key]:
            todo.append((key, item, row))
        shared[key].append(item)
    print(f'空缺 {len(tasks)}，去重后待请求 {len(todo)}，本次请求上限 {limit}')
    if not limit or not todo:
        return issues
    secret = os.environ.get('DEEPSEEK_API_KEY', '')
    if not re.fullmatch(r'sk-[!-~]+', secret):
        print('缺少有效的 DEEPSEEK_API_KEY，未发请求，继续离线处理')
        return [{'reason': '未提供有效 API 密钥'}]
    # With a small request budget, repeated bad replies must not starve the next batch.
    attempts = dict(db.execute('SELECT id, attempts FROM failures'))
    todo.sort(key=lambda task: attempts.get(task[0], 0))
    for i, group in enumerate(batches(todo)):
        if i >= limit:
            break
        payload = [dict(id=f't{j}', **task[2]) for j, task in enumerate(group)]
        try:
            response = send(secret, prompt, payload)
        except ValueError as error:
            issues.append({'reason': str(error)})
            print(error, '保留已完成部分，继续离线构建')
            break
        try:
            tokens = int(response['usage']['total_tokens'])
            with db:
                db.execute('INSERT INTO usage(tokens) VALUES (?)', (tokens,))
            result = results(response['choices'][0]['message']['content'])
        except (KeyError, ValueError, TypeError, IndexError):
            tokens, result = 0, {}
        count = 0
        with db:
            for j, (key, item, row) in enumerate(group):
                try:
                    translated = restore(item['source'].strip(), row['markers'], result.get(f't{j}'))
                except ValueError as exc:
                    db.execute('INSERT OR REPLACE INTO failures VALUES (?,?)',
                               (key, attempts.get(key, 0) + 1))
                    issues.append(dict(file=row['file'], path=row['path'], field=row['field'],
                                       reason=str(exc) if f't{j}' in result else '未返回有效条目'))
                    continue
                db.execute('DELETE FROM failures WHERE id=?', (key,))
                db.execute('INSERT OR REPLACE INTO suggestions VALUES (?,?)', (key, translated))
                for same in shared[key]:
                    same['translation'] = translated
                count += 1
        print(f'请求 {i+1} · {tokens} tokens · 通过 {count}/{len(group)}')
    return issues


def translate(folder, reference_dir, cache, limit):
    home = ROOT / 'translation'
    docs, tasks = collect(folder, reference_dir)
    if not tasks:
        print('没有需要自动翻译的条目。')
        return docs, []
    prompt = ''
    if limit:
        glossary = home / 'glossary.json'
        try:
            terms = read_json(glossary) if glossary.exists() else {}
        except (ValueError, OSError):
            print('术语表不可用，本轮仅使用提示词和界面上下文')
            terms = {}
        prompt = (home / 'prompt.txt').read_text(encoding='utf-8') + json.dumps(
            terms, ensure_ascii=False)
    cache.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(cache)) as db:
        issues = process(db, prompt, tasks, limit)
    return docs, issues


def write_draft(target, docs, issues):
    for filename, doc in docs.items():
        (target / 'catalog' / filename).write_bytes(encode(doc))
    (target / 'translation-issues.json').write_bytes(encode(issues))


def suggest(args):
    if args.export and args.export.exists():
        raise FileExistsError(args.export)
    docs, issues = translate(args.data, args.reference, args.out, args.limit if args.send else 0)
    print(f'本轮异常 {len(issues)}')
    if args.export:
        args.export.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=args.export.parent) as tmp:
            target = Path(tmp) / 'candidate'
            (target / 'catalog').mkdir(parents=True)
            for name in ['baseline.json', 'language_settings.xml', 'migration.json', 'retired.json']:
                src = args.data / name
                if src.is_file():
                    (target / name).write_bytes(src.read_bytes())
            write_draft(target, docs, issues)
            target.rename(args.export)
        print('候选副本', args.export)
