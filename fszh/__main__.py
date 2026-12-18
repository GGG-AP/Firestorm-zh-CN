"""Command line interface. Only --send may access the network."""
import argparse
from datetime import datetime
import sys
import tempfile
from pathlib import Path

from lxml import etree as ET

from .core import ROOT, Checks, compile_catalog, encode
from .package import package
from .update import upgrade


REVISION = 'r2-beta.5'


def main():
    parser = argparse.ArgumentParser(prog='python -m fszh', description='Firestorm 简体中文维护工具')
    parser.add_argument('--data', type=Path, default=ROOT / 'data', help='指定另一套基线和译文')
    commands = parser.add_subparsers(dest='command', required=True)
    check = commands.add_parser('check', help='检查覆盖层，输出待处理项')
    check.add_argument('--strict', action='store_true', help='提醒也返回非零状态')
    check.add_argument('--report', type=Path, default=ROOT / 'work' / 'issues.json')
    build = commands.add_parser('build', help='离线构建 Windows 安装包')
    build.add_argument('--revision', default=REVISION)
    build.add_argument('--out', type=Path, default=ROOT / 'dist')
    update = commands.add_parser('update', help='从客户端提取增量、复用译文并构建候选包')
    update.add_argument('--viewer', required=True, type=Path)
    update.add_argument('--version', help='可选，Windows 默认读取主程序版本')
    update.add_argument('--cache', type=Path, default=ROOT / 'work' / 'suggestions.sqlite')
    update.add_argument('--revision', default=REVISION)
    update.add_argument('--out', type=Path,
                        default=ROOT / 'work' / datetime.now().strftime('update-%Y%m%d-%H%M%S'),
                        help='新建候选目录，默认 work/update-时间')
    report = commands.add_parser('audit', help='生成可筛选的术语和多译法报告')
    report.add_argument('--out', type=Path, default=ROOT / 'work' / 'audit')
    draft = commands.add_parser('suggest', help='为候选目录中的空白译文生成建议，默认离线')
    for sub in (update, draft):
        sub.add_argument('--send', action='store_true', help='授权付费调用 DeepSeek')
        sub.add_argument('--limit', type=int, default=1, help='本轮最多请求次数，默认 1')
    draft.add_argument('--out', type=Path, default=ROOT / 'work' / 'suggestions.sqlite')
    draft.add_argument('--reference', type=Path, help='可选的同版本 xui/zh 目录')
    draft.add_argument('--export', type=Path, help='将缓存建议应用到新副本')
    args = parser.parse_args()
    if getattr(args, 'limit', 1) < 1:
        parser.error('--limit 必须为正整数')
    if args.command == 'build':
        package(args.data, args.out, args.revision)
    elif args.command == 'update':
        if args.out.exists():
            raise FileExistsError(args.out)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=args.out.parent) as stage:
            result = Path(stage) / 'candidate'
            upgrade(args.data, args.viewer, args.version, result)
            from .suggest import translate, write_draft
            docs, issues = translate(result, args.viewer / 'skins/default/xui/zh',
                                     args.cache, args.limit if args.send else 0)
            write_draft(result, docs, issues)
            result.rename(args.out)
        print('候选目录', args.out)
        package(args.out, args.out / 'dist', args.revision)
    elif args.command == 'audit':
        from .audit import report
        report(args.data, args.out)
    elif args.command == 'suggest':
        from .suggest import suggest
        suggest(args)
    else:
        checks = Checks()
        files, stats = compile_catalog(args.data, checks)
        checks.display()
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_bytes(encode(checks.warnings))
        print(f"{stats['entries']} 处文本 · {len(files)} 个 XML · {stats['reviewed']} 处已复核 · "
              f"{stats['unreachable']} 处路径缺少标识 · {stats['fallback']} 处校验后沿用英文 · {len(checks.warnings)} 项提示", args.report)
        if checks.warnings and args.strict:
            sys.exit(1)


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, KeyError, ET.XMLSyntaxError) as exc:
        print(f'未完成 · {exc}', file=sys.stderr)
        sys.exit(1)
