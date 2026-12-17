# Windows PowerShell 5.1. Keep the UTF-8 BOM in both the source tree and the release ZIP.
[CmdletBinding()]
param(
    [string]$Root,
    [ValidateSet('Menu','Status','Install','Restore')][string]$Action = 'Menu',
    [switch]$Adopt
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
if (!('Registration' -as [type])) {
    $code = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'Xui.cs') -Raw -Encoding UTF8
    if ($PSVersionTable.PSVersion.Major -eq 5) {
        Add-Type -TypeDefinition $code -ReferencedAssemblies System.Xml.Linq,System.Xml,System.Core
    } else { Add-Type -TypeDefinition $code }
}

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

function Get-FileBytes($Path) {
    if ([IO.File]::Exists($Path)) {
        Assert-Ordinary $Path
        return ,([IO.File]::ReadAllBytes($Path))
    }
}

function Get-TreeHash($Dir) {
    if (![IO.Directory]::Exists($Dir)) { return '' }
    Assert-Ordinary $Dir
    $list = [Text.StringBuilder]::new()
    [string[]]$files = [IO.Directory]::GetFiles($Dir)
    [Array]::Sort($files,[StringComparer]::Ordinal)
    foreach ($file in $files) {
        $hash = Get-Digest (Get-FileBytes $file)
        [void]$list.Append([IO.Path]::GetFileName($file)).Append(':').Append($hash).Append([char]10)
    }
    return Get-Digest ([Text.Encoding]::UTF8.GetBytes($list.ToString()))
}

function Get-Plan($Base) {
    foreach ($part in '.', 'skins', 'skins/default', 'skins/default/xui', 'skins/default/xui/en','app_settings') {
        Assert-Ordinary (Join-Path $Base $part)
    }
    $xui = Join-Path $Base 'skins/default/xui'
    $dest = Join-Path $xui 'zh-CN'
    $backup = Join-Path $Base '.fszh-backups'
    if (Test-Path -LiteralPath $backup) { Assert-Ordinary $backup }
    $stamp = Get-TreeHash $dest
    $prior = Join-Path $dest '.fszh-base'
    $priorStamp = Get-TreeHash $prior
    $state = 'clean'
    $legacy = $false
    if ($stamp) {
        if ($priorStamp) {
            $state = 'managed'
            $legacy = [IO.File]::Exists((Join-Path $prior 'legacy'))
        } elseif ($stamp -in @(
            '62379dc1f0d5c1fb928cdcb97780a2dcb6be682e1edab6d724fc756c53fc0ea5',
            '2538f0490ba721e287a3f3fa98c7a85b742a4db8619cd7285818984db7cd0a91'
        )) {
            # Fingerprints only identify two early installers without ownership records.
            $legacy = $true
            $state = 'legacy'
        } else { $state = 'unknown' }
    }
    return [pscustomobject]@{
        Base=$Base; Dest=$dest; English=(Join-Path $xui 'en'); Backup=$backup
        State=$state; Legacy=$legacy; Stamp=$stamp; Prior=$prior; PriorStamp=$priorStamp
    }
}

# The two unmarked trial packs used the same three insertions. Only undo them
# on the exact known files. All later installs rely solely on XML comments.
function Remove-TrialPatch([byte[]]$Bytes) {
    if ((Get-Digest $Bytes) -notin @(
        'bd2bd407765d66e1bfca7cff804f78b3ec7ef06a391ed967f184ca9c496af9a7', # menu
        'caeb6a952b55899586177322ed8f12d7aae7f25a5ceb8288cabc8c07df668ebd', # short menu
        '5aad51ce3455aeb82f61c6eb318d4bde0370674200c3669fcfa05c987c155f3c', # settings
        'd07bc76f6df4e71b3c2a078ec5c1706992a75d91f670e6d6af8c14adfdd40c66'  # default_languages
    )) { return ,$Bytes }
    # Each known file contains exactly one inserted line with zh-CN.
    $text = [Text.Encoding]::UTF8.GetString($Bytes) -creplace '(?m)^.*zh-CN.*\n',''
    return ,([Text.Encoding]::UTF8.GetBytes($text))
}

function Get-ConfigChanges($Plan, [bool]$Restore) {
    $paths = [ordered]@{
        menu='skins/default/xui/en/panel_preferences_general.xml'
        settings='app_settings/settings.xml'
    }
    if ($Plan.Legacy) { $paths.labels='skins/default/default_languages.xml' }
    foreach ($key in $paths.Keys) {
        $path = Join-Path $Plan.Base $paths[$key]
        $original = Get-FileBytes $path
        if (!$original -and ($Restore -or $key -eq 'labels')) { continue }
        if (!$original) { throw "缺少客户端配置 $path" }
        $next = $original
        if ($Plan.Legacy) { $next = Remove-TrialPatch $original }
        if ($key -ne 'labels') { $next = [Registration]::Edit($key,$next,$Restore) }
        if ($null -eq $next) {
            Write-Warning '未找到 FSEnabledLanguages。保留原配置，若无法保存语言选择，请检查客户端是否仍限制语言。'
            continue
        }
        if ((Get-Digest $original) -ne (Get-Digest $next)) {
            [pscustomobject]@{ Path=$path; Original=$original; Next=$next }
        }
    }
}

function Read-Layer($Path, $Warnings) {
    $bytes = Get-FileBytes $Path
    if ($null -eq $bytes) { return }
    try { [void][Registration]::Read($bytes) }
    catch {
        $Warnings.Add("XML 损坏，跳过 $Path")
        return
    }
    return ,$bytes
}

function New-Overlay($Plan, $Package, $Stage) {
    $manifest = Get-Content -LiteralPath (Join-Path $Package 'manifest.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($manifest.format -ne 2) { throw '请使用完整的安装包。' }
    $source = Join-Path $Package 'zh-CN'
    Assert-Ordinary $source
    $engine = [Overlay]::new((Get-FileBytes (Join-Path $Package 'sources.xml')))
    $snapshot = Join-Path $Stage '.fszh-base'
    [void][IO.Directory]::CreateDirectory($snapshot)
    $files = @{}
    foreach ($property in $manifest.hashes.PSObject.Properties) {
        if ($property.Name -notmatch '^[a-z0-9_. -]+\.xml$') { throw '清单含非法文件名' }
        $files[$property.Name] = $property.Value
    }
    $count = 0
    $preserve = $Plan.State -in 'managed','unknown'
    if ($preserve) {
        foreach ($path in [IO.Directory]::GetFiles($Plan.Dest)) {
            $name = [IO.Path]::GetFileName($path)
            if ($name -notmatch '\.xml$') {
                [IO.File]::Copy($path,(Join-Path $Stage $name))
            } elseif (!$files.ContainsKey($name)) { $files[$name] = '' }
        }
    }
    foreach ($name in $files.Keys) {
        $pack = $local = $old = $null
        if ($files[$name]) {
            $pack = Read-Layer (Join-Path $source $name) $engine.Warnings
            if (!$pack -or (Get-Digest $pack) -ne $files[$name]) {
                $engine.Warnings.Add("$name 包内文件缺失或改动，按实际内容检查")
            }
        }
        if ($preserve) {
            $old = Read-Layer (Join-Path $Plan.Prior $name) $engine.Warnings
            $local = Read-Layer (Join-Path $Plan.Dest $name) $engine.Warnings
            if ($local -and $old -and (Get-Digest $local) -eq (Get-Digest $old) -and $pack) {
                $local = $null
            }
        }
        $en = Read-Layer (Join-Path $Plan.English $name) $engine.Warnings
        if (!$en) { $engine.Warnings.Add("$name 未找到可用英文资源"); continue }
        # A damaged distribution file need not discard a known usable translation.
        if (!$pack -and $old -and $files[$name]) { $pack = $old }
        $base = $engine.Build($name,$en,$pack,$null,$null)
        $result = $base
        if ($local) {
            $result = $engine.Build($name,$en,$pack,$local,$old)
        }
        if ($base) { [IO.File]::WriteAllBytes((Join-Path $snapshot $name),$base) }
        if ($result) {
            [IO.File]::WriteAllBytes((Join-Path $Stage $name),$result)
            $count++
        }
    }
    if ($count -eq 0 -or ($count -eq 1 -and [IO.File]::Exists((Join-Path $Stage 'language_settings.xml')))) { throw '没有匹配的简中资源，未修改客户端。' }
    Write-Host "可用资源 $count 个，保留本地改译 $($engine.Custom) 处。"
    if ($engine.Warnings.Count) {
        $log = Join-Path (Split-Path -Parent $Stage) 'warnings.txt'
        [IO.File]::WriteAllLines($log,$engine.Warnings.ToArray(),[Text.Encoding]::UTF8)
        Write-Warning "有 $($engine.Warnings.Count) 项兼容性提示，详见 $log"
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

function Invoke-Change($Plan, [bool]$Restore, $Package, [switch]$TakeOver) {
    Assert-Closed
    if ($Plan.State -eq 'unknown' -and !$TakeOver) {
        throw '检测到来源未知的 zh-CN，不会自动接管。请确认其归属。'
    }
    $configs = @(Get-ConfigChanges $Plan $Restore)
    if ($Restore -and !$Plan.Stamp -and !$configs.Count) { Write-Host '无需还原。'; return }
    $tx = Join-Path $Plan.Backup ((Get-Date -Format 'yyyyMMdd-HHmmss')+'-'+[guid]::NewGuid().ToString('N'))
    [void][IO.Directory]::CreateDirectory($tx)
    $stage = Join-Path $tx 'staging'
    $saved = Join-Path $tx 'previous-zh-CN'
    foreach ($cfg in $configs) {
        $copy = Join-Path $tx ([IO.Path]::GetFileName($cfg.Path))
        [IO.File]::WriteAllBytes($copy,$cfg.Original)
        if ((Get-Digest ([IO.File]::ReadAllBytes($copy))) -ne (Get-Digest $cfg.Original)) {
            throw '备份校验失败'
        }
    }
    if (!$Restore) { New-Overlay $Plan $Package $stage }
    $changed = @()
    $moved = $false
    $added = $false
    Assert-Closed
    try {
        if ((Get-TreeHash $Plan.Dest) -ne $Plan.Stamp -or
            (Get-TreeHash $Plan.Prior) -ne $Plan.PriorStamp) { throw '操作中语言目录或改译基准发生变化' }
        if ($Plan.Stamp) {
            [IO.Directory]::Move($Plan.Dest,$saved)
            $moved=$true
        }
        if (!$Restore) {
            [IO.Directory]::Move($stage,$Plan.Dest)
            $added=$true
        }
        foreach ($cfg in $configs) {
            Assert-Ordinary $cfg.Path
            if ((Get-Digest ([IO.File]::ReadAllBytes($cfg.Path))) -ne (Get-Digest $cfg.Original)) {
                throw "操作中配置发生变化 $($cfg.Path)"
            }
            $changed += $cfg
            Set-ConfigFile $cfg.Path $cfg.Next
        }
    } catch {
        $failure = $_.Exception.Message
        $errors = @()
        foreach ($cfg in $changed) {
            try {
                $hash = Get-Digest (Get-FileBytes $cfg.Path)
                if ($hash -eq (Get-Digest $cfg.Next)) { Set-ConfigFile $cfg.Path $cfg.Original }
                elseif ($hash -ne (Get-Digest $cfg.Original)) { throw '配置已被其他程序修改' }
            } catch { $errors += $_.Exception.Message }
        }
        try {
            if ($added) { [IO.Directory]::Move($Plan.Dest,$stage) }
            if ($moved) { [IO.Directory]::Move($saved,$Plan.Dest) }
        } catch { $errors += $_.Exception.Message }
        if ($errors.Count) { throw "还原未完成，请保留备份 $tx 。 $failure $errors" }
        throw "操作失败，已回退。$failure"
    }
    Write-Host "本次备份   $tx"
    if ($Restore) { Write-Host '已移出语言包并撤回本工具的注册项，原文件在备份目录。' }
    else { Write-Host '安装完成。请在首选项 > 常规 > 语言中选择简体中文并重启。' }
}

# In a checkout the installer code and the built translations live separately.
# Only use data from dist. Never run another copy of the installer from there.
function Get-Packages {
    $repo = Split-Path -Parent $PSScriptRoot
    $dirs = @($PSScriptRoot)
    if ((Split-Path -Leaf $PSScriptRoot) -eq 'installer' -and
        !(Test-Path -LiteralPath (Join-Path $PSScriptRoot 'manifest.json')) -and
        (Test-Path -LiteralPath (Join-Path $repo 'fszh/package.py'))) {
        $dist = Join-Path $repo 'dist'
        if (!(Test-Path -LiteralPath $dist)) { return }
        $dirs = Get-ChildItem -LiteralPath $dist -Directory -Filter 'Firestorm-zh-CN-*' |
            Sort-Object Name | Select-Object -ExpandProperty FullName
    }
    foreach ($dir in $dirs) {
        $manifest = Join-Path $dir 'manifest.json'
        if (!(Test-Path -LiteralPath $manifest -PathType Leaf) -or
            !(Test-Path -LiteralPath (Join-Path $dir 'sources.xml') -PathType Leaf) -or
            !(Test-Path -LiteralPath (Join-Path $dir 'zh-CN') -PathType Container)) { continue }
        try {
            $info = Get-Content -LiteralPath $manifest -Raw -Encoding UTF8 | ConvertFrom-Json
            if ($info.format -eq 2) {
                [pscustomobject]@{ Path=$dir; Revision=$info.revision; Viewer=$info.viewer }
            }
        } catch { Write-Warning "无法读取语言包清单 $manifest" }
    }
}

function Start-Setup([string]$Base, [string]$Mode) {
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
    Write-Host "  Firestorm   /   简体中文     客户端 $version"
    Write-Host "  $Base"
    $mutex = [Threading.Mutex]::new($false,'Local\FirestormZhCNSetup')
    try {
        if (!$mutex.WaitOne(0)) { throw '另一个安装程序正在运行。' }
        try {
            $plan = Get-Plan $Base
            $label = @{ clean='未发现语言包'; managed='已安装，可更新或修复'; legacy='旧试用版'; unknown='未识别的语言目录' }
            Write-Host "  $($label[$plan.State])"
            if ($plan.Stamp -and $Mode -in 'Status','Menu') {
                try {
                    if (@(Get-ConfigChanges $plan $false).Count) { Write-Warning '语言注册项可更新，选择 1 可更新或修复。' }
                } catch { Write-Warning $_.Exception.Message }
            }
            $packages = @(if ($Mode -ne 'Restore') { Get-Packages })
            $missing = '缺少语言资源。请完整解压玩家 ZIP 后运行包内的 Firestorm-zh-CN.cmd。源码用户请先构建并解压到 dist。'
            for ($i=0; $i -lt $packages.Count; $i++) {
                $info = $packages[$i]
                $prefix = if ($packages.Count -gt 1) { "[$($i+1)] " } else { '' }
                Write-Host "  $($prefix)语言包 $($info.Revision)   参考版本 $($info.Viewer)"
                if ($info.Path -ne $PSScriptRoot) { Write-Host "       $($info.Path)" }
            }
            if (!$packages.Count -and $Mode -in 'Status','Menu') { Write-Warning $missing }
            if ($Mode -eq 'Status') { return }
            $interactive = $Mode -eq 'Menu'
            if ($interactive) {
                Write-Host ""
                if ($packages.Count) { Write-Host '  1   安装、更新或修复（保留兼容的本地改译）' }
                Write-Host '  2   卸载（建议先在客户端切回英文或系统默认）'
                Write-Host '  0   退出'
                Write-Host ""
                $choice = Read-Host '选择操作，回车退出'
                if ($choice -eq '1') { $Mode='Install' }
                elseif ($choice -eq '2') { $Mode='Restore' }
                else { return }
            }
            $package = $null
            if ($Mode -eq 'Install') {
                if (!$packages.Count) { throw $missing }
                $number = 1
                if ($packages.Count -gt 1) {
                    if (!$interactive) { throw '找到多个资源包，请在所选解压目录中执行 Setup.ps1。' }
                    $answer = Read-Host '选择上方资源包编号，回车退出'
                    if (!$answer) { return }
                    if (![int]::TryParse($answer,[ref]$number) -or $number -lt 1 -or $number -gt $packages.Count) {
                        throw '无效的资源包编号'
                    }
                }
                $info = $packages[$number-1]
                $package = $info.Path
                if ($version -ne $info.Viewer) { Write-Warning '版本不同，将按实际英文资源匹配。' }
            }
            if ($interactive -and $plan.State -eq 'unknown' -and !$Adopt) {
                Write-Warning '此目录可能属于其他语言包。接管会备份并移走原目录。请勿接管官方语言包。'
                if ((Read-Host '确认接管请输入 ADOPT，回车退出') -cne 'ADOPT') { return }
                $Adopt = $true
            }
            Invoke-Change $plan ($Mode -eq 'Restore') $package -TakeOver:$Adopt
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
