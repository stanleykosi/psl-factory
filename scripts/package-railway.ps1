<#
Build clean Railway service directories from an immutable Git revision.
Upload only the resulting service directory, never the checkout. The Railway CLI
uploads its source archive before Docker evaluates .dockerignore.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [ValidatePattern('^[0-9a-f]{9,40}$')]
    [string] $Revision,
    [switch] $ArchiveOnly,
    [string] $Repository,
    [string] $OutputRoot = '.runtime'
)

$ErrorActionPreference = 'Stop'
if (-not $Repository) { $Repository = Split-Path -Parent $PSScriptRoot }
Set-Location -LiteralPath $Repository
$commit = git rev-parse --verify "${Revision}^{commit}"
if ($LASTEXITCODE -ne 0 -or $commit -notmatch '^[0-9a-f]{40}$') { throw 'Unknown commit' }
$target = Join-Path $OutputRoot "railway-$commit"
if (Test-Path -LiteralPath $target) { throw "Release directory already exists at $target" }
New-Item -ItemType Directory -Path $target | Out-Null

function New-CheckedArchive {
    param([string] $Archive, [string[]] $Sources, [string] $Prefix = '')
    $pending = "$Archive.pending"
    try {
        git archive --format=tar "--prefix=$Prefix" -o $pending $commit -- @Sources
        if ($LASTEXITCODE -ne 0) { throw 'Could not archive the release' }
        python -I -B (Join-Path $PSScriptRoot 'railway_archive.py') $pending
        if ($LASTEXITCODE -ne 0) { throw 'Deployment archive failed validation' }
        Move-Item -LiteralPath $pending -Destination $Archive
    } finally {
        if (Test-Path -LiteralPath $pending) { Remove-Item -LiteralPath $pending }
    }
}

function Export-FactoryArchive {
    param([string] $Service, [string[]] $Sources)
    $archive = Join-Path $target "$Service.tar"
    New-CheckedArchive -Archive $archive -Sources $Sources -Prefix "$Service/"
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
Export-FactoryArchive -Service 'api' -Sources ($server + @('Dockerfile', 'scripts/railway-entrypoint.sh', 'scripts/run_migrations.py'))
$client = Join-Path $target 'frontend.tar'
New-CheckedArchive -Archive $client -Sources @('frontend')
if (-not $ArchiveOnly) {
    tar -xf $client -C $target
    if ($LASTEXITCODE -ne 0) { throw 'Could not extract frontend' }
}
$manifest = foreach ($service in 'api','worker','frontend') {
    $hash = (Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $target "$service.tar")).Hash
    "$hash  $service.tar"
}
Set-Content -LiteralPath (Join-Path $target 'SHA256SUMS') -Value $manifest -Encoding ascii
Write-Output "Packaged API, worker and frontend for $commit in $target"
