# Firestorm 简体中文

## 项目介绍

本项目利用Codex与ChatGPT 6.3Astra 搭建了一套基于Deepseek V4.1Flash 官方API的自动化翻译工作流，及其配套的安装器等工具。已成功为 Second Life 的 Firestorm Viewer 增加 **简体中文 (Simplified Chinese)** 语言包。经我个人测试无明显BUG，体验感觉整体翻译质量较好。如果存在翻译与社区习惯不一致等问题，还请各位大佬批评指正。

*开发背景*：2026年12月16日我第一次玩这个游戏，发现官方只有繁体中文语言包，读起来不舒服。因此耗时不到48h纯Vibe Coding出本产品。为减少AI时代重复造轮子的问题，顺手开源以供有需要的人使用，不保证后续维护。但如果游戏更新，各位玩家应该可以复用工作流，使用自己的API key即可进行AI翻译。

如果你在使用过程中发现问题，有改进建议，或者只是想聊聊天，欢迎在游戏内联系我，我也正在学习这款游戏。我的用户名是 **Pa1ytoxin** （注意是1不是l）。需要正式记录的问题请提Issue。
如果你喜欢本项目，也欢迎通过游戏内L＄打赏支持我，感谢您的每一份心意！

感谢大家的使用，以下是安装说明，[解压缩后开箱即用](../../release)。

**Windows Release x64**　·　开发参考版本 **7.2.5.81788**　·　**v0.1.0-rc.1**

[安装与排错](docs/install.md)　·　[翻译纠错](CONTRIBUTING.md)　·　[维护手册](docs/maintenance.md)　·　[资源加载原理](docs/native.md)　·　[English](docs/en.md)

## 玩家

1. 完全退出 Firestorm。解压整个语言包 ZIP，双击安装器 **Firestorm-zh-CN.cmd**。
2. 确认启动器安装目录后输入 **1**。如未识别，输入包含 `Firestorm-Releasex64.exe` 的目录（以下简称 安装目录）。
3. 从原快捷方式启动，在 **Preferences → General → Language** 选择 **简体中文 (Simplified Chinese)**，应用并重启。

| 接下来想做什么 | 怎么做 |
| --- | --- |
| 客户端升级了，或语言选项消失了 | 退出客户端，重跑安装器选 **1**，必要时重新选语言。 |
| 更新语言包 | 直接用新包里的cmd选 **1**，会自动保留能匹配的个人改译。 |
| 自己改一句 | 编辑安装目录中 `skins/default/xui/zh-CN/` 下的译文，退出客户端后选 **1** 检查。详见[个人改译](docs/install.md#个人改译)。 |
| 卸载 | 先切回英文或系统默认并退出，选 **2**。随后手动删除安装目录中的 `.fszh-backups/`。 |

其他问题请参考[安装与排错](docs/install.md)

## 维护者

译文存放在 [data/catalog](data/catalog)，文件名与上游界面对应。找到英文或控件，修改 `translation`，人工确认后标记 `"reviewed": true`。详见[用词约定](docs/style.md)。

在仓库根目录使用 Python 3.12。安装依赖后，检查和打包均可离线完成。

```powershell
python -m pip install -r requirements.txt
python -m fszh check
python -m fszh build
```

成品在 `dist/`。适配新版只需一条命令。下面的示例不发网络请求。

```powershell
python -m fszh update --viewer "D:\Games\Firestorm"
```

工具会自动提取、复用、合并缓存、检查并在 `work/update-时间/dist/` 生成候选包，原始译库保持不变。按需添加 `--send --limit 5` 付费翻译未受保护的空缺。[维护手册](docs/maintenance.md)介绍如何续跑、复核和提交。

## 验证与范围

社区非官方项目。初译由 DeepSeek 辅助生成，参考随客户端提供的繁体中文。当前翻译有 18,267 处文本。已在 Windows 版 7.2.5.81788 实测安装、语言切换、修复、重启保存和卸载，并验证了部分 7.1.13 资源样本。登录页上方的网页内容仍可能出现繁体和英文。其他平台及 OpenSim 构建未验证。

[变更记录](CHANGELOG.md)　·　[来源与发布状态](NOTICE.md)　·　[公开发布前检查](docs/release.md)
