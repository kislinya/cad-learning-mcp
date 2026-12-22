param([Parameter(Mandatory=$true)][string]$Target)
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$Target = (Resolve-Path -LiteralPath $Target).Path
if ($root -eq $Target) { throw 'Use install.cmd directly when already in the updated directory.' }
if (!(Test-Path -LiteralPath (Join-Path $Target 'server.py')) -or !(Test-Path -LiteralPath (Join-Path $Target 'install.py'))) {
  throw 'Target must be the existing CAD Learning installation folder.'
}
$files = @('README.md','RESEARCH.md','requirements.txt','server.py','install.py','install.cmd','materials.py','package.json','bb-server.js','update.ps1','.gitignore','examples/review-example.json','skills/cad-learning-workflow/SKILL.md','cadlab-skills/cad-learning-native/SKILL.md','tests/test_server.py','tests/test_bb.mjs','tests/test_materials.py')
foreach ($rel in $files) {
  if (!(Test-Path -LiteralPath (Join-Path $root $rel) -PathType Leaf)) { throw "Missing source: $rel" }
}
$backup = Join-Path $Target ('.update-backup-' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff'))
foreach ($rel in $files) {
  $old = Join-Path $Target $rel
  if (Test-Path -LiteralPath $old -PathType Leaf) {
    $bak = Join-Path $backup $rel
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $bak) | Out-Null
    Copy-Item -LiteralPath $old -Destination $bak
  }
  New-Item -ItemType Directory -Force -Path (Split-Path -Parent $old) | Out-Null
  Copy-Item -LiteralPath (Join-Path $root $rel) -Destination $old -Force
}
Write-Host "Previous files backed up to $backup"
if (Get-Command py -ErrorAction SilentlyContinue) { & py -3 (Join-Path $Target 'install.py') }
else { & python (Join-Path $Target 'install.py') }
if ($LASTEXITCODE -ne 0) { throw "Installation failed. Files backup: $backup" }
Write-Host 'CAD Learning 0.3.0 installed. Restart Codex and update the CAD-Lab plugin separately.'
