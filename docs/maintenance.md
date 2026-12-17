# 维护手册

## 数据如何流动

```text
上游干净客户端 ── update ──→ 候选目录与迁移报告
                                  │
                     人工改译或可选的付费建议
                                  ↓
                           审阅、检查、合并
                                  ↓
 data/catalog + baseline.json + language_settings.xml
                ├── check  → 结构、变量与覆盖层校验
                ├── audit  → 离线审阅页面
                └── build  → Windows ZIP 与 SHA-256
```

`data/` 是正式基线。每个 JSON 对应一份 XUI 文件，保留有意义的控件层级、名称、可译属性、正文片段和空白。字符串形式的正文片段属于受保护的原始内容，包括只有变量的通知。对象中的 source 保留原始空白，translation 只填写译文内容。reviewed 是可选的人工复核标记。

baseline.json 记录版本、注册配置的插入位置和前后哈希、目录结构指纹及条目数。结构哈希排除译文和复核状态。基线、安装脚本与翻译文件改动应分别审阅，哈希检查不能代替代码审查。

## 本地构建

从根目录运行。推荐 Python 3.12，可在 Windows PowerShell 中用虚拟环境，无需激活脚本。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m fszh check
.\.venv\Scripts\python.exe -m fszh audit
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m fszh build --revision r1-beta.1
```

后面的示例用 python 指代上述解释器。构建不需要客户端、API、旧版 SQLite 或原型脚本。每个成品只包含 XML 覆盖层、安装工具、说明、来源和注册清单。相同环境中 ZIP 条目顺序、时间戳及脚本换行固定。请为不同内容选择新的修订号或输出目录。

## 适配新版本

只从对应发行版的未修改 Windows 客户端提取。使用四段完整版本，核对主程序属性。不得直接对已装汉化的目录生成基线。以下路径和版本号仅作示例。

```powershell
python -m fszh update --viewer "D:\Games\CleanFirestorm" --version 7.2.5.81788 --out work/next
python -m fszh --data work/next audit --out work/next-report
python -m fszh --data work/next check
```

1. 阅读 work/next/migration.json。new 为新增，changed 带旧译，ambiguous 表示同名控件有多个候选，removed 保留删除记录。若大量条目变化，先核对上游结构。
2. 文件结构未变则原样沿用。结构变化时，只自动继承文件内控件完整命名路径、字段及英文内容匹配且唯一的译文。重名控件无法可靠区分时留空。changed 不会继承旧复核状态。
3. 填写空白项或走下面的可选流程。空白、丢失变量、移动控制符、结构变动或通知正文缺失会阻止构建。
4. 用 --data 指向候选目录构建，在测试安装上验收。通过后独立提交基线、language_settings.xml 和 catalog 的增删改，确保旧文件也纳入差异审查。不要提交 work 或 migration.json。

提取范围限 xui/en 顶层可识别的界面字段。排除 widgets、LLSD 数据、语言选择器、原版署名与许可正文和部分内部标识。新增目录、控件、语言代码与上游安装结构需要人工核查。注册脚本目前仅支持本项目对应的 Windows Release x64 布局。

## 可选的 DeepSeek 建议

仅扫描空白且没有人工复核标记的译文。默认不会发请求。先在本机配置进程环境变量 DEEPSEEK_API_KEY，勿写入文件或命令历史，切勿向仓库、Issue 或 CI 提交。没有空缺时不读取凭证。

```powershell
python -m fszh --data work/next suggest --reference "D:\Games\CleanFirestorm\skins\default\xui\zh"
```

下列命令会产生费用，示例最多发一个请求，每批最多 30 条。外发内容包括术语、控件上下文、英文及可选繁中参考。接口为 DeepSeek 官方 chat/completions，使用 deepseek-flash，独立请求和 JSON 模式。

```powershell
python -m fszh --data work/next suggest --send --limit 1 --export work/suggested
```

如果需要引用繁体，发送和导出时传相同的 --reference。按请求上限显式续跑，网络错误会停止，不自动重复扣费。已通过校验的建议保存在 work/suggestions.sqlite，按模型、提示词、上下文和原文区分。相同参数去掉 --send 可以离线导出。每次导出需选择新目录。对建议逐条或分组核对后再合并。不会自动标记人工复核。

## 代码入口

| 文件 | 负责内容 |
| --- | --- |
| fszh/core.py | 结构指纹、受保护标记、输出最小 XML |
| fszh/update.py | 上游提取、迁移与三处注册项 |
| fszh/suggest.py | 唯一的外部模型调用入口 |
| fszh/audit.py、report.html | 本地审阅页面与 JSON 报告 |
| fszh/package.py | 白名单打包与摘要 |
| installer/Setup.ps1 | 目录检测、状态判断、备份、安装、还原 |

如需更换模型，先跑离线模拟测试。涉及提取规则时还要用同版干净资源做一次往返迁移，检查结构与译文无意外差异。
