# Убирает папку магазина с сервера вместе с файлами. Библиотеку и её сертификат не трогает.
& {
  $name = 'Aristocrat Store Server'
  Stop-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
  Unregister-ScheduledTask -TaskName $name -Confirm:$false -ErrorAction SilentlyContinue
  Get-NetFirewallRule -Name 'AristocratStoreServer' -ErrorAction SilentlyContinue | Remove-NetFirewallRule
  Start-Sleep 2
  Remove-Item -LiteralPath (Join-Path $env:ProgramFiles $name), (Join-Path $env:ProgramData $name) -Recurse -Force -ErrorAction SilentlyContinue
  Write-Host 'Папка магазина убрана с сервера'
}
