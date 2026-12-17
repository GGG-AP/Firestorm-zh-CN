# 为什么采用简中覆盖层

以下依据 Firestorm 源码标签 `Firestorm_Release_7.2.5.81788`。链接固定到该版本，升级时可按函数名核对行为。

## 菜单出现后为什么还会回到系统默认

[LLUI::getUILanguage](https://github.com/FirestormViewer/phoenix-firestorm/blob/4ac201fdc56127de27de34567286885f4e75d194/indra/llui/llui.cpp#L285-L329) 依次读取 Language、InstallLanguage、SystemLanguage，最后使用英文。正常路径还会精确匹配 FSEnabledLanguages。未获允许时会把 Language 写回 default，并使用英文。安装器同时处理英文面板中的语言选项与启用列表。语言包用独立的 `zh-CN`，原有 `zh` 保留。

[首选项窗口](https://github.com/FirestormViewer/phoenix-firestorm/blob/4ac201fdc56127de27de34567286885f4e75d194/indra/newview/llfloaterpreference.cpp#L739-L760) 用 default_languages.xml 查找系统默认选项的显示名称，缺项时使用英文标签。新版无需为此改第三个文件。

## 一份界面如何拼起来

[LLDir::findSkinnedFilenames](https://github.com/FirestormViewer/phoenix-firestorm/blob/4ac201fdc56127de27de34567286885f4e75d194/indra/llfilesystem/lldir.cpp#L814-L953) 按默认语言和所选语言查找文件。在当前 XUI 目录，默认层是 en。找不到简中同名文件，已有英文层仍能使用。不会自动尝试繁体。

[普通面板默认使用 CURRENT_SKIN](https://github.com/FirestormViewer/phoenix-firestorm/blob/4ac201fdc56127de27de34567286885f4e75d194/indra/llui/lluictrlfactory.h#L195-L196)，每种语言取一个最具体的文件。[字符串表](https://github.com/FirestormViewer/phoenix-firestorm/blob/4ac201fdc56127de27de34567286885f4e75d194/indra/llui/lltransutil.cpp#L36-L75)和[通知](https://github.com/FirestormViewer/phoenix-firestorm/blob/4ac201fdc56127de27de34567286885f4e75d194/indra/llui/llnotifications.cpp#L1592-L1625)会读取多层皮肤。因此不能假定在用户皮肤中单放一条改译就能叠加到所有界面。工具直接合并安装目录内的个人改译，不碰用户皮肤。其他皮肤仍可能覆盖部分内容。

[LLXMLNode::updateNode](https://github.com/FirestormViewer/phoenix-firestorm/blob/4ac201fdc56127de27de34567286885f4e75d194/indra/llxml/llxmlnode.cpp#L573-L651) 先替换节点正文，再修改已存在的属性，最后在同级节点中按 name 循环查找。更新项没有 name 时改用 value。由此产生三个约束。

1. 覆盖层只写必要属性和能定位的路径。新控件、未翻译的属性和未覆盖的分支直接沿用英文。安装器还会检查标签类型，重名项目无法可靠对齐时保留整组英文。
2. 即使只翻译按钮，父节点正文也会被覆盖。生成通知时必须带上原正文或合格的译文，包括仅有 `[MESSAGE]` 的情况。没有可靠正文时舍弃这条通知的覆盖。
3. 原生合并不比较英文语义。安装器使用包内 `sources.xml` 对照实际英文，逐项检查控件、原文及变量。升级后需要重新运行安装器才能做这轮检查。

## 回退的边界

[LLXMLNode::getLayeredXMLNode](https://github.com/FirestormViewer/phoenix-firestorm/blob/4ac201fdc56127de27de34567286885f4e75d194/indra/llxml/llxmlnode.cpp#L843-L893) 对缺少本地文件和解析失败的处理不同。一个损坏的本地 XML 可以让整次加载失败。[通知加载器](https://github.com/FirestormViewer/phoenix-firestorm/blob/4ac201fdc56127de27de34567286885f4e75d194/indra/llui/llnotifications.cpp#L1592-L1625)还会验证合并后的模板，失败可能导致客户端退出。安装器只放入可解析的覆盖层，跳过问题字段，必要时跳过整份文件。它不常驻，也不能拦截之后的手工破坏或识别所有错译。

文件版本和摘要都不能回答一个按钮今天是否仍表示相同的意思。版本用于展示，摘要用于下载校验、识别两个没有安装记录的旧包、比较文件和检查写入。注册结构不明、目录归属不清、文件在写入期间变动或无法备份时需要保护原件。

## 已验证的范围

- 7.2.5.81788 的已安装试用版资源副本可升级、卸载。保留 624 份 XML。体验资料窗口有两个同名的 `edit_marketplace`，其中一个是标签，另一个是输入框。安装器保留该组英文。
- 7.1.13 的 8 份英文 XUI 与 settings.xml 样本可以生成 8 份覆盖层并撤回注册。样本验证只覆盖资源匹配和文件操作。
- 以上均未证明其他发行版、第三方皮肤或未来版本的实际运行效果。实机验收项目见[发布清单](release.md)。
