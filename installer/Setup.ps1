# Windows PowerShell 5.1. Build step encodes this file as UTF-8 with BOM.
[CmdletBinding()]
param(
    [string]$Root,
    [ValidateSet('Menu','Status','Install','Restore')][string]$Action = 'Menu'
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

function Get-Digest([byte[]]$Bytes) {
    $sha = [Security.Cryptography.SHA256]::Create()
    try { return [BitConverter]::ToString($sha.ComputeHash($Bytes)).Replace('-','').ToLowerInvariant() }
    finally { $sha.Dispose() }
}

function Assert-Ordinary([string]$Path) {
    if ([IO.File]::GetAttributes($Path) -band [IO.FileAttributes]::ReparsePoint) {
        throw "不处理链接或重定向路径 $Path"
    }
}

function Get-PackHash([string]$Folder) {
    Assert-Ordinary $Folder
    [string[]]$names = [IO.Directory]::GetFileSystemEntries($Folder) |
        ForEach-Object { [IO.Path]::GetFileName($_) }
    if (!$names) { throw "空目录 $Folder" }
    [Array]::Sort($names,[StringComparer]::Ordinal)
    $list = [Text.StringBuilder]::new()
    foreach ($name in $names) {
        $file = Join-Path $Folder $name
        Assert-Ordinary $file
        if ($name -cnotmatch '^[a-zA-Z0-9_. -]+\.xml$' -or ![IO.File]::Exists($file)) {
            throw "发现非预期文件 $name"
        }
        $hash = Get-Digest ([IO.File]::ReadAllBytes($file))
        [void]$list.Append($name).Append(':').Append($hash).Append([char]10)
    }
    return Get-Digest ([Text.Encoding]::UTF8.GetBytes($list.ToString()))
}

function Find-Viewer {
    $candidates = foreach ($hive in 'HKLM:','HKCU:') {
        $path = "$hive\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\Firestorm-Releasex64"
        $entry = Get-ItemProperty -LiteralPath $path -Name DisplayIcon -ErrorAction SilentlyContinue
        if ($entry -and $entry.DisplayIcon -match '^"?([^"]+?\\Firestorm-Releasex64\.exe)"?(?:,\d+)?$') {
            if ([IO.File]::Exists($Matches[1])) { [IO.Path]::GetDirectoryName($Matches[1]) }
        }
    }
    $dirs = @($candidates | Sort-Object -Unique)
    if ($dirs.Count -eq 1) { return $dirs[0] }
}

function Get-ConfigBytes([byte[]]$Current, $Patch, [bool]$Undo) {
    $offset = [int]$Patch.offset
    $insert = [Text.Encoding]::UTF8.GetBytes($Patch.insert)
    $stream = [IO.MemoryStream]::new()
    try {
        $stream.Write($Current,0,$offset)
        if ($Undo) { $offset += $insert.Length }
        else { $stream.Write($insert,0,$insert.Length) }
        $stream.Write($Current,$offset,$Current.Length-$offset)
        $result = $stream.ToArray()
    } finally { $stream.Dispose() }
    $expected = if ($Undo) { $Patch.original } else { $Patch.patched }
    if ((Get-Digest $result) -ne $expected) { throw "无法核对修改结果 $($Patch.file)" }
    $doc = [xml]::new()
    $doc.XmlResolver = $null
    $doc.LoadXml([Text.Encoding]::UTF8.GetString($result).TrimStart([char]0xFEFF))
    return ,$result
}

function Get-Plan($Base, $Manifest, $Source) {
    # Only three fixed resources are writable. Do not follow paths from a manifest.
    $paths = @('skins/default/xui/en/panel_preferences_general.xml',
               'skins/default/default_languages.xml','app_settings/settings.xml')
    if ($Manifest.format -ne 1 -or $Manifest.patches.Count -ne 3) { throw '清单格式不匹配' }
    foreach ($dir in '.', 'skins', 'skins/default', 'skins/default/xui', 'skins/default/xui/en','app_settings') {
        Assert-Ordinary (Join-Path $Base $dir)
    }
    if ((Get-PackHash $Source) -ne $Manifest.fingerprint) { throw '语言包不完整或已改动，请重新解压' }
    $dest = Join-Path $Base 'skins/default/xui/zh-CN'
    $backup = Join-Path $Base '.fszh-backups'
    if (Test-Path -LiteralPath $backup) { Assert-Ordinary $backup }
    $state = 'clean'
    $currentHash = $null
    if (Test-Path -LiteralPath $dest) {
        $currentHash = Get-PackHash $dest
        if ($currentHash -eq $Manifest.fingerprint) { $state='current' }
        elseif ($Manifest.viewer -eq '7.2.5.81788' -and
                $currentHash -eq '62379dc1f0d5c1fb928cdcb97780a2dcb6be682e1edab6d724fc756c53fc0ea5') {
            $state='pilot'
        } else { throw '现有 zh-CN 内容与本包不同。请先用原版本还原，或核对本地修改。' }
    }
    $configs = for ($i=0; $i -lt $paths.Count; $i++) {
        $patch = $Manifest.patches[$i]
        if ($patch.file -cne $paths[$i]) { throw '清单包含非预期路径' }
        $path = Join-Path $Base $paths[$i]
        Assert-Ordinary $path
        $bytes = [IO.File]::ReadAllBytes($path)
        $installed = $state -ne 'clean'
        $expected = if ($installed) { $patch.patched } else { $patch.original }
        if ((Get-Digest $bytes) -ne $expected) {
            throw "配置校验不符，已停止。请检查版本、其他补丁或 .fszh-backups 备份。文件 $path"
        }
        $next = Get-ConfigBytes $bytes $patch $installed
        [pscustomobject]@{ Path=$path; Original=$bytes; Next=$next; Index=$i }
    }
    return [pscustomobject]@{
        Base=$Base; Source=$Source; Dest=$dest; State=$state; Backup=$backup
        Configs=$configs; Current=$currentHash; Expected=$Manifest.fingerprint
    }
}

function Set-ConfigFile($Path, [byte[]]$Content) {
    $temp = "$Path.$([guid]::NewGuid().ToString('N')).tmp"
    [IO.File]::WriteAllBytes($temp,$Content)
    [IO.File]::Replace($temp,$Path,[System.Management.Automation.Language.NullString]::Value)
    if ((Get-Digest ([IO.File]::ReadAllBytes($Path))) -ne (Get-Digest $Content)) {
        throw "写入校验失败 $Path"
    }
}

function Assert-Closed {
    if (Get-Process -Name Firestorm-Releasex64 -ErrorAction SilentlyContinue) {
        throw '请先完全退出 Firestorm，再重新操作。'
    }
}

function Invoke-Change($Plan, [bool]$Restore) {
    Assert-Closed
    if (($Restore -and $Plan.State -eq 'clean') -or (!$Restore -and $Plan.State -eq 'current')) {
        Write-Host '已经是目标状态，未修改文件。'
        return
    }
    $tx = Join-Path $Plan.Backup ((Get-Date -Format 'yyyyMMdd-HHmmss')+'-'+[guid]::NewGuid().ToString('N'))
    [void][IO.Directory]::CreateDirectory($tx)
    $stage = Join-Path $tx 'staging'
    $saved = Join-Path $tx 'previous-zh-CN'
    Write-Host "本次备份   $tx"
    foreach ($cfg in $Plan.Configs) {
        $copy = Join-Path $tx ([IO.Path]::GetFileName($cfg.Path))
        [IO.File]::WriteAllBytes($copy,$cfg.Original)
        if ((Get-Digest ([IO.File]::ReadAllBytes($copy))) -ne (Get-Digest $cfg.Original)) {
            throw '备份校验失败'
        }
    }
    if (!$Restore) {
        [void][IO.Directory]::CreateDirectory($stage)
        foreach ($file in [IO.Directory]::GetFiles($Plan.Source)) {
            [IO.File]::Copy($file,(Join-Path $stage ([IO.Path]::GetFileName($file))))
        }
        if ((Get-PackHash $stage) -ne $Plan.Expected) { throw '暂存校验失败' }
    }
    $changed = @()
    $moved = $false
    $added = $false
    Assert-Closed
    try {
        if ($Plan.Current) {
            if ((Get-PackHash $Plan.Dest) -ne $Plan.Current) { throw '操作中语言目录发生变化' }
            [IO.Directory]::Move($Plan.Dest,$saved)
            $moved=$true
        }
        if (!$Restore) {
            [IO.Directory]::Move($stage,$Plan.Dest)
            $added=$true
        }
        if ($Restore -or $Plan.State -eq 'clean') {
            foreach ($cfg in $Plan.Configs) {
                Assert-Ordinary $cfg.Path
                if ((Get-Digest ([IO.File]::ReadAllBytes($cfg.Path))) -ne (Get-Digest $cfg.Original)) {
                    throw "操作中配置发生变化 $($cfg.Path)"
                }
                $changed += $cfg
                Set-ConfigFile $cfg.Path $cfg.Next
            }
        }
        if ($added -and (Get-PackHash $Plan.Dest) -ne $Plan.Expected) { throw '最终校验失败' }
    } catch {
        $failure = $_.Exception.Message
        $errors = @()
        foreach ($cfg in $changed) {
            try {
                if ((Get-Digest ([IO.File]::ReadAllBytes($cfg.Path))) -ne (Get-Digest $cfg.Original)) {
                    Set-ConfigFile $cfg.Path $cfg.Original
                }
            } catch { $errors += $_.Exception.Message }
        }
        try {
            if ($added) { [IO.Directory]::Move($Plan.Dest,$stage) }
            if ($moved) { [IO.Directory]::Move($saved,$Plan.Dest) }
        } catch { $errors += $_.Exception.Message }
        if ($errors.Count) { throw "还原未完成，请保留备份 $tx 。 $failure $errors" }
        throw "操作失败，已回退。$failure"
    }
    if ($Restore) { Write-Host '已恢复原始配置，旧语言包移入备份。' }
    else { Write-Host '已安装。请在首选项 > 常规 > 语言中选择简体中文并重启。' }
}

function Start-Setup([string]$Base, [string]$Mode) {
    $manifest = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'manifest.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    if (!$Base) { $Base = Find-Viewer }
    if (!$Base -and $Mode -eq 'Menu') {
        $Base = (Read-Host '输入 Firestorm 安装目录，直接回车退出').Trim().Trim('"')
        if (!$Base) { return }
    }
    if (!$Base) { throw '未检测到客户端，请使用 -Root 指定路径' }
    $Base = (Get-Item -LiteralPath $Base).FullName
    $exe = Get-Item -LiteralPath (Join-Path $Base 'Firestorm-Releasex64.exe')
    $version = $exe.VersionInfo.FileVersion
    Write-Host ""
    Write-Host "  Firestorm   /   简体中文     $($manifest.viewer)   $($manifest.revision)"
    Write-Host "  $Base"
    Write-Host ""
    if ($version -ne $manifest.viewer) { throw "客户端版本为 $version，无法使用本包。" }
    $mutex = [Threading.Mutex]::new($false,'Local\FirestormZhCNSetup')
    try {
        if (!$mutex.WaitOne(0)) { throw '另一个安装程序正在运行。' }
        try {
            $plan = Get-Plan $Base $manifest (Join-Path $PSScriptRoot 'zh-CN')
            $label = @{ clean='未安装'; current='当前版本已安装'; pilot='检测到早期试用版，可更新' }
            Write-Host "  校验通过   $($manifest.files) 个资源   $($label[$plan.State])"
            if ($Mode -eq 'Menu') {
                Write-Host ""
                Write-Host '  1   安装或更新简体中文'
                Write-Host '  2   恢复原版（请先在客户端切回英文或系统默认）'
                Write-Host '  0   退出'
                Write-Host ""
                $choice = Read-Host '选择操作，回车退出'
                if ($choice -eq '1') { $Mode='Install' }
                elseif ($choice -eq '2') { $Mode='Restore' }
                else { return }
            }
            if ($Mode -ne 'Status') { Invoke-Change $plan ($Mode -eq 'Restore') }
        } finally { $mutex.ReleaseMutex() }
    } finally { $mutex.Dispose() }
}

if ($MyInvocation.InvocationName -ne '.') {
    try {
        Start-Setup $Root $Action
        if ($Action -eq 'Menu') { [void](Read-Host '回车关闭') }
    } catch {
        Write-Host $_.Exception.Message -ForegroundColor Red
        exit 1
    }
}
