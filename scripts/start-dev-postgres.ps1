$ErrorActionPreference = 'Stop'
$studioRoot = Split-Path $PSScriptRoot -Parent
$studioRuntime = Join-Path $studioRoot '.runtime'
$studioBin = Join-Path $studioRuntime 'pgsql/bin'
$studioData = Join-Path $studioRuntime 'pgdata'
$passwordFile = Join-Path $studioRuntime 'pg_password'
New-Item -ItemType Directory -Force $studioRuntime | Out-Null
if (!(Test-Path (Join-Path $studioBin 'pg_ctl.exe'))) {
    throw 'Download the official portable PostgreSQL archive and extract pgsql/bin, pgsql/lib and pgsql/share under .runtime first. See docs/runbooks/development.md.'
}
$initialized = Test-Path -LiteralPath (Join-Path $studioData 'PG_VERSION')
if ($initialized) {
    # Never reset credentials or silently restart an old trust-based cluster.
    $hba = Get-Content -LiteralPath (Join-Path $studioData 'pg_hba.conf')
    if ($hba -match '^\s*(?:local|host\w*)\s+[^#]*\strust(?:\s|#|$)') {
        throw 'Legacy trust authentication detected. Back up and migrate the cluster to SCRAM or move the stopped pgdata aside for a fresh development cluster.'
    }
    if (!(Test-Path -LiteralPath $passwordFile)) {
        throw 'Existing cluster: restore .runtime/pg_password with the psl password before starting.'
    }
} elseif (!(Test-Path -LiteralPath $passwordFile)) {
    # Limit access before writing the secret. New-Item refuses to overwrite an existing file.
    New-Item -ItemType File -Path $passwordFile | Out-Null
    $acl = Get-Acl -LiteralPath $passwordFile
    $acl.SetAccessRuleProtection($true, $false)
    $user = [Security.Principal.WindowsIdentity]::GetCurrent().User
    $acl.AddAccessRule([Security.AccessControl.FileSystemAccessRule]::new($user, 'FullControl', 'Allow'))
    Set-Acl -LiteralPath $passwordFile -AclObject $acl
    $bytes = [byte[]]::new(32)
    $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
    [IO.File]::WriteAllText($passwordFile, [Convert]::ToBase64String($bytes), [Text.Encoding]::ASCII)
}
$password = [IO.File]::ReadAllText($passwordFile).TrimEnd([char[]]"`r`n")
if ([string]::IsNullOrWhiteSpace($password) -or $password -match '[\r\n]') {
    throw 'Expected one non-empty password in .runtime/pg_password.'
}
if (!$initialized) {
    & (Join-Path $studioBin 'initdb.exe') -D $studioData -U psl --auth-host=scram-sha-256 --auth-local=scram-sha-256 "--pwfile=$passwordFile" --encoding=UTF8 --locale=C
    if ($LASTEXITCODE -ne 0) { throw 'initdb failed' }
}
& (Join-Path $studioBin 'pg_ctl.exe') -D $studioData -l (Join-Path $studioRuntime 'postgres.log') -o '-h 127.0.0.1 -p 55432' start
if ($LASTEXITCODE -ne 0) { throw 'Database start failed; check whether it is already running and inspect the log' }
$previousPassword = $env:PGPASSWORD
try {
    $env:PGPASSWORD = $password
    & (Join-Path $studioBin 'createdb.exe') -w -h 127.0.0.1 -p 55432 -U psl psl
    if ($LASTEXITCODE -ne 0) { Write-Warning 'Database creation failed or database already exists; inspect before proceeding.' }
} finally {
    $env:PGPASSWORD = $previousPassword
}
Write-Host 'For local Django commands in this shell, run: $env:PGPASSWORD = Get-Content -LiteralPath .runtime/pg_password -TotalCount 1'
