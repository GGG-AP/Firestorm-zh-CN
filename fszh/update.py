"""Extract a reviewable version candidate from installed XUI resources."""
from collections import Counter, defaultdict
from pathlib import Path
import os
import re
import subprocess

from .core import (FIELDS, TEXT_TAGS, TOKEN, encode, entries, load_catalog,
                   read_json, review_state, structure_hash, xml)


def detect_version(viewer):
    exe = viewer / 'Firestorm-Releasex64.exe'
    try:
        if os.name != 'nt' or not exe.is_file():
            return 'local'
        proc = subprocess.run(
            ['powershell.exe', '-NoProfile', '-NonInteractive', '-Command',
             '(Get-Item -LiteralPath $env:FSZH_VIEWER).VersionInfo.FileVersion'],
            env=dict(os.environ, FSZH_VIEWER=str(exe)), text=True, capture_output=True,
            timeout=5, check=True)
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return 'local'
    version = proc.stdout.strip()
    return version if re.fullmatch(r'\d+(?:\.\d+){3}', version) else 'local'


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
    if node.get('name'):
        result['name'] = node.get('name')
    elif node.get('value'):
        result['value'] = node.get('value')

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
    if node.text:
        raw = node.text
        body.append(slot(raw) if node.tag in TEXT_TAGS and eligible(raw) else raw)
    for child in node:
        if isinstance(child.tag, str):
            sub = extract(child)
            if sub:
                children.append(sub)
        if child.tail:
            raw = child.tail
            body.append(slot(raw) if node.tag in TEXT_TAGS and eligible(raw) else raw)
    translated_body = any(isinstance(x, dict) for x in body)
    if not (children or attrs or translated_body):
        return None
    if translated_body or any(x.strip() for x in body):
        result['body'] = body
    if children:
        result['children'] = children
    return result


def group(root):
    by_key = defaultdict(list)
    if root:
        for path, field, row in entries(root):
            # Ignore incidental changes in the number of whitespace-only tails.
            by_key[path, '#' if field.startswith('#') else field].append(row)
    return by_key


def history(rows):
    saved = []
    for row in rows:
        candidates = row.get('previous', [])
        if review_state(row) == '已复核' and row.get('translation'):
            candidates = [{'source': row['source'].strip(), 'translation': row['translation']}]
        for prior in candidates:
            if prior not in saved:
                saved.append(prior)
    return saved


def migrate(old, new):
    """Reuse by file, full control identity, field and English. Never borrow by English alone."""
    previous, current = group(old), group(new)
    for key, rows in current.items():
        before = previous.get(key, [])
        for index, row in enumerate(rows):
            source = row['source'].strip()
            matches = [r for r in before if r['source'].strip() == source]
            unique = sum(r['source'].strip() == source for r in rows) == 1
            if len(matches) == 1 and unique:
                row.update({k: v for k, v in matches[0].items() if k != 'source'})
                continue
            if not before:
                cause = 'new'
            elif len(before) == len(rows) == 1:
                cause = 'changed'
            else:
                cause = 'ambiguous'
            manual = history(before)
            if manual:
                row['previous'] = manual
            yield {'reason': cause, 'path': key[0], 'field': key[1], 'index': index,
                   'source': source, 'previous': before}
    for key, rows in previous.items():
        now = current.get(key, [])
        # Keep disappearing manual entries even in a group of repeated names.
        if not now or len(rows) > 1:
            for prior in rows:
                if any(prior['source'].strip() == n['source'].strip() for n in now):
                    continue
                yield {'reason': 'removed', 'path': key[0], 'field': key[1], 'previous': [prior]}


def save(out, version, docs, locale):
    folder = out / 'catalog'
    folder.mkdir(parents=True, exist_ok=False)
    (out / 'language_settings.xml').write_bytes(locale.replace(b'\r\n', b'\n'))
    baseline = {'format': 2, 'version': version,
                'entries': sum(1 for doc in docs.values() for _ in entries(doc))}
    for name, doc in sorted(docs.items()):
        (folder / Path(name).with_suffix('.json')).write_bytes(encode(doc))
    (out / 'baseline.json').write_bytes(encode(baseline))


def upgrade(data, viewer, version, out):
    xui = viewer / 'skins/default/xui'
    # Extraction ignores the language selector and never reads the installed zh-CN layer.
    en = xui / 'en'
    if not en.is_dir():
        raise ValueError('找不到 skins/default/xui/en')
    prior = {name: read_json(path) for name, path in load_catalog(data)}
    docs, report = {}, []
    for path in sorted(en.glob('*.xml')):
        name = path.name
        if name == 'language_settings.xml':
            continue
        try:
            root = xml(path.read_bytes())
        except (ValueError, SyntaxError, OSError) as exc:
            # A damaged source is not evidence that a control was removed.
            if name in prior:
                docs[name] = prior.pop(name)
            report.append(dict(file=name, reason='unreadable', detail=str(exc)))
            continue
        if root.tag == 'llsd':
            continue
        doc = extract(root)
        if doc:
            old = prior.pop(name, None)
            if old and structure_hash(old) == structure_hash(doc):
                docs[name] = old
            else:
                docs[name] = doc
                report.extend(dict(file=name, **r) for r in migrate(old, doc))
    for name, old in prior.items():
        report.extend(dict(file=name, **r) for r in migrate(old, None))
    if not docs:
        raise ValueError('未发现 XUI 资源')
    locale = xui / 'zh/language_settings.xml'
    if not locale.is_file():
        locale = data / 'language_settings.xml'
    save(out, version or detect_version(viewer), docs, locale.read_bytes())
    archive = data / 'retired.json'
    retired = read_json(archive) if archive.exists() else []
    retired.extend(r for r in report if r['reason'] == 'removed' and history(r['previous']))
    if retired:
        (out / 'retired.json').write_bytes(encode(retired))
    (out / 'migration.json').write_bytes(encode(report))
    print('迁移结果', dict(Counter(r['reason'] for r in report)))
