#!/usr/bin/env bash
# Serve agencies' own addresses (white label, docs/AGENCY_MODEL.md 6.4) on a server where Apache owns ports 80/443.
#
#   sudo bash infrastructure/scripts/agency-domain.sh cron     # once: run "sync" every 5 minutes from now on
#   sudo bash infrastructure/scripts/agency-domain.sh sync     # set up every verified address, take down the rest
#   sudo bash infrastructure/scripts/agency-domain.sh add crm.agency.com
#   sudo bash infrastructure/scripts/agency-domain.sh remove crm.agency.com
#   sudo bash infrastructure/scripts/agency-domain.sh list
#
# "sync" asks Lead Orbit (python -m app.cli agency-domains, inside the backend container) which addresses agencies
# have verified. For each new one it writes an Apache site that sends the address to the app container, like
# leadorbit.si's, gets its certificate with certbot and tells Lead Orbit, so the agency sees "Live". Addresses
# that are no longer verified (removed, DNS gone, suspended) are taken down. Every file it writes is named
# agency-<domain>*.conf; nothing else on the server changes. After a failed certificate a domain waits an hour
# before the next try, which keeps within Let's Encrypt's limits.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
APP="http://127.0.0.1:8090"
SITES=/etc/apache2/sites-available
STATE=/var/lib/leadorbit-agency-domains
CRON=/etc/cron.d/leadorbit-agency-domains
LOG=/var/log/leadorbit-agency-domains.log
ACTION="${1:-}"
DOMAIN="$(printf '%s' "${2:-}" | tr '[:upper:]' '[:lower:]' | sed 's/\.$//')"

die() { echo "Error: $*" >&2; exit 1; }
say() { echo "$(date '+%F %T') $*"; }

[ "$(id -u)" = 0 ] || die "run with sudo"

valid() {
  [[ "$1" =~ ^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{1,62}$ ]] || return 1
  case "$1" in leadorbit.si|*.leadorbit.si|vashynova.tech|*.vashynova.tech) return 1 ;; esac
}

need_domain() {
  [ -n "$DOMAIN" ] || die "give the domain, e.g. crm.agency.com"
  valid "$DOMAIN" || die "'$DOMAIN' is not an agency's domain"
}

# Lead Orbit's command line, inside the running backend container.
lo() {
  docker compose -f "$REPO/docker-compose.prod.yml" --env-file "$REPO/.env.production" \
    exec -T backend python -m app.cli agency-domains "$@"
}

configured() { ls "$SITES" | sed -n 's/^agency-\(.*\)\.conf$/\1/p' | grep -v -- '-le-ssl$' || true; }

verified() {
  [ "$(curl -s -o /dev/null -w '%{http_code}' "$APP/api/v1/public/domains/allowed?domain=$1" || true)" = 200 ]
}

# Write the Apache site and get the certificate. Returns non-zero (and leaves nothing enabled) on failure.
setup() {
  local d="$1" conf="$SITES/agency-$1.conf"
  if [ ! -f "$conf" ]; then
    cat > "$conf" <<EOF
# Agency white-label address, written by infrastructure/scripts/agency-domain.sh. Remove with that script.
<VirtualHost *:80>
    ServerName $d

    ProxyPreserveHost On
    ProxyRequests Off
    ProxyTimeout 3600
    RequestHeader set X-Forwarded-Proto expr=%{REQUEST_SCHEME}

    # Let certbot answer its HTTP challenge; send everything else to the app container.
    ProxyPass        /.well-known/acme-challenge/ !
    ProxyPass        / $APP/ upgrade=websocket
    ProxyPassReverse / $APP/

    ErrorLog \${APACHE_LOG_DIR}/agency-$d.error.log
    CustomLog \${APACHE_LOG_DIR}/agency-$d.access.log combined
</VirtualHost>
EOF
  fi
  a2ensite -q "agency-$d" >/dev/null
  if ! apache2ctl configtest >/dev/null 2>&1; then
    teardown "$d"
    echo "Apache rejected the site for $d; nothing was changed" >&2
    return 1
  fi
  systemctl reload apache2
  # certbot copies the site to agency-<domain>-le-ssl.conf with the certificate and redirects http to https.
  if ! certbot --apache -d "$d" --redirect --non-interactive --keep-until-expiring >/dev/null 2>&1; then
    teardown "$d"
    echo "certbot couldn't get a certificate for $d (does it point here? dig +short $d)" >&2
    return 1
  fi
  systemctl reload apache2
}

teardown() {
  local d="$1"
  a2dissite -q "agency-$d-le-ssl" >/dev/null 2>&1 || true
  a2dissite -q "agency-$d" >/dev/null 2>&1 || true
  rm -f "$SITES/agency-$d.conf" "$SITES/agency-$d-le-ssl.conf"
  apache2ctl configtest >/dev/null 2>&1 && systemctl reload apache2
}

case "$ACTION" in
  add)
    need_domain
    verified "$DOMAIN" || die "Lead Orbit doesn't list $DOMAIN as a verified agency domain. The agency adds it under Brand & domain and sets its DNS records; wait until it shows Verified."
    setup "$DOMAIN" || exit 1
    lo served "$DOMAIN" >/dev/null || true
    rm -f "$STATE/failed-$DOMAIN"
    echo "Done: https://$DOMAIN now serves Lead Orbit with the agency's brand."
    ;;

  remove)
    need_domain
    teardown "$DOMAIN"
    certbot delete --cert-name "$DOMAIN" --non-interactive >/dev/null 2>&1 || true
    lo unserved "$DOMAIN" >/dev/null 2>&1 || true
    echo "Removed $DOMAIN."
    ;;

  sync)
    mkdir -p "$STATE"
    exec 9>"$STATE/lock"
    flock -n 9 || exit 0  # the previous run is still busy
    want="$(lo)" || die "couldn't ask Lead Orbit for the verified domains (is the backend container running?)"
    have="$(configured)"
    live=()
    for d in $want; do
      valid "$d" || continue
      if grep -qx -- "$d" <<<"$have"; then live+=("$d"); continue; fi
      if [ -f "$STATE/failed-$d" ] && [ $(( $(date +%s) - $(stat -c %Y "$STATE/failed-$d") )) -lt 3600 ]; then
        continue
      fi
      if setup "$d"; then
        say "added $d"
        rm -f "$STATE/failed-$d"
        live+=("$d")
      else
        say "couldn't add $d yet; next try in an hour"
        touch "$STATE/failed-$d"
      fi
    done
    gone=()
    for d in $have; do
      grep -qx -- "$d" <<<"$want" && continue
      teardown "$d"
      certbot delete --cert-name "$d" --non-interactive >/dev/null 2>&1 || true
      say "removed $d (no longer verified)"
      gone+=("$d")
    done
    if [ "${#live[@]}" -gt 0 ]; then lo served "${live[@]}" >/dev/null || true; fi
    if [ "${#gone[@]}" -gt 0 ]; then lo unserved "${gone[@]}" >/dev/null 2>&1 || true; fi
    ;;

  cron)
    cat > "$CRON" <<EOF
# Lead Orbit: set up agencies' verified addresses in Apache (infrastructure/scripts/agency-domain.sh).
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
*/5 * * * * root /bin/bash $REPO/infrastructure/scripts/agency-domain.sh sync >> $LOG 2>&1
EOF
    chmod 644 "$CRON"
    echo "Every 5 minutes from now on. Log: $LOG. Running a first sync now..."
    bash "$0" sync
    echo "Done."
    ;;

  list)
    configured | grep . || echo "(none)"
    ;;

  *)
    sed -n '2,15p' "$0"
    exit 1
    ;;
esac
