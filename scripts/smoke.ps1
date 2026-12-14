#Requires -Version 5.1
# One-shot demo: boot the backend, run one search, print a compact table, stop it.
$ErrorActionPreference = "Stop"

$port = 8011
$base = "http://127.0.0.1:$port"
$root = Split-Path -Parent $PSScriptRoot
$backend = Join-Path $root "backend"
$stdout = Join-Path $env:TEMP "quickcompare-smoke-$port.out.log"
$stderr = Join-Path $env:TEMP "quickcompare-smoke-$port.err.log"

$server = $null
$pushed = $false
$hadPreviousPort = Test-Path Env:PORT
$previousPort = $null
if ($hadPreviousPort) { $previousPort = $env:PORT }
try {
    if (-not (Test-Path $backend)) {
        throw "backend directory not found at $backend"
    }

    Push-Location $backend
    $pushed = $true

    $env:PORT = "$port"
    $startedAt = Get-Date
    $server = Start-Process -FilePath "uv" `
        -ArgumentList @("run", "python", "dev.py") `
        -WorkingDirectory $backend `
        -PassThru -NoNewWindow -RedirectStandardOutput $stdout -RedirectStandardError $stderr

    $health = $null
    $deadline = (Get-Date).AddSeconds(210)
    while ((Get-Date) -lt $deadline) {
        if ($server.HasExited) {
            throw "backend exited with code $($server.ExitCode); see $stderr"
        }
        try {
            $health = Invoke-RestMethod -Uri "$base/api/v1/health" -TimeoutSec 4
            if ($health.ready -eq $true) { break }
        } catch {
            $health = $null
        }
        Start-Sleep -Seconds 1
    }
    if ($null -eq $health -or $health.ready -ne $true) {
        throw "health check at $base/api/v1/health never became ready (ready=true) within 210s; see $stderr"
    }

    $elapsedSeconds = [int][Math]::Round(((Get-Date) - $startedAt).TotalSeconds)

    if ($health.browser_available -ne $true) {
        throw "browser never came up (browser_available=$($health.browser_available)): $($health.browser_error). Hint: start the backend with 'uv run python dev.py' instead of plain 'uv run fastapi dev'; see $stderr"
    }

    try {
        $rootResponse = Invoke-WebRequest -Uri "$base/health" -TimeoutSec 10 -UseBasicParsing
    } catch {
        throw "root health alias GET $base/health did not return 200: $($_.Exception.Message); see $stderr"
    }
    if ($rootResponse.StatusCode -ne 200) {
        throw "root health alias GET $base/health returned status $($rootResponse.StatusCode), expected 200; see $stderr"
    }
    $rootHealth = $rootResponse.Content | ConvertFrom-Json
    if ($rootHealth.ready -ne $health.ready -or $rootHealth.browser_available -ne $health.browser_available) {
        throw "root health alias GET $base/health returned ready=$($rootHealth.ready) browser_available=$($rootHealth.browser_available), expected ready=$($health.ready) browser_available=$($health.browser_available)"
    }

    Write-Host "Backend ready on $base in $($elapsedSeconds)s (browser_available=$($health.browser_available))"

    $response = Invoke-RestMethod -Uri "$base/api/v1/search?q=milk&pincode=201303" -TimeoutSec 120

    $rows = foreach ($result in $response.results) {
        $cheapest = $result.offers | Sort-Object price | Select-Object -First 1
        $title = if ($cheapest) { $cheapest.title } else { $result.error }
        if ($title -and $title.Length -gt 40) { $title = $title.Substring(0, 37) + "..." }
        [pscustomobject]@{
            Platform        = $result.display_name
            Offers          = $result.offers.Count
            Cheapest        = if ($cheapest) { "{0:N2}" -f $cheapest.price } else { "-" }
            "Cheapest item" = if ($title) { $title } else { "-" }
            "Latency ms"    = $result.latency_ms
        }
    }

    Write-Host ""
    Write-Host "Search '$($response.corrected_query)' near Noida 201303"
    $rows | Format-Table -AutoSize | Out-String | Write-Host

    if ($response.cheapest) {
        Write-Host ("Overall cheapest: {0} - {1:N2} on {2}" -f $response.cheapest.title, $response.cheapest.price, $response.cheapest.platform)
    } else {
        Write-Host "Overall cheapest: none (no priced offers returned)"
    }
} finally {
    if ($server) {
        & taskkill /PID $server.Id /T /F 2>$null | Out-Null
        Stop-Process -Id $server.Id -Force -ErrorAction SilentlyContinue
    }
    if ($pushed) { Pop-Location }
    if ($hadPreviousPort) {
        $env:PORT = $previousPort
    } else {
        Remove-Item Env:PORT -ErrorAction SilentlyContinue
    }
}
