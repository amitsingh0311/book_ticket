param([ValidateSet("phase7bench","phase8lab","phase9lab","adminlab")] [string]$Project="phase7bench",
      [Parameter(Position=0)] [ValidateSet("Check","Start","Supplement","Stop")] [string]$Action="Start")
$ErrorActionPreference = "Stop"
# Keep local data, secrets and published ports out of this benchmark.
$spec = (Get-Content docker-compose.local.yml -Raw) -replace '(?m)^    container_name: .*$','' -replace '(?m)^    ports:\r?\n(?:      - .*\r?\n)+',''
$spec = $spec -replace '(?m)^      RAZORPAY_.*$', '' -replace '(?m)^      PAYMENT_PROVIDER: .*$', '      PAYMENT_PROVIDER: SIMULATED'
$spec = $spec -replace '\$\{[A-Z_]+:-([^}]+)\}', '$1'
if ($Project -eq "adminlab") {
    $spec = $spec -replace '(?m)^  api:\r?$',"  api:`n    ports: ['127.0.0.1:15150:5000']"
}
function Invoke-BenchmarkCompose {
    $spec | docker compose -p $Project -f - @args
    if ($LASTEXITCODE) { throw "Compose failed" }
}
if ($Action -eq "Check") {
    Invoke-BenchmarkCompose config --quiet
    return
}
if ($Action -eq "Stop") {
    Invoke-BenchmarkCompose down --volumes
    return
}
if ($Action -eq "Start") {
    # Migrate before the workers start polling the outbox and payment tables.
    Invoke-BenchmarkCompose up -d --wait postgres
    Invoke-BenchmarkCompose run --build --rm --no-deps -T api alembic upgrade head
    Invoke-BenchmarkCompose up -d --build --wait
}
if ($Project -eq "adminlab") {
    if (!$env:ADMINLAB_PASSWORD) { throw "Set ADMINLAB_PASSWORD to a disposable test value" }
    Get-Content load-tests/admin_fixture.py -Raw | docker exec -i -e ADMINLAB_FIXTURE=yes -e ADMINLAB_PASSWORD adminlab-api-1 python -
    if ($LASTEXITCODE) { throw "Admin fixture failed" }
    return
}
$supplement = if ($Action -eq "Supplement") { "yes" } else { "no" }
Get-Content load-tests/phase7_seed.py -Raw | docker exec -i -e PHASE7_EMPTY_DB=yes -e PHASE7_SUPPLEMENT=$supplement "${Project}-api-1" python -
if ($LASTEXITCODE) { throw "Failed to prepare benchmark" }
