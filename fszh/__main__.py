"""Command line interface. Only 'suggest --send' may access the network."""
import argparse
import sys
import tempfile
from pathlib import Path

from lxml import etree as ET

from .core import ROOT, compile_catalog
from .package import package
from .update import upgrade


def main():
    parser = argparse.ArgumentParser(prog='python -m fszh', description='Firestorm 简体中文维护工具')
    parser.add_argument('--data', type=Path, default=ROOT / 'data', help='指定另一套基线和译文')
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('check', help='检查全部资源与占位符')
    build = commands.add_parser('build', help='离线构建 Windows 安装包')
    build.add_argument('--revision', default='r1-beta.1')
    build.add_argument('--out', type=Path, default=ROOT / 'dist')
    update = commands.add_parser('update', help='从未修改的客户端提取新版本，生成独立候选目录')
    update.add_argument('--viewer', required=True, type=Path)
    update.add_argument('--version', required=True)
    update.add_argument('--out', required=True, type=Path)
    report = commands.add_parser('audit', help='生成可筛选的术语和多译法报告')
    report.add_argument('--out', type=Path, default=ROOT / 'work' / 'audit')
    draft = commands.add_parser('suggest', help='为候选目录中的空白译文生成建议，默认离线')
    draft.add_argument('--send', action='store_true', help='授权付费调用 DeepSeek')
    draft.add_argument('--limit', type=int, default=1, help='本轮最多发送的请求数')
    draft.add_argument('--out', type=Path, default=ROOT / 'work' / 'suggestions.sqlite')
    draft.add_argument('--reference', type=Path, help='可选的同版本 xui/zh 目录')
    draft.add_argument('--export', type=Path, help='将缓存建议应用到新副本')
    args = parser.parse_args()
    if args.command == 'build':
        package(args.data, args.out, args.revision)
    elif args.command == 'update':
        compile_catalog(args.data)
        if args.out.exists():
            raise FileExistsError(args.out)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=args.out.parent) as stage:
            result = Path(stage) / 'candidate'
            upgrade(args.data, args.viewer, args.version, result)
            result.rename(args.out)
        print(args.out)
    elif args.command == 'audit':
        from .audit import report
        report(args.data, args.out)
    elif args.command == 'suggest':
        from .suggest import suggest
        suggest(args)
    else:
        files, stats = compile_catalog(args.data)
        print(f"通过 · {stats['entries']} 处文本 · {len(files)} 个 XML · "
              f"{stats['reviewed']} 处标记复核 · {stats['unchanged']} 处保留原文")


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, KeyError, ET.XMLSyntaxError) as exc:
        print(f'未完成 · {exc}', file=sys.stderr)
        sys.exit(1)
