# Installed outside the working tree. A feature branch cannot replace the running release scripts.
#requires -Version 7.3
param([Parameter(Mandatory)][string] $Repository, [switch] $VerifyOnly)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$env:GIT_TERMINAL_PROMPT = '0'
$env:GCM_INTERACTIVE = 'never'
$env:GH_PROMPT_DISABLED = '1'
$root = Join-Path $env:LOCALAPPDATA 'PSLFactorySync'
$stateFile = Join-Path $root 'release.json'
$pending = Join-Path $root 'partial.json'
$stage = $null
$log = Join-Path $root 'sync.log'
$project = 'f957481b-c6f7-43af-bc66-449a330a9d53'
$repo = 'stanleykosi/psl-factory'
$environments = @('design-acceptance','production')
New-Item -ItemType Directory -Force -Path $root | Out-Null
$mutex = [IO.File]::Open((Join-Path $root 'lock'), 'OpenOrCreate', 'ReadWrite', 'None')
function Write-Status($message) {
    $line = "$(Get-Date -Format o) $message"
    Add-Content -LiteralPath $log -Value $line
    Write-Host $line
}
function Assert-Head {
    $ref = git ls-remote --exit-code origin refs/heads/main
    if (($ref -split '\s+')[0] -ne $sha) { throw 'Main moved. Recheck on next cycle.' }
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
function Get-Deployments {
    $p = railway status --json | ConvertFrom-Json -Depth 120
    if ($p.id -ne $project) { throw 'Railway project mismatch' }
    $ids = @{}
    foreach ($name in $environments) {
        $row = $p.environments.edges.node | Where-Object name -eq $name
        foreach ($kind in 'api','worker','frontend') {
            $service = "psl-$($name.Split('-')[0])-$kind"
            $d = ($row.serviceInstances.edges.node | Where-Object serviceName -eq $service).latestDeployment
            if (!$d.id -or $d.status -ne 'SUCCESS') { throw "$service is missing, busy or unhealthy" }
            $ids[$service] = $d.id
        }
    }
    return $ids
}
function Assert-Stable {
    $now = Get-Deployments
    foreach ($key in $now.Keys) {
        if ($now[$key] -ne $ids[$key]) { throw "$key changed independently. Verify before continuing." }
    }
}
function Save-Release {
    @{sha=$sha;deployments=$ids} | ConvertTo-Json | Set-Content -LiteralPath "$stateFile.tmp"
    Move-Item -Force -LiteralPath "$stateFile.tmp" -Destination $stateFile
    if (Test-Path -LiteralPath $pending) { Remove-Item -LiteralPath $pending }
    Write-Status "Verified both workspaces at $sha"
}
function Test-Site($name) {
    $sites = if ($name -eq 'production') { 'psl-factory','psl-web-production' }
             else { 'psl-design-frontend-design-acceptance','psl-design-web-design-acceptance' }
    $site = "https://$($sites[0]).up.railway.app"
    foreach ($url in "https://$($sites[1]).up.railway.app/health/", "$site/sign-in", "$site/api/v1/session") {
        $r = Invoke-WebRequest $url -MaximumRedirection 0 -TimeoutSec 30
        if ($r.StatusCode -ne 200) { throw "Health failed $url" }
        if ($url.EndsWith('sign-in') -and $r.Content -notmatch 'Sign in') { throw 'Sign-in page unavailable' }
        if ($url.EndsWith('session') -and ($r.Content | ConvertFrom-Json).signed_in -ne $false) { throw 'Session check failed' }
    }
}
function Publish-Service($name,$kind) {
    Assert-Head
    Assert-Stable
    $service = "psl-$($name.Split('-')[0])-$kind"
    Write-Status "Publishing $service $sha"
    $argsList = @('-p',$project,'-s',$service,'-e',$name)
    $receipt = railway up (Join-Path $package $kind) --path-as-root --no-gitignore --detach --json @argsList -m "main $sha" | Out-String
    for ($i=0; $i -lt 90; $i++) {
        Start-Sleep -Seconds 10
        $latest = @(railway deployment list @argsList --limit 1 --json | ConvertFrom-Json -Depth 120)[0]
        if (!$latest.id -or $latest.id -eq $ids[$service]) { continue }
        if (!$receipt.Contains($latest.id)) { throw "Unexpected deployment for $service" }
        if ($latest.status -in 'FAILED','CRASHED','REMOVED','SKIPPED') { throw "$service deployment failed" }
        if ($latest.status -eq 'SUCCESS') {
            $ids[$service] = $latest.id
            $progress[$service] = @{sha=$sha; id=$latest.id}
            $progress | ConvertTo-Json | Set-Content -LiteralPath $pending
            Write-Status "$service ready $($latest.id)"
            return
        }
    }
    throw "$service timed out"
}
try {
    Set-Location -LiteralPath $Repository
    if ((git remote get-url origin) -ne "https://github.com/$repo.git") { throw 'Unexpected remote' }
    git fetch --quiet --no-tags --no-recurse-submodules origin refs/heads/main:refs/remotes/origin/main
    $sha = git rev-parse --verify refs/remotes/origin/main
    if (!$VerifyOnly) {
        try { Update-Local } catch { Write-Status 'Local update held. Inspect Git status.' }
    }
    $last = if (Test-Path $stateFile) { Get-Content $stateFile -Raw | ConvertFrom-Json -AsHashtable }
    $progress = @{}
    if (Test-Path -LiteralPath $pending) { $progress = Get-Content $pending -Raw | ConvertFrom-Json -AsHashtable }
    if (!$VerifyOnly -and $last.sha -eq $sha -and !$progress.Count) { return }
    $ids = Get-Deployments
    $verify = Join-Path $PSScriptRoot 'verify-railway-sync.ps1'
    if ($VerifyOnly -or !$last -or ($ids.Keys | Where-Object { $last.deployments[$_] -ne $ids[$_] -and $progress[$_].id -ne $ids[$_] })) {
        # Never replace an unknown manual deployment or a colleague's preview.
        & $verify -Repository $Repository -InspectRevision $sha
        foreach ($name in $environments) { Test-Site $name }
        Assert-Head
        Assert-Stable
        Save-Release
        return
    }
    $changed = @(git diff --no-renames --name-only $last.sha $sha)
    $server = $changed -match '^(apps/|adapters/|config/|contracts/|fixtures/|reference/|manage.py$|SOURCE-MANIFEST.json$|requirements\.(lock|deploy.txt)$|scripts/railway-worker.sh$)'
    $kinds = @(
        if ($server -or $changed -contains 'Dockerfile') { 'api' }
        if ($server -or $changed -contains 'deploy/worker/Dockerfile') { 'worker' }
        if ($changed -match '^frontend/') { 'frontend' }
    )
    foreach ($service in $progress.Keys) {
        $kind = $service.Split('-')[-1]
        if ($kind -notin $kinds) { $kinds += $kind }
    }
    if ($kinds.Count) {
        $runs = (gh api "repos/$repo/actions/runs?branch=main&event=push&head_sha=$sha&per_page=100" | ConvertFrom-Json).workflow_runs
        foreach ($path in '.github/workflows/backend-checks.yml','.github/workflows/frontend-checks.yml') {
            $check = $runs | Where-Object path -eq $path | Sort-Object id -Descending | Select-Object -First 1
            if ($check.head_sha -ne $sha -or $check.conclusion -ne 'success') {
                Write-Status "Holding $sha for $path $($check.status) $($check.conclusion)"
                return
            }
        }
        $stage = Join-Path $root ([guid]::NewGuid().ToString('N'))
        $package = Join-Path $stage "railway-$sha"
        & "$PSScriptRoot/package-railway.ps1" -Revision $sha -Repository $Repository -OutputRoot $stage
    }
    foreach ($name in $environments) {
        foreach ($kind in $kinds) {
            $service = "psl-$($name.Split('-')[0])-$kind"
            if ($progress[$service].sha -eq $sha -and $progress[$service].id -eq $ids[$service]) { continue }
            Publish-Service $name $kind
        }
        & $verify -Environment $name -Repository $Repository -InspectRevision $sha
        Test-Site $name
    }
    Assert-Head
    Assert-Stable
    Save-Release
} catch {
    Write-Status "Held at line $($_.InvocationInfo.ScriptLineNumber) $($_.Exception.Message.Split([char]10)[0])"
    exit 1
} finally {
    $mutex.Dispose()
    if ($stage -and (Test-Path -LiteralPath $stage)) {
        $dir = Get-Item -LiteralPath $stage
        if ($dir.Parent.FullName -eq $root -and $dir.Name -match '^[a-f0-9]{32}$' -and !$dir.LinkType -and
            !(Get-ChildItem -LiteralPath $stage -Force -Recurse -Attributes ReparsePoint)) {
            Remove-Item -LiteralPath $dir.FullName -Recurse -Force
        }
    }
}
