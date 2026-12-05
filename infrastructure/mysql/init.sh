#!/usr/bin/env bash
# The official MySQL entrypoint invokes this only on an empty data volume.
(
  set -euo pipefail
  export MYSQL_PWD="${MYSQL_ROOT_PASSWORD:?}"
  for svc in user product inventory cart order payment; do
    app_key="${svc^^}_DB_PASSWORD"
    migrate_key="${svc^^}_MIGRATION_PASSWORD"
    app_password="${!app_key:?}"
    migrate_password="${!migrate_key:?}"
    # provision.py uses random hex. Reject anything unsafe for SQL interpolation.
    [[ "$app_password" =~ ^[a-f0-9]{64}$ && "$migrate_password" =~ ^[a-f0-9]{64}$ ]]
    mysql --protocol=socket -uroot <<SQL
CREATE DATABASE ms_${svc} CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_as_cs;
CREATE USER '${svc}_app'@'%' IDENTIFIED BY '${app_password}';
CREATE USER '${svc}_migrate'@'%' IDENTIFIED BY '${migrate_password}';
GRANT SELECT, INSERT, UPDATE, DELETE ON ms_${svc}.* TO '${svc}_app'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, ALTER, DROP, INDEX, REFERENCES ON ms_${svc}.* TO '${svc}_migrate'@'%';
SQL
  done
)
