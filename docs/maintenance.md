# 维护手册

本手册供维护译文、适配新版客户端和打包发布时查阅。只安装和使用请看[安装、改译与卸载](install.md)。

## 数据与日常检查

`data/` 是正式译库：`catalog/` 下每个 JSON 对应一份 XUI，保存控件层级、可译字段、英文和译文；`baseline.json` 记录格式、参考版本和条目数；`language_settings.xml` 保存区域格式；`retired.json` 若存在，保存上游已删除条目的人工成果。

使用 Python 3.12，在仓库根目录运行：

```powershell
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
python -m fszh check
python -m fszh build
```

`dist/` 下会生成 ZIP、`.zip.sha256` 和 `.issues.json`；ZIP 同时包含 `LICENSE` 和 `LICENSES/`。省略 `--revision` 时，`build` 按包内文件生成本地修订号；发布时再用 `--revision` 指定正式号。同名 ZIP 内容不同会报错。

## 适配新版客户端

工具只读已安装客户端的英文资源；英文资源若被改过，请改用上游原件。

```powershell
python -m fszh update --viewer "D:\Games\Firestorm"
```

这条命令会提取、迁移、复用缓存、检查并打包。默认新建 `work/update-日期-时间/`；`--out work/next` 可指定位置，目录必须不存在。Windows 上会读取主程序版本，超时或失败时记为 `local`；也可用 `--version` 指定。

### 可选：用 DeepSeek 补空缺

先在当前进程设置 `DEEPSEEK_API_KEY`。以下示例会产生费用：

```powershell
python -m fszh update --viewer "D:\Games\Firestorm" --send --limit 5 --out work/next
```

`--limit` 是请求次数（默认 1）。不加 `--send` 不会联网，只读已有缓存，没有缓存也能构建。默认模型为 `deepseek-flash`。

只发送译文为空、未受复核保护且能在原生界面定位的空缺。每批最多 30 条，携带[提示词](../translation/prompt.txt)、[术语表](../translation/glossary.json)、文件、控件路径、字段、带掩码的英文和可选的繁体中文参考；繁体中文仅在相同路径和字段唯一匹配时提供。

结果存入 `work/suggestions.sqlite`，按文件、路径、字段和原文复用。回复缺项、重复 ID、变量或格式不符时，只作废对应条目。

请求出错会停止本轮，保留已通过校验的结果。缓存损坏或无法写入时会停止付费请求，已得到的结果仍会进入候选；不带 `--export` 的 `suggest` 此时会直接报错。

### 续跑与局部重做

`--data` 是全局参数，要写在子命令前面。

- **未手改候选**：再次运行 `update` 即可，缓存中已通过校验的结果会自动复用。
- **已手改候选**：`python -m fszh --data work/next update --viewer "D:\Games\Firestorm" --out work/next2`
- **只处理已有空缺**：`python -m fszh --data work/next suggest --export work/merged`。默认离线导出；需要时再加 `--reference "D:\Games\Firestorm\skins\default\xui\zh"` 或付费参数。它不会重新读取英文，也不打包。
- **只重译指定条目**：清空需要重译的未保护译文，再改用独立缓存（例如 `--cache work/retry.sqlite`）运行 `update`。

## 审阅候选并合入正式数据

假设候选目录是 `work/next`。

| 文件 | 用途 |
| --- | --- |
| `migration.json` | 未直接复用条目的原因：`new`、`changed`、`ambiguous`、`removed`、`unreadable`。出现大面积 `removed` 时，先确认上游目录结构是否变了。 |
| `translation-issues.json` | 本轮模型或缓存异常。请求额度用完后的剩余空缺，可在构建检查中查看。 |
| `dist/*.issues.json` | 缺译、格式异常、待复核及整份跳过的文件和位置。 |
| `dist/*.zip` | 可在隔离的客户端副本上试装的语言包。 |

```powershell
python -m fszh --data work/next audit --out work/next-report
python -m fszh --data work/next check --report work/next-check.json
```

用浏览器打开 `work/next-report/index.html`，先看“待复核”，再按需查看“空缺”和“同文异译”。修改候选后，用 `python -m fszh --data work/next build` 重新打包；`check --strict` 在有提示时返回非零。

确认后，将候选的 `catalog/`、`baseline.json`、`language_settings.xml` 和存在时的 `retired.json` 复制回 `data/`，包括已确认的文件删除。查看 Git 差异，再从正式数据运行测试、`check` 和 `build`。工具不会自动改正式译库，也不要提交 `work/`、`dist/`、缓存或报告。

## 复用与人工保护

| 情况 | 处理 |
| --- | --- |
| 来源结构与英文完全相同 | 整份复用，复核标记一并保留。 |
| 同一文件有变化 | 按完整标签与 name/value 路径、字段和英文匹配，仅复用唯一确定的译文。 |
| 新增、变化或歧义，且未受保护 | 旧译留在迁移报告；空缺可交给模型，否则沿用英文。 |
| 已标 `"reviewed": true`，但英文有变化 | 旧原文和人工译文进入 `previous`；跳过模型并显示英文，等待复核。 |
| 已复核的控件被上游删除 | 收进 `retired.json`，不再写入界面。 |
| 上游某份英文 XML 无法读取 | 候选保留原文件并记为 `unreadable`；安装器仍会按实际英文再核验。 |

只有 JSON 布尔值 `true` 才算已复核；`false` 或省略表示未标记。其他写法会显示“标记异常”，模型会跳过。

复核时，把新译文写进 `translation` 并设 `"reviewed": true`；确认后可删除 `previous`。

## 手动指定目录与从源码运行

### 直接运行 Setup.ps1

自动找不到客户端或需要通过脚本调用时才使用。解压语言包后，在解压目录打开 Windows PowerShell：

```powershell
.\Setup.ps1 -Action Status -Root "D:\Games\Firestorm"
```

`Action` 可为 `Status`（只查看）、`Install`（安装、更新或修复）、`Restore`（卸载）或 `Menu`（默认交互菜单）。`Install` 和 `Restore` 会直接修改文件。

### 从源码目录运行安装器

仓库里的 `installer/` 只有安装工具。按上文构建，把 `dist/` 中的 ZIP 解压到 `dist/` 并保留解压出的文件夹，再运行仓库里的 `installer\Firestorm-zh-CN.cmd`。只有一份语言包时直接使用；有多份时，选 `1` 后按编号选择。查看状态和卸载无需选包。

以 `-Action Install` 直接安装而仓库中有多份包时，脚本会拒绝执行；请运行选定解压目录里的 `Setup.ps1`。`Setup.ps1` 要保留 UTF-8 BOM，Windows PowerShell 5.1 需要它正确读取中文。

## 代码导航

| 文件 | 职责 |
| --- | --- |
| [update.py](../fszh/update.py) | 从 `xui/en` 顶层提取，识别增量与人工历史；排除 LLSD、语言选择器和署名等字段。 |
| [suggest.py](../fszh/suggest.py) | 唯一的模型调用入口，负责分批、验证、缓存与续跑。 |
| [core.py](../fszh/core.py) | 校验保护标记、正文和可见属性，生成最小覆盖层及英文对照。 |
| [audit.py](../fszh/audit.py) | 生成离线审阅报告。 |
| [package.py](../fszh/package.py) | 生成确定性 ZIP、修订号和哈希，并打包许可文件。 |
| [Xui.cs](../installer/Xui.cs) | 内存中的 XML 匹配、注册项编辑和本地改译合并。 |
| [Setup.ps1](../installer/Setup.ps1) | 状态、备份、磁盘写入与回滚。 |

新增可译属性或保护标记时，先在[共享样例](../tests/validation_cases.json)中补用例，让 Python 和 C# 各跑一次。改动匹配逻辑前，先读[原生加载机制](native.md)；安装器使用 Windows 自带的 .NET。