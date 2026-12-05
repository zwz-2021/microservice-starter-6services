param(
    [Parameter(Mandatory=$true)][string]$MysqlExe,
    [string]$ServerHost = '127.0.0.1',
    [int]$Port = 3306,
    [string]$BootstrapUser = 'root'
)
$ErrorActionPreference = 'Stop'
# Set MYSQL_PWD externally; never pass passwords as command args. Fresh schemas only.
$statements = [System.Collections.Generic.List[string]]::new()
foreach ($service in @('user','product')) {
    $statements.Add("CREATE DATABASE ms_$service CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_as_cs;")
    foreach ($role in @('app','migrate')) {
        $account = "${service}_${role}"
        $variable = if ($role -eq 'app') { "$($service.ToUpper())_DB_PASSWORD" } else { "$($service.ToUpper())_MIGRATION_PASSWORD" }
        $secret = [Environment]::GetEnvironmentVariable($variable)
        if ($secret -notmatch '^[A-Za-z0-9_-]{32,128}$' -or $secret -match '^REPLACE_') { throw "$variable must be a random 32-128 character base64url/hex secret" }
        $grants = if ($role -eq 'app') { 'SELECT,INSERT,UPDATE,DELETE' } else { 'SELECT,INSERT,UPDATE,DELETE,CREATE,ALTER,DROP,INDEX,REFERENCES' }
        $statements.Add("CREATE USER '$account'@'127.0.0.1' IDENTIFIED BY '$secret';")
        $statements.Add("GRANT $grants ON ms_$service.* TO '$account'@'127.0.0.1';")
    }
}
# MySQL DDL is not atomic: retain partial state on failure for manual inspection.
$statements -join "`n" | & $MysqlExe '--protocol=TCP' "--host=$ServerHost" "--port=$Port" "--user=$BootstrapUser"
if ($LASTEXITCODE -ne 0) { throw 'Bootstrap failed; inspect partial state before retrying. No reset performed.' }
Write-Output 'Created only ms_user/ms_product and four separate accounts.'
