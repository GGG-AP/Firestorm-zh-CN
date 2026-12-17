# Firestorm 简体中文

面向 Second Life 的 Firestorm Viewer 简体中文语言包。保留英文和繁体中文，在语言菜单中新增 **简体中文 (Simplified Chinese)**。

**Windows x64**　·　**Firestorm 7.2.5.81788**　·　**r1-beta.1 本地候选版**

[安装与还原](#安装与还原)　·　[提交改译](CONTRIBUTING.md)　·　[维护手册](docs/maintenance.md)　·　[变更记录](CHANGELOG.md)　·　[English](docs/en.md)

> 本项目由社区独立维护。初译使用 DeepSeek 并参考繁体资源，部分表达仍待审阅。早期版通过登录与基础操作测试。候选版修复了通知正文遗漏，尚待实机回归。其他版本、平台及 OpenSim 构建未验证。

## 安装与还原

普通用户只需 Windows 语言包 ZIP，无需 Python、API 密钥或 Git。公开发布后请从 Releases 选择与客户端**完整版本号**相符的压缩包。GitHub 的 Source code 压缩包只供开发使用。

1. 退出 Firestorm。完整解压 ZIP，双击 **Firestorm-zh-CN.cmd**。
2. 确认安装目录和版本，输入 **1**。找不到目录时，输入或拖入包含 `Firestorm-Releasex64.exe` 的文件夹。
3. 用原快捷方式启动。进入 **Preferences → General → Language**，选择简体中文，应用设置后重启。

| 目标 | 操作 |
| --- | --- |
| 确认状态 | 打开工具，查看版本与检测结果。直接回车退出。 |
| 更新早期试用版 | 工具识别出试用版时，关闭客户端并选 **1**。 |
| 恢复原版 | 先切回英文或系统默认并退出，用对应安装包选择 **2**。 |
| 升级客户端或更换其他汉化版本 | 先用旧包还原，再升级。保留原 ZIP 及备份。 |

工具核对三份配置的原始字节和语言目录内容，备份存放在安装目录的 `.fszh-backups`。遇到其他汉化包、不同配置或手工修改时会停止。工具不改主程序、账号和用户偏好。详见[安装范围与排错](docs/install.md)。

## 参与改译

例如要修改“语言”这一行，打开 [panel_preferences_general.json](data/catalog/panel_preferences_general.json)，搜索 `language_textbox`，编辑紧邻的 `translation`。无需重新翻译或提交生成的 XML。

| 需要什么 | 去哪里 |
| --- | --- |
| 报告错译、截断或崩溃 | 在 Issues 中选对应模板，注明版本与界面位置 |
| 讨论术语 | [用词约定](docs/style.md) 和 [小型术语表](translation/glossary.json) |
| 检查译文、离线打包 | [构建与检查](docs/maintenance.md#本地构建) |
| 适配新版本 | [迁移步骤](docs/maintenance.md#适配新版本) |

## 从源码构建

在仓库根目录使用 Python 3.12。首次安装依赖后，检查与打包均可离线完成，无需安装客户端。

```powershell
python -m pip install -r requirements.txt
python -m fszh check
python -m fszh build
```

ZIP 和 SHA-256 文件位于 `dist/`。运行 `python -m fszh audit` 后可在浏览器打开 `work/audit/index.html`，按英文、译文或控件筛选。报告只读取本地数据。

## 项目状态

当前基线包含 626 份可编辑目录文件、18,267 处文本。构建会跳过没有变化的文件，只输出所需的 XML 覆盖层与区域格式。本项目按业余时间维护，欢迎独立构建和贡献。未承诺每次跟进客户端发布。

上游与使用范围见 [NOTICE.md](NOTICE.md)。首次公开发布前请完成[发布清单](docs/release.md)。
