param(
    [Parameter(Mandatory=$true)][ValidateSet('user','product','inventory','cart','order','payment')][string]$Service,
    [string]$JavaHome = 'D:/JDK/JDK21',
    [string]$JavaAgent
)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path $PSScriptRoot -Parent
$jarPath = Join-Path $projectRoot "$Service-service/target/$Service-service-0.1.0-SNAPSHOT.jar"
$javaPath = Join-Path $JavaHome 'bin/java.exe'
if (!(Test-Path -LiteralPath $jarPath) -or !(Test-Path -LiteralPath $javaPath)) { throw 'Build the project with JDK21 and check JavaHome first.' }
$jvmOptions = @('-Duser.timezone=UTC')
if ($JavaAgent) {
    $agentPath = (Resolve-Path -LiteralPath $JavaAgent -ErrorAction Stop).Path
    $jvmOptions += @("-javaagent:$agentPath", "-Dotel.service.name=$Service-service",
        '-Dotel.traces.exporter=otlp', '-Dotel.exporter.otlp.traces.endpoint=http://127.0.0.1:4318/v1/traces',
        '-Dotel.exporter.otlp.traces.protocol=http/protobuf', '-Dotel.propagators=tracecontext',
        '-Dotel.metrics.exporter=none', '-Dotel.logs.exporter=none')
}
$configuration = @{}
foreach ($line in Get-Content -LiteralPath (Join-Path $projectRoot '.env')) {
    if ($line -match '^([A-Z][A-Z0-9_]*)=(.*)$') { $configuration[$Matches[1]] = $Matches[2].Trim().Trim('"').Trim("'") }
}
$selected = @('JWT_PUBLIC_KEY_PATH','JWT_KID','ORDER_SERVICE_TOKEN')
if ($Service -eq 'user') { $selected += @('JWT_PRIVATE_KEY_PATH','ADMIN_USERNAME','ADMIN_PASSWORD','SPRING_PROFILES_ACTIVE','LOCAL_DEMO_PASSWORDS_ENABLED') }
if ($Service -eq 'product') { $selected += @('CART_SERVICE_TOKEN','INVENTORY_SERVICE_TOKEN') }
if ($Service -in @('cart','inventory')) { $selected += @('PRODUCT_BASE_URL',($Service.ToUpper() + '_SERVICE_TOKEN')) }
if ($Service -eq 'order') { $selected += @('USER_BASE_URL','PRODUCT_BASE_URL','INVENTORY_BASE_URL','CART_BASE_URL','PAYMENT_BASE_URL','ORDER_FAIL_AFTER_RESERVE_ONCE') }
if ($Service -eq 'payment') { $selected += @('PAYMENT_SIMULATION_OUTCOME','PAYMENT_SIMULATION_DELAY_SECONDS') }
if ($Service -in @('order','payment')) { $selected += @('SPRING_PROFILES_ACTIVE') }
$selected += @($configuration.Keys | Where-Object { $_ -like ($Service.ToUpper() + '_DB_*') -or $_ -like ($Service.ToUpper() + '_MIGRATION_*') })
$previous = @{}
try {
    foreach ($name in ($selected + @('PORT','BIND_ADDRESS'))) { $previous[$name] = [Environment]::GetEnvironmentVariable($name,'Process') }
    foreach ($name in $selected) { if ($configuration.ContainsKey($name)) { [Environment]::SetEnvironmentVariable($name,$configuration[$name],'Process') } }
    [Environment]::SetEnvironmentVariable('BIND_ADDRESS','127.0.0.1','Process')
    $ports = @{user='8081'; product='8082'; inventory='8083'; cart='8084'; order='8085'; payment='8086'}
    [Environment]::SetEnvironmentVariable('PORT',$ports[$Service],'Process')
    & $javaPath @jvmOptions '-jar' $jarPath
    $taskResult = $LASTEXITCODE
} finally {
    foreach ($name in $previous.Keys) { [Environment]::SetEnvironmentVariable($name,$previous[$name],'Process') }
}
exit $taskResult
