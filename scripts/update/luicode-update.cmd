@echo off
echo luicode-update: starting...
(
  powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference = 'Stop'; & ([scriptblock]::Create((Invoke-RestMethod 'https://raw.githubusercontent.com/Luigibarte4563/luicode/main/scripts/install.ps1'))) -UpdateOnly" %*
  call exit /b %%errorlevel%%
)
