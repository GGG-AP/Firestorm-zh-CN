"""Prepare a deterministic, explicitly allowlisted Windows artifact."""
from io import BytesIO
import re
import zipfile

from lxml import etree as ET

from .core import ROOT, Checks, compile_catalog, digest, encode, read_json


def windows_text(path, bom=False):
    text = path.read_text(encoding='utf-8-sig').replace('\n', '\r\n')
    return text.encode('utf-8-sig' if bom else 'utf-8')


def package(data, out, revision):
    if not re.fullmatch(r'[a-z0-9][a-z0-9.-]{0,31}', revision):
        raise ValueError('修订号只能使用小写字母、数字、短横线和点')
    baseline = read_json(data / 'baseline.json')
    version = baseline['version']
    if not re.fullmatch(r'(?:\d+\.){2,3}\d+|local', version):
        raise ValueError('版本号错误')
    checks = Checks()
    references = ET.Element('sources')
    result, stats = compile_catalog(data, checks, references)
    checks.display()
    manifest = {
        'format': 2, 'viewer': version, 'revision': revision,
        'files': len(result),
        'hashes': {name: digest(body) for name, body in sorted(result.items())},
    }
    parts = {'zh-CN/' + name: body for name, body in result.items()}
    parts['sources.xml'] = ET.tostring(references, encoding='utf-8')
    parts['manifest.json'] = encode(manifest)
    for name in ['Firestorm-zh-CN.cmd', 'Setup.ps1', 'Xui.cs', '使用说明.txt']:
        parts[name] = windows_text(ROOT / 'installer' / name, name.endswith('.ps1'))
    parts['NOTICE.md'] = windows_text(ROOT / 'NOTICE.md')
    # The zip does not include the repository, local state, or any viewer executables.
    stream = BytesIO()
    stem = f'Firestorm-zh-CN-{version}-{revision}'
    with zipfile.ZipFile(stream, 'w') as archive:
        for name, payload in sorted(parts.items()):
            entry = zipfile.ZipInfo(stem + '/' + name, (2000, 1, 1, 0, 0, 0))
            entry.create_system = 0
            entry.external_attr = 0x20
            archive.writestr(entry, payload, zipfile.ZIP_DEFLATED, compresslevel=9)
    out.mkdir(exist_ok=True, parents=True)
    blob = stream.getvalue()
    target = out / (stem + '.zip')
    checksum = target.with_suffix('.zip.sha256')
    stamp = f'{digest(blob)}  {target.name}\n'.encode()
    for path, content in [(target, blob), (checksum, stamp)]:
        if path.exists() and path.read_bytes() != content:
            raise ValueError(f'{path.name} 已存在且内容不同，请更换 --revision 或 --out')
    for path, content in [(target, blob), (checksum, stamp)]:
        if not path.exists():
            with path.open('xb') as file:
                file.write(content)
    report = out / (stem + '.issues.json')
    report.write_bytes(encode(checks.warnings))
    print(target, stats['entries'], '条', len(result), '个 XML')
    if checks.warnings:
        print(len(checks.warnings), '项提示，详见', report)
    print('SHA-256', digest(blob))
    return target
