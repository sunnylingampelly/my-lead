#!/bin/bash
# Nightly backups for the Lead Orbit Docker stack. Runs in the `backup` service (the MySQL image, so mysqldump
# matches the server version). Every minute it checks whether today's backup is due (BACKUP_AT, UTC HHMM; default
# 2100 = 02:30 IST) or was requested from the admin area (a `run-now` file), then writes into /backups:
#   signalcraft_YYYYmmdd_HHMM.sql.gz        the database (consistent snapshot, --single-transaction)
#   signalcraft_files_YYYYmmdd_HHMM.tar.gz  uploaded files from the backend volume (if mounted at /data)
#   last-run.json                           {"ok": true|false, "at": ..., "error": ...}
#   last-verify.json                        the newest restore test (see below)
# Files appear only when complete (written as .partial, then renamed). The worker copies them to S3 and alerts.
# Local copies older than BACKUP_KEEP_LOCAL_DAYS (default 7) are deleted. Run one now by hand:
#   docker compose -f docker-compose.prod.yml --env-file .env.production exec backup /backup.sh once
#
# Restore test: every BACKUP_VERIFY_DAYS days (default 7; 0 = never), after that night's backup, or when asked from
# the admin area (a `verify-now` file), the newest backup is restored into a separate, temporary MySQL server
# started inside this container (no network, its own data folder under /tmp, deleted afterwards). The production
# database is never written to. It checks the file unpacks, every statement loads, the schema version and core
# tables are there, and the matching uploaded-files archive is readable. Run one by hand:
#   docker compose -f docker-compose.prod.yml --env-file .env.production exec backup /backup.sh verify [FILE]
set -uo pipefail

DIR=/backups
AT="${BACKUP_AT:-2100}"
KEEP="${BACKUP_KEEP_LOCAL_DAYS:-7}"
VERIFY_DAYS="${BACKUP_VERIFY_DAYS:-7}"
mkdir -p "$DIR"
chmod 0777 "$DIR"  # the worker (another user) reads, uploads and may request runs

status() {  # ok error_text
  local err="${2//\"/\'}"
  printf '{"ok": %s, "at": "%s", "error": "%s"}\n' "$1" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "${err:0:400}" \
    > "$DIR/last-run.json.partial" && mv -f "$DIR/last-run.json.partial" "$DIR/last-run.json"
  chmod 0644 "$DIR/last-run.json"
}

run() {
  local stamp out log
  stamp=$(date -u +%Y%m%d_%H%M)
  out="$DIR/signalcraft_${stamp}.sql.gz"
  log=$(mktemp)
  echo "$(date -u) backup starting: $out"
  if MYSQL_PWD="$MYSQL_ROOT_PASSWORD" mysqldump -h "${MYSQL_HOST:-mysql}" -u root --single-transaction --quick \
      --routines --triggers --events --hex-blob --default-character-set=utf8mb4 --no-tablespaces \
      "$MYSQL_DATABASE" 2>"$log" | gzip -6 > "$out.partial" && [ -s "$out.partial" ]; then
    mv -f "$out.partial" "$out"
    chmod 0644 "$out"
  else
    rm -f "$out.partial"
    status false "mysqldump failed: $(tr '\n' ' ' < "$log" | head -c 300)"
    echo "$(date -u) backup FAILED: $(cat "$log")"
    rm -f "$log"
    return 1
  fi
  rm -f "$log"
  if [ -d /data/storage ] && command -v tar >/dev/null 2>&1; then
    if tar czf "$DIR/signalcraft_files_${stamp}.tar.gz.partial" -C /data storage 2>/dev/null; then
      mv -f "$DIR/signalcraft_files_${stamp}.tar.gz.partial" "$DIR/signalcraft_files_${stamp}.tar.gz"
      chmod 0644 "$DIR/signalcraft_files_${stamp}.tar.gz"
    else
      rm -f "$DIR/signalcraft_files_${stamp}.tar.gz.partial"
      echo "$(date -u) files backup failed (database backup is fine)"
    fi
  fi
  find "$DIR" -maxdepth 1 -name 'signalcraft_*' -mtime "+$KEEP" -delete
  status true ""
  echo "$(date -u) backup done: $(du -h "$out" | cut -f1)"
}

newest_db() {
  ls -1 "$DIR"/signalcraft_[0-9]*.sql.gz 2>/dev/null | sort | tail -1
}

vstatus() {  # ok file seconds tables version roles organizations users files_checked error
  local err="${10//\"/\'}"
  printf '{"ok": %s, "at": "%s", "file": "%s", "seconds": %s, "tables": %s, "schema_version": "%s", "roles": %s, "organizations": %s, "users": %s, "files_checked": %s, "error": "%s"}\n' \
    "$1" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$(basename "${2:-}")" "${3:-0}" "${4:-0}" "${5:-}" "${6:-0}" "${7:-0}" "${8:-0}" \
    "${9:-false}" "${err:0:400}" > "$DIR/last-verify.json.partial" && mv -f "$DIR/last-verify.json.partial" "$DIR/last-verify.json"
  chmod 0644 "$DIR/last-verify.json"
}

# Restore a backup into a throwaway MySQL server and check it. Never touches the production database.
verify() {
  local file="${1:-}" start work sock tables version roles orgs users files_ok=false farch err=""
  [ -n "$file" ] || file=$(newest_db)
  [ -n "$file" ] && [ "${file#/}" = "$file" ] && [ -f "$DIR/$file" ] && file="$DIR/$file"
  start=$(date +%s)
  if [ -z "$file" ] || [ ! -f "$file" ]; then
    vstatus false "$file" 0 0 "" 0 0 0 false "no database backup to test"
    echo "$(date -u) restore test FAILED: no database backup found"
    return 1
  fi
  echo "$(date -u) restore test starting: $file"
  work=$(mktemp -d /tmp/restore-check.XXXXXX)
  sock="$work/mysqld.sock"
  mkdir -p "$work/data" && chown -R mysql:mysql "$work"
  local mysqld_pid=""
  cleanup() {
    if [ -n "$mysqld_pid" ]; then
      mysqladmin --socket="$sock" -u root shutdown >/dev/null 2>&1 || kill "$mysqld_pid" 2>/dev/null
      wait "$mysqld_pid" 2>/dev/null
    fi
    rm -rf "$work"
  }
  q() { mysql --socket="$sock" -u root -N -B restore_check -e "$1" 2>>"$work/err.txt"; }

  if ! gzip -t "$file" 2>"$work/err.txt"; then
    err="the backup file is damaged (gzip check failed)"
  elif ! mysqld --no-defaults --initialize-insecure --user=mysql --datadir="$work/data" \
      --log-error="$work/init.log" >/dev/null 2>&1; then
    err="could not create the temporary MySQL server: $(tail -c 200 "$work/init.log" 2>/dev/null)"
  else
    mysqld --no-defaults --user=mysql --datadir="$work/data" --socket="$sock" --pid-file="$work/mysqld.pid" \
      --skip-networking --mysqlx=OFF --skip-log-bin --innodb-buffer-pool-size=128M --performance-schema=OFF \
      --character-set-server=utf8mb4 --collation-server=utf8mb4_0900_ai_ci --default-time-zone=+00:00 \
      --log-error="$work/mysqld.log" >/dev/null 2>&1 &
    mysqld_pid=$!
    for _ in $(seq 1 90); do
      mysqladmin --socket="$sock" -u root ping >/dev/null 2>&1 && break
      sleep 1
    done
    if ! mysqladmin --socket="$sock" -u root ping >/dev/null 2>&1; then
      err="the temporary MySQL server did not start: $(tail -c 200 "$work/mysqld.log" 2>/dev/null)"
    elif ! mysql --socket="$sock" -u root -e "CREATE DATABASE restore_check CHARACTER SET utf8mb4" 2>"$work/err.txt"; then
      err="could not create the test database: $(head -c 200 "$work/err.txt")"
    elif ! gunzip -c "$file" | mysql --socket="$sock" -u root --default-character-set=utf8mb4 restore_check 2>"$work/err.txt"; then
      err="the backup did not load: $(head -c 300 "$work/err.txt")"
    else
      tables=$(q "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='restore_check'")
      version=$(q "SELECT version_num FROM alembic_version LIMIT 1")
      roles=$(q "SELECT COUNT(*) FROM roles")
      orgs=$(q "SELECT COUNT(*) FROM organizations")
      users=$(q "SELECT COUNT(*) FROM users")
      if [ -z "$version" ]; then
        err="the restored database has no schema version (alembic_version is missing or empty)"
      elif [ "${tables:-0}" -lt 20 ] || [ -z "$orgs" ] || [ -z "$users" ]; then
        err="the restored database is missing tables (${tables:-0} found)"
      elif [ "${roles:-0}" -lt 1 ]; then
        err="the restored database has no roles: the data looks incomplete"
      fi
    fi
  fi
  # The uploaded-files archive taken in the same run, if there is one.
  farch="$DIR/$(basename "$file" | sed 's/^signalcraft_/signalcraft_files_/; s/\.sql\.gz$/.tar.gz/')"
  if [ -z "$err" ] && [ -f "$farch" ] && command -v tar >/dev/null 2>&1; then
    if tar tzf "$farch" >/dev/null 2>&1; then files_ok=true; else err="the uploaded-files archive $(basename "$farch") is damaged"; fi
  fi
  cleanup
  local secs=$(( $(date +%s) - start ))
  if [ -n "$err" ]; then
    vstatus false "$file" "$secs" "${tables:-0}" "${version:-}" "${roles:-0}" "${orgs:-0}" "${users:-0}" "$files_ok" "$err"
    echo "$(date -u) restore test FAILED after ${secs}s: $err"
    return 1
  fi
  vstatus true "$file" "$secs" "$tables" "$version" "$roles" "$orgs" "$users" "$files_ok" ""
  echo "$(date -u) restore test passed in ${secs}s: $tables tables, schema $version, $orgs organizations, $users users, files archive checked: $files_ok"
}

verify_due() {  # a backup from today exists and the last restore test is older than VERIFY_DAYS
  [ "$((10#$VERIFY_DAYS))" -gt 0 ] || return 1
  ls "$DIR"/signalcraft_"$(date -u +%Y%m%d)"_*.sql.gz >/dev/null 2>&1 || return 1
  [ ! -f "$DIR/last-verify.json" ] || [ -n "$(find "$DIR/last-verify.json" -mmin +$(( VERIFY_DAYS * 1440 - 120 )))" ]
}

if [ "${1:-}" = "once" ]; then
  run
  exit $?
fi
if [ "${1:-}" = "verify" ]; then
  verify "${2:-}"
  exit $?
fi

echo "backup service: daily at ${AT} UTC, keeping ${KEEP} days locally, restore test every ${VERIFY_DAYS} days (0 = off)"
while true; do
  today=$(date -u +%Y%m%d)
  now=$(date -u +%H%M)
  if [ -f "$DIR/run-now" ]; then
    rm -f "$DIR/run-now"
    run
  elif [ "$((10#$now))" -ge "$((10#$AT))" ] && ! ls "$DIR"/signalcraft_"${today}"_*.sql.gz >/dev/null 2>&1; then
    run || sleep 1800  # failed: retry in 30 minutes rather than every minute
  elif [ -f "$DIR/verify-now" ]; then
    rm -f "$DIR/verify-now"
    verify
  elif verify_due; then
    verify  # writes last-verify.json either way, so a failure is not retried until asked or next due
  fi
  sleep 60
done
