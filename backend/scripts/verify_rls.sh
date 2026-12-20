#!/usr/bin/env bash
# Applies the schema and all migrations to a THROWAWAY local PostgreSQL cluster and checks the access rules.
# Needs PostgreSQL server binaries. Run as a normal user (or as root, which switches to the "postgres" user).
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
bin="$(dirname "$(ls /usr/lib/postgresql/*/bin/pg_ctl | tail -1)")"
work="$(mktemp -d)"; chmod 755 "$work"
cp "$here"/schema_reconstructed.sql "$here"/migration_*.sql "$here"/rls_checks*.sql "$work"/
chmod 644 "$work"/*.sql
run() { if [ "$(id -u)" = 0 ]; then su postgres -c "$*"; else bash -c "$*"; fi; }
[ "$(id -u)" = 0 ] && chown postgres "$work"
trap 'run "$bin/pg_ctl -D $work/db stop -m immediate" >/dev/null 2>&1 || true; rm -rf "$work"' EXIT
run "$bin/initdb -D $work/db -A trust" >/dev/null
run "$bin/pg_ctl -D $work/db -o \"-k $work -c listen_addresses=''\" -l $work/log start" >/dev/null
for f in rls_checks_setup schema_reconstructed migration_symptom_assessments_chat_messages migration_phase2_privacy \
         migration_phase2_persistence migration_phase2_notifications \
         migration_phase7_history migration_phase8_caregivers migration_phase9_access_hardening migration_phase10_performance rls_checks rls_checks_caregivers migration_phase12_server_controlled_results rls_checks_server_controlled; do
  if [ "$f" = rls_checks_setup ]; then
    printf '%s\n' "create role authenticated nologin; create role anon nologin; create role service_role nologin bypassrls; create schema auth;" \
      "create table auth.users(id uuid primary key);" \
      "create function auth.uid() returns uuid language sql stable as \$\$ select nullif(current_setting('test.uid', true), '')::uuid \$\$;" \
      "create function auth.jwt() returns jsonb language sql stable as \$\$ select jsonb_build_object('email', current_setting('test.email', true)) \$\$;" \
      "grant usage on schema auth, public to authenticated, anon, service_role;" \
      "alter default privileges in schema public grant all on tables to authenticated, anon, service_role;" > "$work/$f.sql"
    chmod 644 "$work/$f.sql"
  fi
  run "psql -q -h $work -d postgres -v ON_ERROR_STOP=1 -f $work/$f.sql"
done
echo "RLS CHECKS PASSED"
