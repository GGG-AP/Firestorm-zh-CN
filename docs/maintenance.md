# 维护手册

## 第一次接手

正式数据在 `data/`。每个 `catalog/*.json` 对应一份 XUI，保留控件层级、可译字段、英文和译文。`baseline.json` 只记录格式、参考版本和条目数。`language_settings.xml` 提供区域格式。若有 `retired.json`，其中保存上游删除的人工成果。旧版原型、私人缓存和 API 密钥均非构建依赖。

使用 Python 3.12，在仓库根目录安装依赖并检查。

```powershell
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
python -m fszh check
python -m fszh build
```

`dist/` 中有 ZIP、SHA-256 和包外的 `.issues.json`。同名成品内容不同会停止写入，请换用 `--revision r2-beta.6` 或新的 `--out`。只改译文时无需客户端，直接编辑、检查并构建即可。

## 适配新版本

用已安装的 Windows Release x64 客户端即可。脚本只读客户端，不读取已装的简中，也不提取语言下拉菜单。若改过英文原文，请改用上游原件。

```powershell
python -m fszh update --viewer "D:\Games\Firestorm"
```

这条命令会提取、迁移、应用本地缓存、校验、合并并打包。默认在 `work/update-日期-时间/` 新建候选目录。Windows 自动读取主程序文件版本，可用 `--version 7.2.5.81788` 指定。版本检测超时（5 秒）、失败或未读到版本号时，以 local 继续构建。需要稳定路径可加 `--out work/next`，目录必须尚不存在。

### 有意使用 DeepSeek 时

把密钥放在当前进程的 `DEEPSEEK_API_KEY` 环境变量中，不要写入仓库、命令历史、截图或 CI。下面的示例会产生费用，最多请求五次。

```powershell
python -m fszh update --viewer "D:\Games\Firestorm" --send --limit 5 --out work/next
```

只发未受保护、能在原生界面定位的空缺。每批最多 30 条，独立请求，携带[简短提示词](../translation/prompt.txt)、[术语参考](../translation/glossary.json)、文件、控件路径、字段、带掩码的英文和可选繁中参考。繁中只在同路径字段唯一匹配时使用。默认模型为 deepseek-flash，调用官方 chat/completions。未加 `--send` 时不会访问模型。单独加 `--send` 最多请求一次。

每批成功结果写入 `work/suggestions.sqlite`。按文件、路径、字段和原文复用，术语或模型变化不会触发整库重译。回复缺项、重复 ID、变量不符时只丢弃问题项。下次优先处理尝试次数较少的项。HTTP、鉴权或连接异常会停止继续请求，保留进度并构建可用部分。工具不会自动重发请求。先核实服务用量再续跑。

离线运行只读缓存，缺少缓存也可以构建。缓存损坏或无法写入时，工具停止付费请求并保留原文件。`update` 和带 `--export` 的 `suggest` 会把已经通过校验的译文留在候选目录中。下次以这份候选作为输入，修好缓存或用 `--cache` 指定新路径。仅写缓存的 `suggest` 遇到缓存错误会报错退出。

- **未手改候选**　再次执行 update，换一个输出目录或省略 `--out`。之前通过校验的结果会复用。
- **已手改候选**　把 `--data work/next` 放在 update 前，以候选为输入，保持同一个 viewer，输出到新目录。
- **只处理已有空缺**　使用 `python -m fszh --data work/next suggest --export work/merged`，默认从缓存离线导出。需要时添加 `--reference "D:\Games\Firestorm\skins\default\xui\zh"` 和付费参数。它不会重新读取英文或打包。
- **想重新翻译指定条目**　只清空需要重译的未保护译文，改用独立缓存 `update --cache work/retry.sqlite`，其余参数照常。已人工确认的译文应优先直接改译。

## 查看结果与合并

假设候选目录为 `work/next`。

| 文件 | 如何使用 |
| --- | --- |
| `migration.json` | 查看 new、changed、ambiguous、removed、unreadable。若大面积删除，先核对上游是否改变资源布局。 |
| `translation-issues.json` | 本轮模型或缓存异常。达到请求上限后剩余的空缺可在构建检查中查看。 |
| `dist/*.issues.json` | 具体缺译、格式异常、待复核和跳过文件的位置。 |
| `dist/*.zip` | 可直接在隔离副本上试装的候选包。 |

```powershell
python -m fszh --data work/next audit --out work/next-report
python -m fszh --data work/next check --report work/next-check.json
```

用浏览器打开 `work/next-report/index.html`，先看“待复核”，再按需查看“空缺”和“同文异译”。修改候选后，用 `python -m fszh --data work/next build --revision r2-beta.6` 重新打包。默认检查把局部问题记入报告，`check --strict` 可用于要求零提示的场合。没有可用覆盖层、输入无法可靠迁移或输出目录冲突仍会停止操作。

确认候选可用后，在 Git 工作区干净的情况下，将候选的 `catalog/`、`baseline.json`、`language_settings.xml` 和存在的 `retired.json` 同步到 `data/`，包括已确认的文件删除。检查 Git 差异，尤其是人工改译和已移除文件。再从正式数据运行 check、测试与 build。不要提交 work、dist、缓存和迁移报告。工具不会自动覆盖正式译库或发布版本。

## 复用与人工保护

| 情况 | 处理 |
| --- | --- |
| 来源结构与英文完全相同 | 整份复用，包括复核标记。 |
| 同文件发生变化 | 按完整标签、name 或 value 路径、字段及英文匹配。仅复用能唯一确定的译文。 |
| 新增、变化或歧义，未受保护 | 旧译留在迁移报告。空缺可以交给模型，未完成时沿用英文。 |
| 已标记 `"reviewed": true`，英文变化 | 旧原文和人工译文进入 `previous`。跳过模型并沿用英文，等待复核。 |
| 已标记的控件消失 | 保存在 `retired.json`，不再写入该界面。 |
| 上游单份英文 XML 读不出来 | 候选保留旧目录文件，记录 unreadable。安装器会再次按实际英文核验。 |

只有 JSON 布尔值 `true` 表示已复核。`false` 或省略表示未标记。其他写法在报告中显示为“标记异常”，自动翻译会跳过。迁移时仍保留已有的人工历史，不把异常标记的译文认作已复核。

复核时填入适合新原文的 `translation` 并设置 `"reviewed": true`。确认后可清理该项的 `previous`。若要主动交回模型，需明确移除保护标记及历史并清空译文。已有非空译文即使校验失败也不会被模型直接替换。诊断和回退只作用于构建副本。

## 代码导航

| 文件 | 职责 |
| --- | --- |
| [update.py](../fszh/update.py) | 从 xui/en 顶层提取，识别增量与人工历史。排除 LLSD、语言选择器、署名与许可等字段。 |
| [suggest.py](../fszh/suggest.py) | 唯一的模型调用入口、分批、验证、缓存与续跑。 |
| [core.py](../fszh/core.py) | 标记、正文和可见属性校验，生成最小覆盖层及对应英文。 |
| [audit.py](../fszh/audit.py) | 生成离线审阅报告。 |
| [package.py](../fszh/package.py) | 只打包指定文件，固定条目顺序与时间。 |
| [Xui.cs](../installer/Xui.cs) | 内存中的 XML 匹配、注册项编辑和本地改译合并。 |
| [Setup.ps1](../installer/Setup.ps1) | 状态、备份、磁盘写入与回滚。 |

若新增可译属性或保护标记，请在 [共享样例](../tests/validation_cases.json) 中补充用例，Python 和 C# 各运行一次。安装工具使用 Windows 自带的 .NET。先阅读[原生加载机制](native.md)，再改动匹配方式。
