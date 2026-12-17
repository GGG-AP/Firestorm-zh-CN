# Execute in a separate Windows PowerShell 5.1 process. Only touches a fresh fixture.
param([Parameter(Mandatory=$true)][string]$Package)
$ErrorActionPreference='Stop'
$packageRoot=(Get-Item -LiteralPath $Package).FullName
. (Join-Path $packageRoot 'Setup.ps1')
function Assert-Closed {} # No viewer process is involved in this fixture.
function Require($Condition,$Message) {
    if (!$Condition) { throw $Message }
}
$base=Join-Path $PSScriptRoot ("../work/installer-test-"+[guid]::NewGuid().ToString("N"))
[void][IO.Directory]::CreateDirectory($base)
$base=(Get-Item -LiteralPath $base).FullName
$source=Join-Path $packageRoot 'zh-CN'
$metadata=Get-Content -LiteralPath (Join-Path $packageRoot 'manifest.json') -Encoding UTF8 -Raw | ConvertFrom-Json
$paths=@('skins/default/xui/en/panel_preferences_general.xml','skins/default/default_languages.xml','app_settings/settings.xml')
for ($i=0;$i -lt 3;$i++) {
    $path=Join-Path $base $paths[$i]
    [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($path))
    $patch=$metadata.patches[$i]
    Require ($patch.file -eq $paths[$i]) 'Unexpected destination'
    $raw=[Text.Encoding]::UTF8.GetBytes('<root></root>')
    $next=[Text.Encoding]::UTF8.GetBytes('<root><lang/></root>')
    $patch.original=Get-Digest $raw
    $patch.patched=Get-Digest $next
    $patch.offset=6
    $patch.insert='<lang/>'
    [IO.File]::WriteAllBytes($path,$raw)
}
function Get-TestPlan { Get-Plan $base $metadata $source }
$first=Get-TestPlan
Require ($first.State -eq 'clean') 'Expected clean install'
Invoke-Change $first $false
$second=Get-TestPlan
Require ($second.State -eq 'current') 'Installation failed'
Invoke-Change $second $false
$unknown=Join-Path $second.Dest 'user.xml'
[IO.File]::WriteAllText($unknown,'<!-- edited -->')
$blocked=$false
try { $null=Get-TestPlan } catch { $blocked=$true }
Require $blocked 'Foreign modification was not detected'
[IO.File]::Move($unknown,(Join-Path $base 'user.xml'))
Invoke-Change (Get-TestPlan) $true
Require ((Get-TestPlan).State -eq 'clean') 'Restore failed'
# Simulate an exception on the second config write, after replacing the first.
$realWriter=${function:Set-ConfigFile}
$script:writes=0
function Set-ConfigFile($Path,[byte[]]$Content) {
    $script:writes++
    if ($script:writes -eq 2) { throw 'fixture fault' }
    & $realWriter $Path $Content
}
$failed=$false
try { Invoke-Change (Get-TestPlan) $false } catch {
    if ($_.Exception.Message -notmatch 'fixture fault') { throw }
    $failed=$true
}
Require ($failed -and $script:writes -ge 3) 'Rollback did not run'
Require ((Get-TestPlan).State -eq 'clean') 'Rollback did not restore the original files'
Write-Host 'PASS install, idempotence, drift, restore and mid-write rollback'
