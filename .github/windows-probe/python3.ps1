# What the skill commands (python3 <script>) do on Windows before and after the Python install that README.md names.
param([string]$When)
$ErrorActionPreference = 'Continue'
function Fresh-Path {
  # The PATH of a new terminal, without the Python versions that only a GitHub runner has.
  $all = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User')
  ($all -split ';' | Where-Object { $_ -and $_ -notmatch 'hostedtoolcache' }) -join ';'
}
$env:Path = Fresh-Path
$env:PYTHONUTF8 = $null
$bash = 'C:\Program Files\Git\bin\bash.exe'
$scripts = 'plugins/mule-agent-skills/skills/mule-project/scripts'
$app = 'tests/fixtures/apps/minimal'
"=== $When | $([Environment]::OSVersion.Version) | PowerShell $($PSVersionTable.PSVersion)"
foreach ($n in 'python3', 'python', 'py') {
  $found = Get-Command $n -All -CommandType Application -ErrorAction SilentlyContinue
  if ($found) { $found | ForEach-Object { "found   $n -> $($_.Source)" } } else { "missing $n" }
}
Get-ChildItem "$env:LOCALAPPDATA\Microsoft\WindowsApps" -Filter 'py*' -ErrorAction SilentlyContinue | ForEach-Object { "store alias $($_.Name) $($_.Length) bytes" }
foreach ($c in 'python3', 'python', 'py -3') {
  $n, $a = -split $c
  foreach ($s in 'conventions.py', 'mule_lint.py', 'project_check.py') {
    $global:LASTEXITCODE = 'none'
    try { $out = & $n $a "$scripts/$s" --project $app 2>&1 | Out-String } catch { $out = "$($_.Exception.Message)" }
    "PowerShell | $c $s | exit $LASTEXITCODE | $(($out -replace '\s+', ' ').Trim() | ForEach-Object { $_.Substring(0, [Math]::Min(160, $_.Length)) })"
    $global:LASTEXITCODE = 'none'
    $out = & $bash -c "$c $scripts/$s --project $app 2>&1" | Out-String
    "Git Bash   | $c $s | exit $LASTEXITCODE | $(($out -replace '\s+', ' ').Trim() | ForEach-Object { $_.Substring(0, [Math]::Min(160, $_.Length)) })"
  }
}
exit 0
