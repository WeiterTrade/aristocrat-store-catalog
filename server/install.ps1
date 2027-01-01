# Ставит папку магазина на Windows-сервер, где уже работает Aristocrat Библиотека. Вставить в PowerShell от имени администратора:
#   irm https://raw.githubusercontent.com/WeiterTrade/aristocrat-store-catalog/main/server/install.ps1 | iex
# Ничего постороннего не ставит: берёт копию node.exe и готовый сертификат у Библиотеки, саму Библиотеку не меняет.
#   Программа: C:\Program Files\Aristocrat Store Server   Данные: C:\ProgramData\Aristocrat Store Server
# Повторный запуск обновляет программу, пароль остаётся. Новый пароль: сначала $env:STORE_NEW_PASSWORD = 1
# Убрать: server/remove.ps1
& {
  $ErrorActionPreference = 'Stop'
  $name = 'Aristocrat Store Server'
  $base = if ($env:STORE_BASE) { $env:STORE_BASE } else { 'https://raw.githubusercontent.com/WeiterTrade/aristocrat-store-catalog/main' }
  $port = if ($env:STORE_PORT) { [int]$env:STORE_PORT } else { 8101 }
  $program = Join-Path $env:ProgramFiles $name
  $data = Join-Path $env:ProgramData $name
  $library = Join-Path $env:ProgramFiles 'Aristocrat Biblioteka\node.exe'
  $certs = Join-Path $env:ProgramData 'Aristocrat Biblioteka\data\https'
  $node = Join-Path $program 'node.exe'
  $script = Join-Path $program 'server.mjs'
  $settings = Join-Path $data 'settings.json'
  function Say($text, $color = 'Gray') { Write-Host $text -ForegroundColor $color }
  function Run($what) { if ($LASTEXITCODE -ne 0) { throw "Не получилось: $what (код $LASTEXITCODE)" } }
  try {
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    if (-not ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'Откройте PowerShell от имени администратора и повторите.' }
    if (-not (Test-Path -LiteralPath $library)) { throw "Не нашлась Библиотека: $library" }
    if (-not (Get-ChildItem -LiteralPath $certs -Filter *.pem -ErrorAction SilentlyContinue | Where-Object Name -ne 'account.pem')) { throw "Не нашёлся сертификат Библиотеки в папке $certs. Включите в ней адрес с https." }
    $old = Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
    if ($old) { Stop-ScheduledTask -TaskName $name; Start-Sleep 2 }
    $busy = Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($busy) { throw "Порт $port уже занят программой $((Get-Process -Id $busy.OwningProcess).ProcessName)." }

    Say '1/5 Копирую программу'
    New-Item -ItemType Directory -Force -Path $program, $data | Out-Null
    Copy-Item -LiteralPath $library -Destination $node -Force
    Invoke-WebRequest -UseBasicParsing -Uri "$base/server/server.mjs" -OutFile "$script.new"
    Move-Item -LiteralPath "$script.new" -Destination $script -Force

    Say '2/5 Записываю настройки'
    $kept = if (Test-Path -LiteralPath $settings) { (Get-Content -LiteralPath $settings -Raw -Encoding UTF8 | ConvertFrom-Json).password }
    $value = [ordered]@{ port = $port; base = $base; certs = $certs }
    if ($kept) { $value.password = $kept }
    [IO.File]::WriteAllText($settings, ($value | ConvertTo-Json))
    # Папку данных видят только система, администраторы и служебная учётная запись LocalService, под которой программа работает.
    & icacls.exe $data /inheritance:r /grant '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' '*S-1-5-19:(OI)(CI)M' /Q | Out-Null; Run 'права на папку'
    $address = & $node $script $data --address; Run 'чтение сертификата. Возможно, его срок вышел: проверьте адрес с https в Библиотеке'

    if (-not $kept -or $env:STORE_NEW_PASSWORD) {
      Say '3/5 Пароль для страницы, где вы добавляете свои программы. Не короче 10 знаков, на экране он не виден.' 'Yellow'
      while ($true) {
        if ($env:STORE_PASSWORD) { $first = $second = $env:STORE_PASSWORD }
        else { $first, $second = 'Придумайте пароль', 'Повторите пароль' | ForEach-Object { (New-Object Net.NetworkCredential '', (Read-Host $_ -AsSecureString)).Password } }
        if ($first -cne $second) { Say 'Пароли не совпали, ещё раз.' 'Yellow'; continue }
        if ($first.Length -lt 10) { if ($env:STORE_PASSWORD) { throw 'Короткий пароль' }; Say 'Слишком короткий, нужно не меньше 10 знаков.' 'Yellow'; continue }
        break
      }
      # Через переменную окружения, а не по конвейеру: PowerShell 5.1 портит там русские буквы.
      $env:STORE_SECRET = $first
      try { & $node $script $data --password; Run 'запись пароля' } finally { Remove-Item Env:STORE_SECRET }
      $first = $second = $null
    } else { Say '3/5 Пароль остался прежним' }

    Say '4/5 Включаю запуск вместе с Windows и открываю порт'
    $action = New-ScheduledTaskAction -Execute $node -Argument "--max-old-space-size=128 --max-semi-space-size=1 `"$script`" `"$data`"" -WorkingDirectory $program
    # Второй запуск раз в пять минут поднимает программу, если она остановилась. Работающую не трогает.
    $triggers = (New-ScheduledTaskTrigger -AtStartup), (New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 5))
    $rules = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
    $who = New-ScheduledTaskPrincipal -UserId 'S-1-5-19' -LogonType ServiceAccount
    Register-ScheduledTask -TaskName $name -Action $action -Trigger $triggers -Settings $rules -Principal $who -Description 'Раздаёт файлы магазина Aristocrat Store' -Force | Out-Null
    Get-NetFirewallRule -Name 'AristocratStoreServer' -ErrorAction SilentlyContinue | Remove-NetFirewallRule
    New-NetFirewallRule -Name 'AristocratStoreServer' -DisplayName $name -Direction Inbound -Action Allow -Protocol TCP -LocalPort $port -Program $node | Out-Null

    Say '5/5 Запускаю и проверяю'
    Start-ScheduledTask -TaskName $name
    $ready = $false
    foreach ($n in 1..40) {
      Start-Sleep 1
      if ((& curl.exe -s -k -o NUL -w '%{http_code}' --max-time 5 "$address/tv/") -eq '200') { $ready = $true; break }
    }
    if (-not $ready) { throw "Программа не ответила. Последние строки журнала:`n$((Get-Content -LiteralPath (Join-Path $data 'log.txt') -Tail 15 -Encoding UTF8 -ErrorAction SilentlyContinue) -join "`n")" }
    Say ''
    Say 'Готово. Адрес папки магазина:' 'Green'
    Say "  $address" 'Green'
    Say "Свои программы добавлять здесь (имя любое, пароль тот, что вы придумали): $address/manage/"
    Say 'Файлы магазина сейчас скачиваются, это займёт несколько минут.'
  } catch { Say "Остановилось: $($_.Exception.Message)" 'Red'; if ($env:STORE_PASSWORD) { exit 1 } }
}
