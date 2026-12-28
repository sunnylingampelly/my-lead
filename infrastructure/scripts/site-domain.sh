#!/usr/bin/env bash
# Serve websites built in Lead Orbit on a server where Apache owns ports 80/443.
#
#   sudo bash infrastructure/scripts/site-domain.sh wildcard   # once: <name>.leadorbit.si for every website
#   sudo bash infrastructure/scripts/site-domain.sh cron       # once: run "sync" every 5 minutes from now on
#   sudo bash infrastructure/scripts/site-domain.sh sync       # set up every connected domain, take down the rest
#   sudo bash infrastructure/scripts/site-domain.sh list
#
# Every website answers at <name>.leadorbit.si through ONE Apache site (leadorbit-sites-wildcard.conf) with a
# wildcard certificate. A wildcard certificate needs a DNS challenge, so get it once before running "wildcard":
#   certbot certonly --manual --preferred-challenges dns -d '*.leadorbit.si' --cert-name leadorbit-sites
# (or a certbot DNS plugin for your DNS provider, so it renews by itself), and add the DNS records
#   *.leadorbit.si  A  <this server>      sites.leadorbit.si  A  <this server>
#
# "sync" asks Lead Orbit (python -m app.cli site-domains, inside the backend container) which domains are connected
# to published websites. For each new one it writes an Apache site that sends the domain (and www.) to Lead Orbit,
# gets the certificate with certbot and tells Lead Orbit, so the customer sees "Live". Domains no longer connected
# are taken down. Every file it writes is named site-<domain>*.conf; nothing else on the server changes. After a
# failed certificate a domain waits an hour before the next try, which keeps within Let's Encrypt's limits.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
APP="http://127.0.0.1:8090"
SERVE="$APP/api/v1/public/sites/serve/"
BASE="${SITES_BASE_DOMAIN:-leadorbit.si}"
SITES=/etc/apache2/sites-available
STATE=/var/lib/leadorbit-site-domains
CRON=/etc/cron.d/leadorbit-site-domains
LOG=/var/log/leadorbit-site-domains.log
ACTION="${1:-}"

die() { echo "Error: $*" >&2; exit 1; }
say() { echo "$(date '+%F %T') $*"; }

[ "$(id -u)" = 0 ] || die "run with sudo"

valid() {
  [[ "$1" =~ ^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{1,62}$ ]] || return 1
  case "$1" in "$BASE"|*."$BASE"|vashynova.tech|*.vashynova.tech) return 1 ;; esac
}

lo() {
  docker compose -f "$REPO/docker-compose.prod.yml" --env-file "$REPO/.env.production" \
    exec -T backend python -m app.cli site-domains "$@"
}

# The connected domain without www. (each Apache site covers both).
configured() { ls "$SITES" | sed -n 's/^site-\(.*\)\.conf$/\1/p' | grep -v -- '-le-ssl$' || true; }

proxy_block() {
  cat <<EOF
    ProxyPreserveHost On
    ProxyRequests Off
    RequestHeader set X-Forwarded-Proto expr=%{REQUEST_SCHEME}
    ProxyPass        /.well-known/acme-challenge/ !
    ProxyPass        / $SERVE
    ProxyPassReverse / $SERVE
EOF
}

setup() {
  local d="$1" conf="$SITES/site-$1.conf"
  if [ ! -f "$conf" ]; then
    {
      echo "# Website on a connected domain, written by infrastructure/scripts/site-domain.sh. Remove with that script."
      echo "<VirtualHost *:80>"
      echo "    ServerName $d"
      echo "    ServerAlias www.$d"
      proxy_block
      echo "    ErrorLog \${APACHE_LOG_DIR}/site-$d.error.log"
      echo "    CustomLog \${APACHE_LOG_DIR}/site-$d.access.log combined"
      echo "</VirtualHost>"
    } > "$conf"
  fi
  a2ensite -q "site-$d" >/dev/null
  if ! apache2ctl configtest >/dev/null 2>&1; then
    teardown "$d"
    echo "Apache rejected the site for $d; nothing was changed" >&2
    return 1
  fi
  systemctl reload apache2
  # www. is optional: some customers only point the bare domain here.
  local names=(-d "$d")
  if [ -n "$(dig +short "www.$d" 2>/dev/null)" ]; then names+=(-d "www.$d"); fi
  if ! certbot --apache "${names[@]}" --cert-name "$d" --redirect --non-interactive --keep-until-expiring \
      >/dev/null 2>&1; then
    teardown "$d"
    echo "certbot couldn't get a certificate for $d (does it point here? dig +short $d)" >&2
    return 1
  fi
  systemctl reload apache2
}

teardown() {
  local d="$1"
  a2dissite -q "site-$d-le-ssl" >/dev/null 2>&1 || true
  a2dissite -q "site-$d" >/dev/null 2>&1 || true
  rm -f "$SITES/site-$d.conf" "$SITES/site-$d-le-ssl.conf"
  apache2ctl configtest >/dev/null 2>&1 && systemctl reload apache2
}

case "$ACTION" in
  wildcard)
    cert="/etc/letsencrypt/live/leadorbit-sites"
    [ -f "$cert/fullchain.pem" ] || die "no wildcard certificate yet: see the top of this script for the certbot command"
    # "zz-" so it loads after leadorbit.si's own sites: names they list keep going to them.
    conf="$SITES/zz-leadorbit-sites-wildcard.conf"
    {
      echo "# Websites at <name>.$BASE, written by infrastructure/scripts/site-domain.sh."
      echo "<VirtualHost *:80>"
      echo "    ServerName sites.$BASE"
      echo "    ServerAlias *.$BASE"
      echo "    RewriteEngine On"
      echo "    RewriteRule ^ https://%{HTTP_HOST}%{REQUEST_URI} [R=301,L]"
      echo "</VirtualHost>"
      echo "<IfModule mod_ssl.c>"
      echo "<VirtualHost *:443>"
      echo "    ServerName sites.$BASE"
      echo "    ServerAlias *.$BASE"
      proxy_block
      echo "    SSLEngine on"
      echo "    SSLCertificateFile $cert/fullchain.pem"
      echo "    SSLCertificateKeyFile $cert/privkey.pem"
      echo "    Include /etc/letsencrypt/options-ssl-apache.conf"
      echo "    ErrorLog \${APACHE_LOG_DIR}/leadorbit-sites.error.log"
      echo "    CustomLog \${APACHE_LOG_DIR}/leadorbit-sites.access.log combined"
      echo "</VirtualHost>"
      echo "</IfModule>"
    } > "$conf"
    a2enmod -q rewrite proxy proxy_http headers ssl >/dev/null
    a2ensite -q zz-leadorbit-sites-wildcard >/dev/null
    apache2ctl configtest || { a2dissite -q zz-leadorbit-sites-wildcard; rm -f "$conf"; die "Apache rejected it; nothing changed"; }
    systemctl reload apache2
    echo "Done: every website now answers at https://<name>.$BASE"
    ;;

  sync)
    mkdir -p "$STATE"
    exec 9>"$STATE/lock"
    flock -n 9 || exit 0
    want="$(lo | sed -n 's/^www\.//p;/^www\./!p' | sort -u)" \
      || die "couldn't ask Lead Orbit for the connected domains (is the backend container running?)"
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
      say "removed $d (no longer connected)"
      gone+=("$d")
    done
    if [ "${#live[@]}" -gt 0 ]; then lo served "${live[@]}" >/dev/null || true; fi
    if [ "${#gone[@]}" -gt 0 ]; then lo unserved "${gone[@]}" >/dev/null 2>&1 || true; fi
    ;;

  cron)
    cat > "$CRON" <<EOF
# Lead Orbit: set up domains connected to websites in Apache (infrastructure/scripts/site-domain.sh).
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
*/5 * * * * root /bin/bash $REPO/infrastructure/scripts/site-domain.sh sync >> $LOG 2>&1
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
    sed -n '2,19p' "$0"
    exit 1
    ;;
esac
