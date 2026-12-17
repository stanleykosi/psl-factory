#requires -Version 7.3
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $repo
if ((git branch --show-current) -ne 'main' -or (git remote get-url origin) -ne 'https://github.com/stanleykosi/psl-factory.git') { throw 'Install from PSL main' }
$homeDir = Join-Path $env:LOCALAPPDATA 'PSLFactorySync'
$bin = Join-Path $homeDir 'scripts'
$task = 'PSL Factory main sync'
if ((Get-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue).State -eq 'Running') { throw 'Wait for the existing release to finish' }
New-Item -Path $bin -ItemType Directory -Force | Out-Null
foreach ($file in 'sync-main.ps1','package-railway.ps1','verify-railway-sync.ps1') {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot $file) -Destination $bin -Force
}
$exe = (Get-Process -Id $PID).Path
$arguments = '-NoLogo -NoProfile -NonInteractive -WindowStyle Hidden -File "{0}\sync-main.ps1" -Repository "{1}"' -f $bin,$repo
$action = New-ScheduledTaskAction -Execute $exe -Argument $arguments -WorkingDirectory $homeDir
$timer = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(5) -RepetitionInterval (New-TimeSpan -Minutes 5)
$me = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$login = New-ScheduledTaskTrigger -AtLogOn -User $me
$user = New-ScheduledTaskPrincipal -UserId $me -LogonType Interactive -RunLevel Limited
$options = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 2)
Register-ScheduledTask -TaskName $task -Principal $user -Trigger @($login,$timer) -Action $action -Settings $options -Force | Out-Null
Start-ScheduledTask -TaskName $task
