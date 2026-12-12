<#
run-telop-transcribe の土台を整える（Windows）。

足りないものだけを、次の順に入れる。
  1. Python 3.9 以上（winget で入れる。winget は Windows 10/11 の「アプリ インストーラー」に入っている）
  2. setup_env.py --install に渡す: numpy・pykakasi → ffmpeg（winget）と whisper-cli（公式リリース）→ whisper のモデル（約 1.6GB）

使い方（ワークツリーの最上位で、PowerShell から）:
  powershell -ExecutionPolicy Bypass -File .agents\skills\run-telop-transcribe\scripts\bootstrap.ps1
  powershell -ExecutionPolicy Bypass -File .agents\skills\run-telop-transcribe\scripts\bootstrap.ps1 -Check
  powershell -ExecutionPolicy Bypass -File .agents\skills\run-telop-transcribe\scripts\bootstrap.ps1 -Model kotoba-whisper-v2.0 -WithSpeakers

macOS / Linux 用の bootstrap.sh と同じ役割。最低版は config/engines.json の python.min_version と合わせる。
このファイルは BOM 付き UTF-8 で保存する（Windows PowerShell 5.1 は BOM が無いと日本語を読み違える）。
#>
param(
  [switch]$Check,
  [switch]$WithSpeakers,
  [string]$Model = ''
)

$ErrorActionPreference = 'Stop'
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$Min = [version]'3.9'

function Test-Python([string]$Exe, [string[]]$Pre) {
  # Microsoft Store の案内だけを出す python.exe は、引数を付けると何も出さずに終わるので、ここで落ちる
  try {
    $out = & $Exe @Pre -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
    if ($LASTEXITCODE -eq 0 -and $out) {
      return ([version](@($out)[0].Trim())) -ge $Min
    }
  } catch { }
  return $false
}

function Find-Python {
  $cands = New-Object System.Collections.ArrayList
  [void]$cands.Add(@{ Exe = 'py'; Pre = @('-3') })
  [void]$cands.Add(@{ Exe = 'python'; Pre = @() })
  [void]$cands.Add(@{ Exe = 'python3'; Pre = @() })
  # winget で入れた直後は、このウィンドウの PATH が古いので、既定の置き場所も見る
  $root = Join-Path $env:LOCALAPPDATA 'Programs\Python'
  if (Test-Path $root) {
    foreach ($d in (Get-ChildItem $root -Directory | Sort-Object Name -Descending)) {
      [void]$cands.Add(@{ Exe = (Join-Path $d.FullName 'python.exe'); Pre = @() })
    }
  }
  foreach ($c in $cands) {
    $cmd = Get-Command $c.Exe -ErrorAction SilentlyContinue
    if ($cmd -and (Test-Python $cmd.Source $c.Pre)) {
      return @{ Exe = $cmd.Source; Pre = $c.Pre }
    }
  }
  return $null
}

function Install-Python {
  $winget = Get-Command winget -ErrorAction SilentlyContinue
  if (-not $winget) {
    Write-Host 'winget が見つかりません。Microsoft Store で「アプリ インストーラー」を入れるか、'
    Write-Host 'https://www.python.org/downloads/windows/ から Python を入れてから、もう一度実行してください。'
    exit 1
  }
  Write-Host '実行: winget install -e --id Python.Python.3.12'
  & $winget.Source install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
  if ($LASTEXITCODE -ne 0) {
    Write-Host "winget が終了コード $LASTEXITCODE で止まりました。表示を見て直してから、もう一度実行してください。"
    exit 1
  }
  # 入れた Python をこのウィンドウでも見えるようにする
  $env:Path = [Environment]::GetEnvironmentVariable('Path', 'User') + ';' + [Environment]::GetEnvironmentVariable('Path', 'Machine')
}

$py = Find-Python
if (-not $py) {
  if ($Check) {
    Write-Host "Python $Min 以上が見つかりません。-Check を外して実行すると入れます。"
    exit 1
  }
  Install-Python
  $py = Find-Python
  if (-not $py) {
    Write-Host '入れた Python が見つかりません。PowerShell を開き直して、もう一度実行してください。'
    exit 1
  }
}
Write-Host ("使う Python: " + $py.Exe + ' ' + ($py.Pre -join ' '))

$argsForSetup = New-Object System.Collections.ArrayList
[void]$argsForSetup.Add((Join-Path $Here 'setup_env.py'))
[void]$argsForSetup.Add($(if ($Check) { '--check' } else { '--install' }))
if ($WithSpeakers) { [void]$argsForSetup.Add('--with-speakers') }
if ($Model) { [void]$argsForSetup.Add('--model'); [void]$argsForSetup.Add($Model) }

$env:PYTHONUTF8 = '1'  # 日本語のファイル名と表示を UTF-8 で扱う
$pre = [string[]]$py.Pre
$rest = [string[]]$argsForSetup.ToArray()
& $py.Exe @pre @rest
exit $LASTEXITCODE
