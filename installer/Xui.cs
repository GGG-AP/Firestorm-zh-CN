// Built by Windows PowerShell 5.1 using the system .NET Framework.
// All viewer writes and backups live in Setup.ps1. These helpers only transform XML.
using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
using System.Text;
using System.Text.RegularExpressions;
using System.Xml;
using System.Xml.Linq;

public static class Registration
{
    const string Marker = "<!--Firestorm-zh-CN-->";
    static readonly UTF8Encoding Utf8 = new UTF8Encoding(false, true);

    public static XElement Read(byte[] bytes)
    {
        var settings = new XmlReaderSettings { DtdProcessing = DtdProcessing.Prohibit, XmlResolver = null };
        using (var r = XmlReader.Create(new MemoryStream(bytes), settings))
            return XElement.Load(r, LoadOptions.PreserveWhitespace | LoadOptions.SetLineInfo);
    }

    // XML selects the real element. Splice only our own bytes to preserve comments,
    // attribute order, BOM and line endings, including edits made after installation.
    static int Offset(string text, XElement node)
    {
        var info = (IXmlLineInfo)node;
        int pos = 0;
        for (int n = 1; n < info.LineNumber; ++n)
            pos = text.IndexOf('\n', pos) + 1;
        pos += info.LinePosition - 2;
        if (text.Length > 0 && text[0] == '\uFEFF' && info.LineNumber == 1) ++pos;
        if (pos < 0 || text[pos] != '<') throw new InvalidDataException("XML 位置无法确认");
        return pos;
    }

    static XElement Group(string kind, XElement root)
    {
        if (kind == "menu")
            return root.Descendants("combo_box").SingleOrDefault(e => (string)e.Attribute("name") == "language_combobox");
        if (kind == "labels") return root;
        var key = root.Descendants("key").SingleOrDefault(e => e.Value == "FSEnabledLanguages");
        if (key == null) return null;
        var map = key.ElementsAfterSelf().FirstOrDefault();
        if (map == null || map.Name != "map") throw new InvalidDataException("启用列表类型不符");
        return map.Elements("array").Single();
    }

    static string Code(string kind, XElement e)
    {
        if (kind == "settings") return e.Name == "string" ? e.Value.Trim() : null;
        return (string)e.Attribute(kind == "menu" ? "value" : "name");
    }

    public static byte[] Edit(string kind, byte[] bytes, bool remove, bool legacy)
    {
        var root = Read(bytes);
        var group = Group(kind, root);
        if (group == null)
        {
            if (remove) return bytes;
            // A future build may no longer use this filter. Do not invent a setting.
            if (kind == "settings" && root.Name == "llsd" && root.Element("map") != null)
                return null;
            throw new InvalidDataException("未找到 " + kind + " 的语言注册位置");
        }
        string raw = Utf8.GetString(bytes);
        var existing = group.Elements().SingleOrDefault(e => Code(kind,e) == "zh-CN");
        string output;
        if (remove)
        {
            if (existing == null) return bytes;
            int start = Offset(raw, existing);
            var own = existing.PreviousNode;
            while (own is XText && String.IsNullOrWhiteSpace(((XText)own).Value))
                own = own.PreviousNode;
            bool marked = own is XComment && ((XComment)own).Value == "Firestorm-zh-CN";
            if (!marked && !legacy) return bytes;
            if (!marked && kind == "menu" && (string)existing.Attribute("name") != "Simplified Chinese")
                return bytes;
            if (!marked && kind == "labels" && (string)existing.Attribute("value") != "系统默认")
                return bytes;
            if (existing.HasElements) throw new InvalidDataException("语言项含未知子节点");
            int end = raw.IndexOf('>', start) + 1;
            if (!existing.IsEmpty) end = raw.IndexOf('>', raw.IndexOf("</", end)) + 1;
            if (marked)
            {
                start = raw.LastIndexOf(Marker, start, StringComparison.Ordinal);
                if (start < 0) throw new InvalidDataException("无法识别安装标记");
            }
            else
            {
                // Early releases appended one line after the Traditional Chinese item.
                int line = raw.LastIndexOf('\n', start);
                if (line >= 0 && raw.Substring(line, start-line).Trim() == "")
                {
                    if (kind == "labels") {
                        start = line + 1;
                        if (end < raw.Length && raw[end] == '\r') ++end;
                        if (end < raw.Length && raw[end] == '\n') ++end;
                    } else {
                        start = line > 0 && raw[line-1] == '\r' ? line-1 : line;
                    }
                }
            }
            output = raw.Remove(start, end-start);
        }
        else if (kind == "menu" && existing != null &&
                 (string)existing.Attribute("name") == "Simplified Chinese" &&
                 (string)existing.Attribute("label") == "简体中文 (Simplified Chinese)" &&
                 (legacy || (existing.PreviousNode is XComment && ((XComment)existing.PreviousNode).Value == "Firestorm-zh-CN")))
        {
            // The former bilingual label gets clipped in the collapsed selector.
            // Update only our literal label, leaving any customized label untouched.
            int start = Offset(raw, existing);
            const string label = "label=\"简体中文 (Simplified Chinese)\"";
            int pos = raw.IndexOf(label, start, raw.IndexOf('>', start) - start, StringComparison.Ordinal);
            if (pos < 0) return bytes;
            output = raw.Remove(pos, label.Length).Insert(pos, "label=\"简体中文\"");
        }
        else
        {
            if (existing != null || kind == "labels") return bytes;
            var anchor = group.Elements().FirstOrDefault(e => Code(kind,e) == "zh")
                      ?? group.Elements().FirstOrDefault(e => Code(kind,e) == "en");
            if (anchor == null) throw new InvalidDataException("无法识别语言选项结构");
            if (kind == "menu" && anchor.Name != "combo_box.item")
                throw new InvalidDataException("语言菜单类型不符");
            string item = kind == "menu"
                ? "<combo_box.item enabled=\"true\" label=\"简体中文\" name=\"Simplified Chinese\" value=\"zh-CN\" />"
                : "<string>zh-CN</string>";
            output = raw.Insert(Offset(raw, anchor), Marker + item);
        }
        byte[] result = Utf8.GetBytes(output);
        var groupAfter = Group(kind, Read(result));
        if (groupAfter.Elements().Count(e => Code(kind,e) == "zh-CN") != (remove ? 0 : 1))
            throw new InvalidDataException("注册项核验失败");
        return result;
    }
}

public class Overlay
{
    // Compare against the running viewer's English XML, not just a version number.
    readonly Dictionary<string,XElement> sources;
    public readonly List<string> Warnings = new List<string>();
    public int Custom;
    static readonly HashSet<string> TextFields = new HashSet<string>(
        ("label label_selected title short_title tool_tip text yestext notext canceltext " +
         "ignoretext description longdescription default_text unit_label").Split(' '));
    static readonly Regex Tokens = new Regex(
        @"https?://[^\s<>""]+|secondlife://\S+|\[[^\]\n]+\]|\{[^{}\n]+\}|<[^<>\n]+>" +
        @"|\$\w+|%(?:\d+\$)?[-+0 #]*\d*(?:\.\d+)?[hl]*[a-zA-Z%]|\\[nrt]|[\n\t&]" +
        @"|(?:Ctrl|Shift|Alt|Cmd)\+[\w+]+|bobsmith123");

    public Overlay(byte[] reference)
    {
        sources = Registration.Read(reference).Elements("file")
            .ToDictionary(e => (string)e.Attribute("name"), e => e.Elements().Single());
    }

    static string Key(XElement x)
    {
        string name = (string)x.Attribute("name");
        return !String.IsNullOrEmpty(name) ? name : (string)x.Attribute("value") ?? "";
    }

    static string Body(XElement x)
    {
        if (x == null) return "";
        string text = String.Concat(x.Nodes().OfType<XText>().Select(t => t.Value));
        return String.IsNullOrWhiteSpace(text) ? "" : text;
    }

    static string Field(XElement x, string field)
    {
        if (field == "#") return Body(x);
        return x == null ? null : (string)x.Attribute(field);
    }

    static string[] Signature(string s)
    {
        var ordered = new List<string>();
        var named = new List<string>();
        var scopes = new Stack<int>();
        foreach (Match match in Tokens.Matches(s))
        {
            string value = match.Value;
            if (Regex.IsMatch(value, @"^\[[A-Za-z_]\w*\]$") || value.StartsWith("secondlife:///app/")) {
                named.Add(String.Join("/", scopes) + ":" + value);
            } else {
                ordered.Add(value);
                if (value.StartsWith("</") && scopes.Count > 0) scopes.Pop();
                else if (value.StartsWith("<") && !value.EndsWith("/>")) scopes.Push(ordered.Count);
            }
        }
        named.Sort(StringComparer.Ordinal);
        ordered.AddRange(named);
        return ordered.ToArray();
    }

    // Three-way merge. An edit wins over the new package when safe for the live field.
    string Choose(string path, string key, XElement en, XElement pack, XElement source,
                  XElement local, XElement previous)
    {
        string original = Field(en,key);
        if (String.IsNullOrWhiteSpace(original)) return null;
        string user = Field(local,key);
        string incoming = Field(pack,key);
        string was = Field(source,key);
        if (!String.IsNullOrWhiteSpace(user) && user != Field(previous,key))
        {
            if ((String.IsNullOrEmpty(was) || was.Trim() == original.Trim()) &&
                Signature(original.Trim()).SequenceEqual(Signature(user.Trim()))) {
                ++Custom;
                return user;
            }
            Warnings.Add(path + " " + key + " 本地译文与当前英文或标记不符，原件已备份");
        }
        if (String.IsNullOrWhiteSpace(incoming)) return null;
        if ((String.IsNullOrEmpty(was) && !path.StartsWith("language_settings.xml/", StringComparison.Ordinal)) ||
            (!String.IsNullOrEmpty(was) && was.Trim() != original.Trim()) ||
            !Signature(original.Trim()).SequenceEqual(Signature(incoming.Trim()))) {
            Warnings.Add(path + " " + key + " 英文或标记变化，沿用英文");
            return null;
        }
        return incoming;
    }

    // LLXMLNode::updateNode matches siblings by name, or value for nameless items.
    // Repeated keys are positional; omit ambiguous partial groups rather than shifting labels.
    static Dictionary<string,XElement[]> Index(XElement x)
    {
        if (x == null) return new Dictionary<string,XElement[]>();
        return x.Elements().Where(e => Key(e) != "").GroupBy(Key).ToDictionary(g => g.Key, g => g.ToArray());
    }

    static XElement At(Dictionary<string,XElement[]> groups, string key, int count, int i, XName tag)
    {
        XElement[] matches;
        if (!groups.TryGetValue(key, out matches) || matches.Length != count || matches[i].Name != tag)
            return null;
        return matches[i];
    }

    XElement Merge(string path, XElement en, XElement pack, XElement source,
                   XElement local, XElement previous)
    {
        var result = new XElement(en.Name);
        var id = !String.IsNullOrEmpty((string)en.Attribute("name")) ? en.Attribute("name") : en.Attribute("value");
        if (id != null) result.Add(new XAttribute(id));
        bool used = false;
        foreach (var a in en.Attributes().Where(a => TextFields.Contains(a.Name.LocalName))) {
            string text = Choose(path,a.Name.LocalName,en,pack,source,local,previous);
            if (text == null || text == a.Value) continue;
            result.SetAttributeValue(a.Name,text);
            used = true;
        }
        string body = Body(en);
        string translated = Choose(path,"#",en,pack,source,local,previous);
        if (!String.IsNullOrEmpty(translated) && translated.Trim() != body.Trim()) used = true;
        // The viewer replaces even an omitted value when any part of this node matches.
        if (body.Length != 0) result.Add(new XText(translated ?? body));
        if (en.HasElements) {
            var packages = Index(pack);
            var refs = Index(source);
            var edits = Index(local);
            var old = Index(previous);
            foreach (var group in Index(en)) {
                string key = group.Key;
                if (!packages.ContainsKey(key) && !edits.ContainsKey(key)) continue;
                int count = group.Value.Length;
                var builds = new List<XElement>();
                for (int i=0; i<count; ++i) {
                    XElement child = group.Value[i];
                    var p = At(packages,key,count,i,child.Name);
                    var l = At(edits,key,count,i,child.Name);
                    if (p == null && l == null) continue;
                    var sub = Merge(path + "/" + key, child, p, At(refs,key,count,i,child.Name),
                                    l, At(old,key,count,i,child.Name));
                    if (sub != null) builds.Add(sub);
                }
                if (builds.Count == count) { result.Add(builds); used = true; }
                else if (count > 1) Warnings.Add(path + "/" + key + " 重名控件，沿用英文");
            }
        }
        return used ? result : null;
    }

    public byte[] Build(string name, byte[] english, byte[] incoming, byte[] local, byte[] previous)
    {
        XElement original = Registration.Read(english);
        XElement source;
        sources.TryGetValue(name, out source);
        var pack = incoming == null ? null : Registration.Read(incoming);
        var user = local == null ? null : Registration.Read(local);
        var prior = previous == null ? null : Registration.Read(previous);
        if (pack != null && (pack.Name != original.Name || Key(pack) != Key(original))) {
            Warnings.Add(name + " 根节点变化，跳过不匹配的覆盖层");
            pack = null;
        }
        if (user != null && (user.Name != original.Name || Key(user) != Key(original)))
            user = null;
        if (pack == null && user == null) return null;
        var layer = Merge(name,original,pack,source,user,prior);
        if (layer == null) return null;
        return Encoding.UTF8.GetBytes("<?xml version=\"1.0\" encoding=\"utf-8\"?>\n" +
            layer.ToString(SaveOptions.DisableFormatting) + "\n");
    }
}
