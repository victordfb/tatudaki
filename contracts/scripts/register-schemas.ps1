param(
    [string]$RegistryUrl,
    [switch]$DryRun,
    [switch]$RequireRegistry
)

$ErrorActionPreference = "Stop"
Push-Location (Join-Path $PSScriptRoot "..")
try {
    $gradleArgs = @("registerSchemas")
    if ($RegistryUrl) { $gradleArgs += "-PregistryUrl=$RegistryUrl" }
    if ($DryRun) { $gradleArgs += "-PdryRun=true" }
    if ($RequireRegistry) { $gradleArgs += "-PrequireRegistry=true" }
    $gradlew = if ($IsWindows -or $env:OS -eq "Windows_NT") { ".\gradlew.bat" } else { "./gradlew" }
    & $gradlew @gradleArgs
    exit $LASTEXITCODE
}
finally {
    Pop-Location
}
