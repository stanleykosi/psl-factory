<# Read-only release check. Compares Git blob IDs without transmitting source or credentials. #>
[CmdletBinding()]
param(
    [ValidateSet('design-acceptance','production')]
    [string[]] $Environment = @('design-acceptance','production'),
    [ValidatePattern('^[a-f0-9]{9,40}$')]
    [string] $InspectRevision,
    [string] $Repository = (Split-Path -Parent $PSScriptRoot)
)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $Repository
function Get-ReleaseHead {
    $local = git rev-parse --verify refs/heads/main
    $remote = git ls-remote --exit-code origin refs/heads/main
    if ($LASTEXITCODE -or !$local -or ($remote -split '\s+')[0] -ne $local) {
        throw 'Local and GitHub main differ. Reconcile them before declaring a release.'
    }
    return $local
}
if ($InspectRevision) {
    $revision = git rev-parse --verify "${InspectRevision}^{commit}"
    if ($LASTEXITCODE) { throw 'Invalid inspection revision' }
    Write-Host "Inspecting $revision only. This mode does not check main."
} else {
    $revision = Get-ReleaseHead
}
function Get-SourceDigest([string[]] $Paths, [switch] $Client) {
    $rows = git -c core.quotePath=false ls-tree -r $revision -- $Paths
    if ($LASTEXITCODE -or !$rows) { throw 'Cannot read release inputs' }
    [string[]] $entries = foreach ($row in $rows) {
        if ($row -notmatch '^100\d{3} blob ([0-9a-f]+)\t(.+)$') { throw "Unexpected entry $row" }
        $file = $Matches[2]
        $blob = $Matches[1]
        if ($Client) { $file = $file.Substring('frontend/'.Length) }
        if ($file -eq 'scripts/railway-worker.sh') { $file = 'railway-worker.sh' }
        "$file $blob"
    }
    [array]::Sort($entries,[StringComparer]::Ordinal)
    $bytes = [Text.Encoding]::UTF8.GetBytes(($entries -join "`n"))
    [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($bytes)).ToLowerInvariant()
}
# Both sides traverse config recursively, including config/observability.py and config/worker.py.
$serverFiles = @(
    'apps','adapters','config','contracts','fixtures','reference',
    'requirements.lock','requirements.deploy.txt','SOURCE-MANIFEST.json','manage.py','scripts/railway-worker.sh'
)
$worker = Get-SourceDigest ($serverFiles + 'deploy/worker/Dockerfile')
$api = Get-SourceDigest ($serverFiles + @('Dockerfile','scripts/railway-entrypoint.sh','scripts/run_migrations.py'))
$client = Get-SourceDigest @('frontend/src','frontend/next.config.ts','frontend/package.json','frontend/package-lock.json') -Client
$backendProbe = @'
cd /app && python - <<'PY'
from pathlib import Path
from hashlib import sha1, sha256
files = [p for root in ('apps','adapters','config','contracts','fixtures','reference')
         for p in Path(root).rglob('*') if p.is_file() and '__pycache__' not in p.parts]
files += list(map(Path, ('requirements.lock','requirements.deploy.txt','SOURCE-MANIFEST.json','manage.py','railway-worker.sh')))
for path in ('Dockerfile', 'deploy/worker/Dockerfile', 'scripts/railway-entrypoint.sh', 'scripts/run_migrations.py'):
    if Path(path).is_file():
        files.append(Path(path))
def entry(p):
    data = p.read_bytes()
    return str(p) + ' ' + sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()
print('SOURCE', sha256('\n'.join(sorted(map(entry,files))).encode()).hexdigest())
PY
'@
$frontendProbe = @'
cd /app && node --input-type=module <<'JS'
import { readFileSync, readdirSync } from 'node:fs'
import { createHash } from 'node:crypto'
const files = ['next.config.ts','package.json','package-lock.json']
function walk(dir) {
  for (const item of readdirSync(dir,{withFileTypes:true})) {
    const path = dir+'/'+item.name
    if (item.isDirectory()) walk(path)
    else if (item.isFile()) files.push(path)
  }
}
walk('src')
const rows = files.map(path => {
  const bytes = readFileSync(path)
  return path+' '+createHash('sha1').update('blob '+bytes.length+'\0').update(bytes).digest('hex')
})
console.log('SOURCE', createHash('sha256').update(rows.sort().join('\n')).digest('hex'))
JS
'@
function Get-ReleaseServices {
    $project = railway status --json | ConvertFrom-Json -Depth 120
    if ($LASTEXITCODE -or $project.id -ne 'f957481b-c6f7-43af-bc66-449a330a9d53') { throw 'Check the Railway project link' }
    foreach ($name in $Environment) {
        $envRow = $project.environments.edges.node | Where-Object name -eq $name
        $prefix = $name.Split('-')[0]
        foreach ($kind in 'api','worker','frontend') {
            $service = "psl-$prefix-$kind"
            $row = $envRow.serviceInstances.edges.node | Where-Object serviceName -eq $service
            if (!$row.latestDeployment.id -or $row.latestDeployment.status -ne 'SUCCESS') { throw "$service is missing or not ready" }
            [pscustomobject]@{name=$service;environment=$name;id=$row.serviceId;deployment=$row.latestDeployment.id;kind=$kind}
        }
    }
}
$before = @(Get-ReleaseServices)
$results = foreach ($item in $before) {
    $web = $item.kind -eq 'frontend'
    $probe = if ($web) { $frontendProbe } else { $backendProbe }
    $expected = if ($web) { $client } elseif ($item.kind -eq 'api') { $api } else { $worker }
    $encoded = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($probe.Replace("`r","")+"`n"))
    $response = railway ssh -s $item.id -e $item.environment "echo $encoded | base64 -d | sh"
    $ok = $LASTEXITCODE -eq 0 -and ($response -contains "SOURCE $expected")
    [pscustomobject]@{service=$item.name;deployment=$item.deployment;matched=$ok}
}
$results | Sort-Object service | Format-Table | Out-Host
if ($results.Count -ne $before.Count -or $results.matched -contains $false) { throw 'At least one service differs or could not be inspected' }
$after = @(Get-ReleaseServices)
if (Compare-Object $before $after -Property id,deployment) { throw 'Deployments changed during verification' }
if (!$InspectRevision -and (Get-ReleaseHead) -ne $revision) { throw 'Main moved during verification' }
Write-Host "Verified $($results.Count) service source trees at $revision"
