<#
Build clean Railway service directories from an immutable Git revision.
This only prepares the files. No credentials or working tree files are read.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [ValidatePattern('^[0-9a-f]{9,40}$')]
    [string] $Revision,
    [switch] $ArchiveOnly,
    [string] $Repository = (Split-Path -Parent $PSScriptRoot),
    [string] $OutputRoot = '.runtime'
)

$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $Repository
$commit = git rev-parse --verify "${Revision}^{commit}"
if ($LASTEXITCODE -ne 0 -or $commit -notmatch '^[0-9a-f]{40}$') { throw 'Unknown commit' }
$target = Join-Path $OutputRoot "railway-$commit"
if (Test-Path -LiteralPath $target) { throw "Release directory already exists at $target" }
New-Item -ItemType Directory -Path $target | Out-Null

function Export-FactoryArchive {
    param([string] $Service, [string[]] $Sources)
    $archive = Join-Path $target "$Service.tar"
    git archive --format=tar "--prefix=$Service/" -o $archive $commit -- @Sources
    if ($LASTEXITCODE -ne 0) { throw "Could not archive $Service" }
    if ($ArchiveOnly) {
        # Compact Railway uploads use the archive directly and derive their image from the same Dockerfile.
        $dockerfile = if ($Service -eq 'worker') { 'worker/deploy/worker/Dockerfile' } else { 'api/Dockerfile' }
        tar -xf $archive -C $target $dockerfile
    } else {
        tar -xf $archive -C $target
    }
    if ($LASTEXITCODE -ne 0) { throw "Could not extract $Service" }
}

$server = @('apps', 'adapters', 'config', 'contracts', 'fixtures', 'reference',
            'manage.py', 'SOURCE-MANIFEST.json', 'requirements.lock', 'requirements.deploy.txt',
            'scripts/railway-worker.sh')
Export-FactoryArchive -Service 'worker' -Sources ($server + 'deploy/worker/Dockerfile')
$worker = Join-Path $target 'worker'
Copy-Item -LiteralPath (Join-Path $worker 'deploy/worker/Dockerfile') -Destination (Join-Path $worker 'Dockerfile')
$entrypoint = Get-Content -LiteralPath (Join-Path $worker 'Dockerfile') -Raw
if ($entrypoint -match 'gunicorn|manage.py migrate' -or $entrypoint -notmatch 'exec sh /app/railway-worker.sh') {
    throw 'Expected a worker-only container'
}
Export-FactoryArchive -Service 'api' -Sources ($server + 'Dockerfile')
$client = Join-Path $target 'frontend.tar'
git archive --format=tar -o $client $commit -- frontend
if ($LASTEXITCODE -ne 0) { throw 'Could not archive frontend' }
if (-not $ArchiveOnly) {
    tar -xf $client -C $target
    if ($LASTEXITCODE -ne 0) { throw 'Could not extract frontend' }
}
Write-Output "Packaged API, worker and frontend for $commit in $target"
