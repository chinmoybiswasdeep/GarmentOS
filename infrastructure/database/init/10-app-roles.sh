#!/bin/sh
# Runs once, when the PostgreSQL container first creates its data folder.
# Each application gets a login role without superuser rights and a database that only it may open.
set -eu
for app in textileflow visionqc factorytrack; do
  var=$(echo "$app" | tr '[:lower:]' '[:upper:]')_DB_PASSWORD
  password=$(printenv "$var")
  psql -v ON_ERROR_STOP=1 --username postgres --dbname postgres \
    -v app="$app" -v password="$password" <<'SQL'
CREATE ROLE :"app" LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'password';
CREATE DATABASE :"app" OWNER :"app";
REVOKE ALL ON DATABASE :"app" FROM PUBLIC;
SQL
  # pgvector needs a superuser to install; TextileFlow's role then uses it for document search.
  if [ "$app" = textileflow ]; then
    psql -v ON_ERROR_STOP=1 --username postgres --dbname "$app" -c 'CREATE EXTENSION IF NOT EXISTS vector'
  fi
done
