[CmdletBinding()]
param(
    [string]$Region = $(if ($env:AWS_REGION) { $env:AWS_REGION } elseif ($env:AWS_DEFAULT_REGION) { $env:AWS_DEFAULT_REGION } else { "us-east-1" }),
    [string]$Profile = $env:AWS_PROFILE,
    [switch]$ValidateOnly
)

$ErrorActionPreference = "Stop"
$tableFiles = @(
    "talentai-users-table.json",
    "talentai-resumes-table.json",
    "talentai-pipeline-events-table.json",
    "talentai-activity-logs-table.json"
)

foreach ($tableFile in $tableFiles) {
    $tablePath = Join-Path $PSScriptRoot $tableFile
    $table = Get-Content -Raw $tablePath | ConvertFrom-Json
    $tableName = $table.TableName

    if (-not $tableName) {
        throw "Missing TableName in $tablePath"
    }

    Write-Host "Validated $tableName"

    if ($ValidateOnly) {
        continue
    }

    if (-not (Get-Command aws -ErrorAction SilentlyContinue)) {
        throw "AWS CLI is not installed. Install it, configure credentials, and rerun this script."
    }

    $awsArguments = @(
        "dynamodb", "create-table",
        "--cli-input-json", "file://$tablePath",
        "--region", $Region,
        "--output", "json"
    )
    if ($Profile) {
        $awsArguments += @("--profile", $Profile)
    }

    Write-Host "Creating $tableName in $Region..."
    & aws @awsArguments
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to create $tableName"
    }

    $waitArguments = @(
        "dynamodb", "wait", "table-exists",
        "--table-name", $tableName,
        "--region", $Region
    )
    if ($Profile) {
        $waitArguments += @("--profile", $Profile)
    }
    & aws @waitArguments
    if ($LASTEXITCODE -ne 0) {
        throw "Timed out waiting for $tableName"
    }
    Write-Host "$tableName is ACTIVE"
}
