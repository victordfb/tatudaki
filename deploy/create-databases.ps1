#requires -Version 5.1
<#
.SYNOPSIS
Creates the TatuDaki roles and databases on the shared LocalPlatform PostgreSQL.

.DESCRIPTION
Idempotent. For each of tatudaki_store, tatudaki_store_dev, tatudaki_relay and
tatudaki_relay_dev it creates a role and a database with the same name, owned by
the role, closed to every other role. Passwords come from deploy/.env and are
re-applied on every run (so editing .env and rerunning rotates them).
Secrets travel only on stdin; they are never arguments, output or logs.

Exit codes: 0 success, 2 bad or missing .env or password, 3 Docker or container
problem, 4 psql, SQL or -Verify failure, 1 anything unexpected.

.PARAMETER EnvFile
Path of the .env file. Default: .env next to this script.

.PARAMETER Container
LocalPlatform PostgreSQL container. Default: localplatform-postgres.

.PARAMETER SuperUser
PostgreSQL superuser used inside the container. Default: postgres.

.PARAMETER Verify
Creates nothing. Checks that every role connects to its own database and to
none of the other three.
#>
[CmdletBinding()]
param(
    [string]$EnvFile = (Join-Path $PSScriptRoot '.env'),
    [string]$Container = 'localplatform-postgres',
    [string]$SuperUser = 'postgres',
    [switch]$Verify
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$OutputEncoding = New-Object System.Text.UTF8Encoding($false)

$Databases = @(
    @{ Name = 'tatudaki_store'; Variable = 'TATUDAKI_STORE_PASSWORD' },
    @{ Name = 'tatudaki_store_dev'; Variable = 'TATUDAKI_STORE_DEV_PASSWORD' },
    @{ Name = 'tatudaki_relay'; Variable = 'TATUDAKI_RELAY_PASSWORD' },
    @{ Name = 'tatudaki_relay_dev'; Variable = 'TATUDAKI_RELAY_DEV_PASSWORD' }
)

function Stop-Script {
    param([int]$Code, [string]$Message)
    $ex = New-Object System.Exception($Message)
    $ex.Data['ExitCode'] = $Code
    throw $ex
}

function Read-EnvFile {
    param([string]$Path)
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        Stop-Script 2 "Env file not found: $Path. Copy deploy/.env.example to deploy/.env and fill it."
    }
    $values = @{}
    foreach ($line in (Get-Content -LiteralPath $Path -Encoding UTF8)) {
        $text = $line.Trim()
        if ($text -eq '' -or $text.StartsWith('#')) { continue }
        $index = $text.IndexOf('=')
        if ($index -lt 1) { continue }
        $key = $text.Substring(0, $index).Trim()
        $value = $text.Substring($index + 1).Trim()
        if ($value.Length -ge 2) {
            $first = $value[0]
            if (($first -eq '"' -or $first -eq "'") -and $value[$value.Length - 1] -eq $first) {
                $value = $value.Substring(1, $value.Length - 2)
            }
        }
        $values[$key] = $value
    }
    return $values
}

function Assert-Password {
    param([hashtable]$Values, [string]$Variable)
    if (-not $Values.ContainsKey($Variable) -or [string]::IsNullOrEmpty($Values[$Variable])) {
        Stop-Script 2 "Missing variable $Variable in the env file."
    }
    $password = [string]$Values[$Variable]
    if ($password.StartsWith('change-me', [System.StringComparison]::OrdinalIgnoreCase)) {
        Stop-Script 2 "Variable $Variable still has the placeholder value."
    }
    if ($password -notmatch '^[A-Za-z0-9_.~+=-]{16,}$') {
        Stop-Script 2 "Variable $Variable must have at least 16 characters from A-Za-z0-9_.~+=-."
    }
    return $password
}

function Invoke-Docker {
    param([string[]]$Arguments, [string]$InputText, [string[]]$Secrets = @())
    $previous = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        if ($PSBoundParameters.ContainsKey('InputText')) {
            $raw = $InputText | & docker @Arguments 2>&1
        } else {
            $raw = & docker @Arguments 2>&1
        }
        $code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $previous
    }
    $output = (@($raw | ForEach-Object { "$_" }) -join "`n")
    foreach ($secret in $Secrets) {
        if ($secret) { $output = $output.Replace($secret, '***') }
    }
    return [pscustomobject]@{ ExitCode = $code; Output = $output.Trim() }
}

function Assert-Container {
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
        Stop-Script 3 'docker was not found on PATH.'
    }
    $result = Invoke-Docker -Arguments @('inspect', '-f', '{{.State.Running}}', $Container)
    if ($result.ExitCode -ne 0 -or $result.Output -ne 'true') {
        Stop-Script 3 "Container '$Container' is missing or not running."
    }
}

function Test-DockerFailure {
    param([int]$Code)
    return ($Code -ge 125 -and $Code -le 127)
}

function Invoke-Provision {
    param([string]$Name, [string]$Password, [string]$Sql)
    $stdin = "\set role_name '$Name'`n\set role_password '$Password'`n$Sql"
    $arguments = @(
        'exec', '-i', $Container,
        'psql', '-X', '-q', '-t', '-A', '-v', 'ON_ERROR_STOP=1', '-U', $SuperUser, '-d', 'postgres'
    )
    $result = Invoke-Docker -Arguments $arguments -InputText $stdin -Secrets @($Password)
    if (Test-DockerFailure $result.ExitCode) {
        Stop-Script 3 "docker exec failed for '$Container' (exit $($result.ExitCode)): $($result.Output)"
    }
    if ($result.ExitCode -ne 0) {
        Stop-Script 4 "psql failed for $Name (exit $($result.ExitCode)): $($result.Output)"
    }
    return $result.Output
}

function Test-RoleConnection {
    param([string]$Role, [string]$Password, [string]$Database)
    $arguments = @(
        'exec', '-e', 'PGPASSWORD', '-i', $Container,
        'psql', '-X', '-q', '-h', '127.0.0.1', '-U', $Role, '-d', $Database, '-c', 'select 1'
    )
    $env:PGPASSWORD = $Password
    try {
        $result = Invoke-Docker -Arguments $arguments -Secrets @($Password)
    } finally {
        Remove-Item Env:\PGPASSWORD -ErrorAction SilentlyContinue
    }
    if (Test-DockerFailure $result.ExitCode) {
        Stop-Script 3 "docker exec failed for '$Container' (exit $($result.ExitCode)): $($result.Output)"
    }
    return $result
}

function Invoke-VerifyIsolation {
    param([hashtable]$Passwords)
    $failures = 0
    foreach ($role in $Databases) {
        foreach ($target in $Databases) {
            $result = Test-RoleConnection -Role $role.Name -Password $Passwords[$role.Name] -Database $target.Name
            $own = $role.Name -eq $target.Name
            if ($own) {
                $ok = $result.ExitCode -eq 0
                $expected = 'connects'
            } else {
                $ok = ($result.ExitCode -ne 0) -and ($result.Output -match 'permission denied')
                $expected = 'is denied'
            }
            if ($ok) {
                Write-Host "ok    $($role.Name) -> $($target.Name) $expected"
            } else {
                $failures++
                Write-Host "FAIL  $($role.Name) -> $($target.Name) should have been: $expected. $($result.Output)"
            }
        }
    }
    if ($failures -gt 0) {
        Stop-Script 4 "$failures isolation check(s) failed."
    }
    Write-Host 'Isolation verified: 4 own connections succeed, 12 cross connections are denied.'
}

try {
    $values = Read-EnvFile -Path $EnvFile
    $passwords = @{}
    foreach ($database in $Databases) {
        $passwords[$database.Name] = Assert-Password -Values $values -Variable $database.Variable
    }

    Assert-Container

    if ($Verify) {
        Invoke-VerifyIsolation -Passwords $passwords
    } else {
        $sqlPath = Join-Path $PSScriptRoot 'create-database.sql'
        if (-not (Test-Path -LiteralPath $sqlPath -PathType Leaf)) {
            Stop-Script 1 "SQL file not found: $sqlPath"
        }
        $sql = Get-Content -LiteralPath $sqlPath -Raw -Encoding UTF8
        foreach ($database in $Databases) {
            $status = Invoke-Provision -Name $database.Name -Password $passwords[$database.Name] -Sql $sql
            Write-Host $status
        }
    }
    exit 0
} catch {
    $code = 1
    if ($_.Exception.Data.Contains('ExitCode')) { $code = [int]$_.Exception.Data['ExitCode'] }
    [Console]::Error.WriteLine($_.Exception.Message)
    exit $code
}
