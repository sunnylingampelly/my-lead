#!/bin/bash
# Nightly backups for the Lead Orbit Docker stack. Runs in the `backup` service (the MySQL image, so mysqldump
# matches the server version). Every minute it checks whether today's backup is due (BACKUP_AT, UTC HHMM; default
# 2100 = 02:30 IST) or was requested from the admin area (a `run-now` file), then writes into /backups:
#   signalcraft_YYYYmmdd_HHMM.sql.gz        the database (consistent snapshot, --single-transaction)
#   signalcraft_files_YYYYmmdd_HHMM.tar.gz  uploaded files from the backend volume (if mounted at /data)
#   last-run.json                           {"ok": true|false, "at": ..., "error": ...}
# Files appear only when complete (written as .partial, then renamed). The worker copies them to S3 and alerts.
# Local copies older than BACKUP_KEEP_LOCAL_DAYS (default 7) are deleted. Run one now by hand:
#   docker compose -f docker-compose.prod.yml --env-file .env.production exec backup /backup.sh once
set -uo pipefail

DIR=/backups
AT="${BACKUP_AT:-2100}"
KEEP="${BACKUP_KEEP_LOCAL_DAYS:-7}"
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

if [ "${1:-}" = "once" ]; then
  run
  exit $?
fi

echo "backup service: daily at ${AT} UTC, keeping ${KEEP} days locally"
while true; do
  today=$(date -u +%Y%m%d)
  now=$(date -u +%H%M)
  if [ -f "$DIR/run-now" ]; then
    rm -f "$DIR/run-now"
    run
  elif [ "$((10#$now))" -ge "$((10#$AT))" ] && ! ls "$DIR"/signalcraft_"${today}"_*.sql.gz >/dev/null 2>&1; then
    run || sleep 1800  # failed: retry in 30 minutes rather than every minute
  fi
  sleep 60
done
