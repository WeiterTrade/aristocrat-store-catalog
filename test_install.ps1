# Пробная установка server/install.ps1 на чистой Windows. Запускает .github/workflows/server.yml, на своём сервере не запускать.
$ErrorActionPreference = 'Stop'
$app = "$env:ProgramFiles\Aristocrat Biblioteka"; $certs = "$env:ProgramData\Aristocrat Biblioteka\data\https"
New-Item -ItemType Directory -Force $app, $certs, site\icons | Out-Null
Copy-Item (Get-Command node).Source "$app\node.exe"
icacls "$env:ProgramData\Aristocrat Biblioteka\data" /inheritance:r /grant '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' '*S-1-5-19:(OI)(CI)M' /T | Out-Null
$ip = (Get-NetIPAddress -AddressFamily IPv4 | Where-Object IPAddress -ne '127.0.0.1' | Select-Object -First 1).IPAddress
$openssl = "$env:ProgramFiles\Git\usr\bin\openssl.exe"
$ErrorActionPreference = 'Continue'
& $openssl req -x509 -newkey rsa:2048 -nodes -keyout k.pem -out c.pem -days 5 -subj '/O=x' -addext "subjectAltName=IP:$ip" 2>$null
$ErrorActionPreference = 'Stop'
[IO.File]::WriteAllText("$certs\address.pem", (Get-Content c.pem -Raw) + (Get-Content k.pem -Raw))
[IO.File]::WriteAllText("$certs\account.pem", 'x')
# маленький каталог вместо настоящего
Copy-Item -Recurse server, get, tv site
'{"apps":[]}' | Out-File -Encoding ascii site\catalog.json; '{}' | Out-File -Encoding ascii site\links.json; New-Item site\files.txt | Out-Null
Start-Process python -ArgumentList '-m', 'http.server', '9000', '--bind', '127.0.0.1', '--directory', 'site' -WindowStyle Hidden
Start-Sleep 2
$env:STORE_BASE = 'http://127.0.0.1:9000'; $env:STORE_PASSWORD = 'проверка-пароля'
# Так же, как вставит человек: текстом, а не файлом. python не называет кодировку, поэтому читаем сами.
$text = [IO.File]::ReadAllText("$pwd\server\install.ps1")
Invoke-Expression $text
$address = "https://${ip}:8101"
$basic = 'Basic ' + [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes('oleg:проверка-пароля'))
function Code($path, $more) { & curl.exe -s -k -o NUL -w '%{http_code}' @more "$address$path" }
'привет' | Out-File -Encoding utf8 p.txt
$got = @((Code '/catalog.json'), (Code '/manage/'), (Code '/manage/' @('-H', "Authorization: $basic")), (Code '/manage/files/a/p.txt' @('-H', "Authorization: $basic", '-T', 'p.txt')), (Code '/own/a/p.txt'), (Code '/manage/files/a/' @('-H', "Authorization: $basic", '-X', 'DELETE')), (Code '/own/a/p.txt')) -join ' '
if ($got -ne '200 401 200 201 200 204 404') { throw $got }
# под какой учётной записью работает и сколько занимает
$p = Get-CimInstance Win32_Process -Filter "Name='node.exe'" | Where-Object ExecutablePath -like '*Store Server*'
"$((Invoke-CimMethod $p -MethodName GetOwner).User), $([int]($p.WorkingSetSize / 1MB)) МБ"
if ((Invoke-CimMethod $p -MethodName GetOwner).User -ne 'LOCAL SERVICE') { throw 'не та учётная запись' }
# повторная установка: пароль прежний, работает
$env:STORE_PASSWORD = 'другой-пароль'
Invoke-Expression $text
if ((Code '/manage/' @('-H', "Authorization: $basic")) -ne '200') { throw 'пароль не сохранился' }
Get-ScheduledTask 'Aristocrat Store Server' | Get-ScheduledTaskInfo | Format-List LastTaskResult, NextRunTime
Invoke-Expression ([IO.File]::ReadAllText("$pwd\server\remove.ps1"))
if ((Test-Path "$env:ProgramData\Aristocrat Store Server") -or (Get-ScheduledTask 'Aristocrat Store Server' -ErrorAction SilentlyContinue)) { throw 'не убралось' }
