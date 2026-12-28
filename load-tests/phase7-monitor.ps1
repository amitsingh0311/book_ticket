$end=(Get-Date).AddMinutes(17)
while ((Get-Date) -lt $end) {
  $stamp=(Get-Date).ToString('o')
  $db=docker exec phase7bench-postgres-1 psql -U ticket_app -d ticket_booking -Atc "select count(*) from pg_stat_activity where datname=current_database()"
  $rows=docker stats --no-stream --format '{{.Name}},{{.CPUPerc}},{{.MemUsage}}' | Where-Object { $_ -like 'phase7bench-*' }
  foreach ($row in $rows) { "$stamp,$db,$row" | Add-Content -Encoding ascii load-tests/phase7bench-samples.csv }
  Start-Sleep -Seconds 10
  if (!(docker ps -q --filter name=phase7bench-postgres-1)) {break}
}
