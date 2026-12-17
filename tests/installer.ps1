# No live viewer or internet. Windows PowerShell 5.1, isolated disposable tree.
param([Parameter(Mandatory=$true)][string]$Package)
$packageRoot=(Get-Item -LiteralPath $Package).FullName
. (Join-Path $packageRoot 'Setup.ps1')
function Assert-Closed {}
function Require($Condition,$Message) { if (!$Condition) { throw $Message } }
function Write-Text($Path,$Text) { [IO.File]::WriteAllText($Path,$Text,[Text.UTF8Encoding]::new($false)) }
function Read-Text($Path) { return [IO.File]::ReadAllText($Path) }

$fixture=Join-Path $PSScriptRoot ("../work/installer-test-"+[guid]::NewGuid().ToString('N'))
$base=Join-Path $fixture 'Viewer [test]'
$pkg=Join-Path $fixture 'candidate'
$en=Join-Path $base 'skins/default/xui/en'
$menu=Join-Path $en 'panel_preferences_general.xml'
$config=Join-Path $base 'app_settings/settings.xml'
$player=Join-Path $base 'skins/default/xui/zh-CN'
$local=Join-Path $player 'sample.xml'
$payload=Join-Path $pkg 'zh-CN/sample.xml'
[void][IO.Directory]::CreateDirectory($en)
[void][IO.Directory]::CreateDirectory((Split-Path -Parent $config))
[void][IO.Directory]::CreateDirectory((Split-Path -Parent $payload))
$original='<panel name="General"><!-- value="zh" --><combo_box name="language_combobox"><combo_box.item value="zh" label="Traditional" name="Traditional Chinese"/></combo_box></panel>'
$settings='<llsd><map><key>Other</key><array><string>zh</string></array><key>FSEnabledLanguages</key><map><key>Value</key><array><string>zh</string></array></map></map></llsd>'
Require ($null -eq [Registration]::Edit('settings',[Text.Encoding]::UTF8.GetBytes('<llsd><map/></llsd>'),$false,$false)) 'Unexpected new setting'
Write-Text $menu $original
Write-Text $config $settings

# Run both entry points in fresh Windows PowerShell processes. Dot sourcing
# only the packaged script missed encoding errors in the repository copy.
Write-Text (Join-Path $base 'Firestorm-Releasex64.exe') ''
foreach ($entry in @((Join-Path $PSScriptRoot '../installer/Setup.ps1'), (Join-Path $packageRoot 'Setup.ps1'))) {
    $bytes = [IO.File]::ReadAllBytes($entry)
    Require ([BitConverter]::ToString($bytes,0,3) -eq 'EF-BB-BF') 'Missing UTF-8 BOM for Windows PowerShell'
    $status = & powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File $entry -Root $base -Action Status
    Require ($LASTEXITCODE -eq 0 -and ($status -match 'Firestorm')) "Failed to start $entry"
    Require (!(Test-Path -LiteralPath $player)) 'Status unexpectedly changed the client'
}
# Simulate a clean checkout. The source menu should explain missing data
# and should discover an extracted translation pack without executing its code.
$checkout=Join-Path $fixture 'checkout'
$codeDir=Join-Path $checkout 'installer'
[void][IO.Directory]::CreateDirectory($codeDir)
[void][IO.Directory]::CreateDirectory((Join-Path $checkout 'fszh'))
Write-Text (Join-Path $checkout 'fszh/package.py') ''
foreach ($filename in 'Setup.ps1','Xui.cs') {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot "../installer/$filename") -Destination $codeDir
}
$sourceEntry=Join-Path $codeDir 'Setup.ps1'
$emptyMenu='0','' | & powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File $sourceEntry -Root $base
Require ($LASTEXITCODE -eq 0 -and ($emptyMenu -match 'ZIP') -and !($emptyMenu -match '^  1 ')) 'Empty checkout offered installation'
$built=Join-Path $checkout 'dist/Firestorm-zh-CN-test'
[void][IO.Directory]::CreateDirectory((Join-Path $built 'zh-CN'))
Write-Text (Join-Path $built 'manifest.json') '{"format":2,"revision":"fixture-revision","viewer":"1.0.0.0"}'
Write-Text (Join-Path $built 'sources.xml') '<sources/>'
$readyMenu='0','' | & powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File $sourceEntry -Root $base
Require ($LASTEXITCODE -eq 0 -and ($readyMenu -match 'fixture-revision') -and ($readyMenu -match '^  1 ')) 'Source menu did not find dist'
Require (!(Test-Path -LiteralPath $player)) 'Exiting menu installed files'

$english='<panel name="test"><text name="a" tool_tip="About"> Hello [NAME] </text><button name="b" label="Old"/><button name="c" label="Stay"/><text name="d">[MESSAGE]</text><combo_box.item value="pick" label="Pick"/></panel>'
$incoming='<panel name="test"><text name="a" tool_tip="Details"> HelloLocal [NAME] </text><button name="b" label="OldLocal"/><button name="c" label="StayLocal"/><text name="d">missing</text><combo_box.item value="pick" label="PickLocal"/></panel>'
Write-Text $payload $incoming
Write-Text (Join-Path $pkg 'sources.xml') ('<sources><file name="sample.xml">'+$english+'</file></sources>')
Write-Text (Join-Path $en 'sample.xml') $english.Replace('"Old"','"Different"')
Write-Text (Join-Path $pkg 'manifest.json') '{"format":2,"viewer":"1.0.0.0","revision":"test","hashes":{"sample.xml":"drift"}}'
function Apply-TestPack { Invoke-Change (Get-Plan $base) $false $pkg }
function Uninstall-TestPack { Invoke-Change (Get-Plan $base) $true $pkg }
Apply-TestPack
Require ((Read-Text $local).Contains('> HelloLocal [NAME] </text>')) 'Valid element or whitespace lost'
Require ((Read-Text $local).Contains('PickLocal')) 'Value lookup failed'
Require (!(Read-Text $local).Contains('OldLocal')) 'Stale translation used'
Require (!(Read-Text $local).Contains('missing')) 'Missing variable not rejected'
Require ((Read-Text $menu).Contains('value="zh-CN"')) 'Menu not registered'
$compactMenu=Read-Text $menu
$oldMenu=$compactMenu.Replace('" name="Simplified Chinese"', ' (Simplified Chinese)" name="Simplified Chinese"')
Require ($oldMenu -cne $compactMenu) 'Missing language name'
$upgraded=[Registration]::Edit('menu',[Text.Encoding]::UTF8.GetBytes($oldMenu),$false,$false)
Require ([Text.Encoding]::UTF8.GetString($upgraded) -ceq $compactMenu) 'Legacy label upgrade failed'
Require ((Read-Text $config).Contains('<string>zh-CN</string>')) 'Allowlist not registered'
# Modify one field, change a different one in the update, and emulate upstream replacing settings.
Write-Text $local (Read-Text $local).Replace('HelloLocal','MyLocal')
Write-Text $payload $incoming.Replace('HelloLocal','PackageV2').Replace('StayLocal','StayV2')
Write-Text $config $settings.Replace('Other','UserEdit')
Write-Text $menu (Read-Text $menu).Replace('General','Custom')
Write-Text (Join-Path $player 'notes.txt') 'personal'
Apply-TestPack
Require ((Read-Text $local).Contains('MyLocal')) 'Custom edit lost'
Require ((Read-Text $local).Contains('StayV2')) 'Sibling did not upgrade'
Require ((Read-Text $config).Contains('zh-CN')) 'Repair failed'
Require (([regex]::Matches((Read-Text $menu),'value="zh-CN"')).Count -eq 1) 'Duplicate registration'
Require ((Read-Text (Join-Path $player 'notes.txt')) -eq 'personal') 'Unexpected file removed'
# Optional package file is broken: carry safe previous layer, not the invalid file.
Write-Text $payload '<bad'
Apply-TestPack
Require ((Read-Text $local).Contains('MyLocal')) 'Bad source lost local edit'
# Damaged installed XML: make a backup, restore from the new good pack.
Write-Text $local '<corrupt'
Write-Text $payload $incoming
Apply-TestPack
Require ((Read-Text $local).Contains('HelloLocal')) 'Repair failed to replace broken XML'
$backups = Get-ChildItem -LiteralPath (Join-Path $base '.fszh-backups') -Recurse -File -Filter sample.xml
Require (@($backups | Where-Object { (Read-Text $_.FullName) -eq '<corrupt' }).Count -gt 0) 'Damaged original not backed up'
[IO.File]::Move($payload,"$payload.saved")
Uninstall-TestPack
Require ((Read-Text $menu) -ceq $original.Replace('General','Custom')) 'Other menu changes lost'
Require ((Read-Text $config) -ceq $settings.Replace('Other','UserEdit')) 'Other settings lost'
Require (!(Test-Path -LiteralPath $player)) 'Not removed'
Uninstall-TestPack
[IO.File]::Move("$payload.saved",$payload)

# Fault after the first successful configuration replacement.
$realWriter=${function:Set-ConfigFile}
$script:writes=0
function Set-ConfigFile($Path,[byte[]]$Content) {
    $script:writes++
    if ($script:writes -eq 2) { throw 'fixture fault' }
    & $realWriter $Path $Content
}
$failed=$false
try { Apply-TestPack } catch {
    if ($_.Exception.Message -notmatch 'fixture fault') { throw }
    $failed=$true
}
Require ($failed -and $script:writes -ge 3) 'Rollback did not run'
Require ((Read-Text $menu) -ceq $original.Replace('General','Custom')) 'Rollback failed'
Require (!(Test-Path -LiteralPath $player)) 'Language directory not rolled back'
[void][IO.Directory]::CreateDirectory($player)
Write-Text $local 'foreign'
$blocked=$false
try { Apply-TestPack } catch { $blocked=$true }
Require ($blocked -and (Read-Text $local) -eq 'foreign') 'Unknown directory overwritten'

# Also parse actual artifact and verify every shipped XML hash, independently of fixtures.
$info=Get-Content -LiteralPath (Join-Path $packageRoot 'manifest.json') -Encoding UTF8 -Raw | ConvertFrom-Json
[void][Overlay]::new((Get-FileBytes (Join-Path $packageRoot 'sources.xml')))
foreach ($prop in $info.hashes.PSObject.Properties) {
    $xml = Get-FileBytes (Join-Path $packageRoot ('zh-CN/'+$prop.Name))
    Require ((Get-Digest $xml) -eq $prop.Value) 'Damaged release'
    [void][Registration]::Read($xml)
}
Write-Host 'PASS install, native fallback, user edits, repair, uninstall, rollback, package'
