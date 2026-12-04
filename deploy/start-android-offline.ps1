param(
    [string]$Serial,
    [string]$Adb = (Join-Path $env:LOCALAPPDATA 'Android/Sdk/platform-tools/adb.exe')
)

$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$python = Join-Path $root '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $Adb -PathType Leaf)) { throw 'Вкажіть шлях до adb через -Adb.' }
if (-not (Test-Path -LiteralPath (Join-Path $root 'frontend/dist-android/index.html') -PathType Leaf)) {
    throw 'Спочатку виконайте npm.cmd run build:android у frontend.'
}

Push-Location $root
try {
    $devices = @(& $Adb devices | ForEach-Object { if ($_ -match '^([^\s]+)\s+device$') { $Matches[1] } })
    if ($LASTEXITCODE -ne 0) { throw 'Не вдалося перевірити пристрої adb.' }
    if (-not $Serial) {
        if ($devices.Count -ne 1) { throw 'Підключіть один авторизований телефон або вкажіть його через -Serial.' }
        $Serial = $devices[0]
    } elseif ($Serial -notin $devices) { throw 'Обраний телефон не авторизований у adb.' }

    & $python database/scripts/local_postgres.py start
    if ($LASTEXITCODE -ne 0) { throw 'Не вдалося запустити локальну PostgreSQL.' }
    & $Adb -s $Serial reverse tcp:8443 tcp:8443
    if ($LASTEXITCODE -ne 0) { throw 'Не вдалося відкрити USB-тунель.' }
    & $python deploy/android-server.py --ip 127.0.0.1 --port 8443
    if ($LASTEXITCODE -ne 0) { throw 'Локальний HTTPS-сервер завершився з помилкою.' }
} finally {
    Pop-Location
}
