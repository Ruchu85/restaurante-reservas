# Ping diario a Supabase mientras el cron de Vercel (/api/keepalive) esté caído.
$root = Split-Path $PSScriptRoot -Parent
$env_ = @{}
Get-Content "$root\.env.local" | ForEach-Object { if ($_ -match '^([A-Z_]+)=(.*)$') { $env_[$matches[1]] = $matches[2].Trim('"') } }
$url = $env_['NEXT_PUBLIC_SUPABASE_URL'] + '/rest/v1/restaurants?select=id&limit=1'
$h = @{ apikey = $env_['NEXT_PUBLIC_SUPABASE_ANON_KEY']; Authorization = 'Bearer ' + $env_['NEXT_PUBLIC_SUPABASE_ANON_KEY'] }
try { Invoke-RestMethod -Uri $url -Headers $h -TimeoutSec 30 | Out-Null; $r = 'ok' } catch { $r = 'ERROR ' + $_.Exception.Message }
Add-Content "$root\scripts\supabase-keepalive.log" ("{0} {1}" -f (Get-Date -Format s), $r)
