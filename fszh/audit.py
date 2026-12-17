"""Self-contained reviewer report. No external assets or remote content."""
from collections import Counter, defaultdict
import json
import re

from .core import ROOT, encode, entries, read_json, review_state


def summarize(data):
    groups = defaultdict(list)
    hits = {}
    glossary = ROOT / 'translation/glossary.json'
    for term in read_json(glossary) if glossary.exists() else {}:
        hits[term] = re.compile(r'\b' + re.escape(term) + r's?\b', re.I)
    counts = Counter()
    for file in sorted((data / 'catalog').glob('*.json')):
        for trail, key, item in entries(read_json(file)):
            source = item['source'].strip()
            text = item.get('translation') or ''
            context = ' / '.join(n or tag for tag, n in trail)
            state = review_state(item)
            previous = [] if state == '已复核' else item.get('previous', [])
            groups[source].append([text, file.stem, context, key, state, previous])
            counts.update(term for term, rx in hits.items() if rx.search(source))
    rows = []
    for source, occurrences in groups.items():
        variants = Counter(row[0] for row in occurrences)
        flags = []
        if any(row[4] == '标记异常' for row in occurrences):
            flags.append('标记异常')
        if any(row[5] for row in occurrences):
            flags.append('待复核')
        if len(variants) > 1:
            flags.append('同文异译')
        if source in variants:
            flags.append('保留原文')
        if '' in variants:
            flags.append('空缺')
        if flags:
            rows.append([source, flags, variants, occurrences])
    return sorted(rows, key=lambda row: (-len(row[3]), row[0])), counts


def report(data, out):
    rows, counts = summarize(data)
    out.mkdir(exist_ok=True, parents=True)
    template = (ROOT / 'fszh/report.html').read_text(encoding='utf-8')
    payload = json.dumps([rows, counts], ensure_ascii=False).replace('<', r'\u003c')
    (out / 'index.html').write_bytes(template.replace('/*DATA*/', payload).encode())
    (out / 'audit.json').write_bytes(encode({'rows': rows, 'term_counts': counts}))
    print(out / 'index.html', len(rows), '组候选，含原样保留的专名、单位和示例')
