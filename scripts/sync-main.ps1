# Installed outside the working tree. A feature branch cannot replace the local updater.
#requires -Version 7.3
param([Parameter(Mandatory)][string] $Repository)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$env:GIT_TERMINAL_PROMPT = '0'
$env:GCM_INTERACTIVE = 'never'
$env:GH_PROMPT_DISABLED = '1'
$root = Join-Path $env:LOCALAPPDATA 'PSLFactorySync'
$log = Join-Path $root 'sync.log'
$repo = 'stanleykosi/psl-factory'
New-Item -ItemType Directory -Force -Path $root | Out-Null
$mutex = [IO.File]::Open((Join-Path $root 'lock'), 'OpenOrCreate', 'ReadWrite', 'None')
function Write-Status($message) {
    $line = "$(Get-Date -Format o) $message"
    Add-Content -LiteralPath $log -Value $line
    Write-Host $line
}
function Update-Local {
    if ((git branch --show-current) -ne 'main') { Write-Status 'Local checkout held on another branch'; return }
    if ((git rev-parse HEAD) -eq $sha) { return }
    foreach ($marker in 'MERGE_HEAD','REBASE_HEAD','rebase-apply','rebase-merge','CHERRY_PICK_HEAD','REVERT_HEAD','sequencer','BISECT_START','index.lock') {
        if (Test-Path -LiteralPath (git rev-parse --git-path $marker)) { Write-Status 'Local Git operation active'; return }
    }
    if (git status --porcelain --untracked-files=no) { Write-Status 'Local tracked edits preserved'; return }
    if ((git merge-base HEAD $sha) -ne (git rev-parse HEAD)) { Write-Status 'Local commits preserved'; return }
    if ((git branch --show-current) -ne 'main') { return }
    git merge --ff-only --no-overwrite-ignore --no-autostash --quiet $sha
    Write-Status "Local main advanced to $sha"
}
try {
    Set-Location -LiteralPath $Repository
    if ((git remote get-url origin) -ne "https://github.com/$repo.git") { throw 'Unexpected remote' }
    git fetch --quiet --no-tags --no-recurse-submodules origin refs/heads/main:refs/remotes/origin/main
    $sha = git rev-parse --verify refs/remotes/origin/main
    Update-Local
} catch {
    Write-Status "Local update held at line $($_.InvocationInfo.ScriptLineNumber). Check Git status and access."
    exit 1
} finally {
    $mutex.Dispose()
}
