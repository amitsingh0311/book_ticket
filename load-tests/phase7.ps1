param(
  [ValidateSet("phase7bench","phase7tuned")] [string]$Project = "phase7bench",
  [ValidateSet("single","race","browse","map","pay","confirm","soak","busy100","busy250","busy500","busy750","busy1000")] [string[]]$Modes = @("browse","map","single","race","pay","soak"),
  [switch]$Supplement
)
$ErrorActionPreference = "Stop"
$folder = Join-Path $env:TEMP ([guid]::NewGuid().ToString())
New-Item -ItemType Directory -Path $folder | Out-Null
$fixture = if ($Supplement) { "extra" } else { "phase7" }
$failed = @()
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
try {
    docker cp "${Project}-api-1:/tmp/$fixture.json" "$folder/phase7.json"
    if ($LASTEXITCODE) { throw "Seed the isolated stack first" }
    Copy-Item load-tests/phase7.js "$folder/test.js"
    foreach ($mode in $Modes) {
        $result = docker run --rm --name "$Project-load" --network "${Project}_default" -v "${folder}:/tmp:ro" -e "MODE=$mode" -e "RUN_ID=$([guid]::NewGuid())" grafana/k6:1.4.2 run --quiet --no-usage-report --log-output=none /tmp/test.js
        $code = $LASTEXITCODE
        if ($code -notin @(0,99) -or !$result) { throw "k6 failed for $mode ($code)" }
        $result | Set-Content -Encoding ascii "load-tests/$Project-$stamp-$fixture-$mode.json"
        $result
        if ($code -eq 99) { $failed += $mode }
    }
} finally {
    Remove-Item -LiteralPath "$folder/phase7.json","$folder/test.js" -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $folder
}
if ($failed) { throw "Threshold failures for $failed" }
