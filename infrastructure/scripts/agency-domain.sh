#!/usr/bin/env bash
# Serve an agency's own address (white label, docs/AGENCY_MODEL.md 6.4) on a server where Apache owns ports 80/443.
#
#   sudo bash infrastructure/scripts/agency-domain.sh add crm.agency.com      # after Lead Orbit shows it "active"
#   sudo bash infrastructure/scripts/agency-domain.sh remove crm.agency.com
#   sudo bash infrastructure/scripts/agency-domain.sh list
#
# "add" asks Lead Orbit first: only a domain an agency added and verified over DNS is accepted. It then writes an
# Apache site that sends the address to the app container (like leadorbit.si's), gets its certificate with certbot
# and reloads Apache. Nothing else on the server changes. Every file it writes is named agency-<domain>*.conf.
set -euo pipefail

APP="http://127.0.0.1:8090"
SITES=/etc/apache2/sites-available
ACTION="${1:-}"
DOMAIN="$(printf '%s' "${2:-}" | tr '[:upper:]' '[:lower:]' | sed 's/\.$//')"

die() { echo "Error: $*" >&2; exit 1; }

[ "$(id -u)" = 0 ] || die "run with sudo"

need_domain() {
  [ -n "$DOMAIN" ] || die "give the domain, e.g. crm.agency.com"
  [[ "$DOMAIN" =~ ^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{1,62}$ ]] || die "'$DOMAIN' is not a domain name"
  case "$DOMAIN" in
    leadorbit.si|*.leadorbit.si|vashynova.tech|*.vashynova.tech) die "$DOMAIN is not an agency's domain" ;;
  esac
}

case "$ACTION" in
  add)
    need_domain
    code="$(curl -s -o /dev/null -w '%{http_code}' "$APP/api/v1/public/domains/allowed?domain=$DOMAIN" || true)"
    [ "$code" = 200 ] || die "Lead Orbit doesn't list $DOMAIN as a verified agency domain (answer: $code). The agency adds it under Brand & domain and sets its DNS records; wait until it shows Active."
    conf="$SITES/agency-$DOMAIN.conf"
    if [ ! -f "$conf" ]; then
      cat > "$conf" <<EOF
# Agency white-label address, written by infrastructure/scripts/agency-domain.sh. Remove with that script.
<VirtualHost *:80>
    ServerName $DOMAIN

    ProxyPreserveHost On
    ProxyRequests Off
    ProxyTimeout 3600
    RequestHeader set X-Forwarded-Proto expr=%{REQUEST_SCHEME}

    # Let certbot answer its HTTP challenge; send everything else to the app container.
    ProxyPass        /.well-known/acme-challenge/ !
    ProxyPass        / $APP/ upgrade=websocket
    ProxyPassReverse / $APP/

    ErrorLog \${APACHE_LOG_DIR}/agency-$DOMAIN.error.log
    CustomLog \${APACHE_LOG_DIR}/agency-$DOMAIN.access.log combined
</VirtualHost>
EOF
    fi
    a2ensite -q "agency-$DOMAIN" >/dev/null
    if ! apache2ctl configtest >/dev/null 2>&1; then
      a2dissite -q "agency-$DOMAIN" >/dev/null || true
      rm -f "$conf"
      apache2ctl configtest || true
      die "Apache rejected the new site; nothing was changed"
    fi
    systemctl reload apache2
    # certbot copies the site to agency-<domain>-le-ssl.conf with the certificate and redirects http to https.
    if ! certbot --apache -d "$DOMAIN" --redirect --non-interactive --keep-until-expiring; then
      die "certbot couldn't get a certificate. Check that $DOMAIN points at this server (dig +short $DOMAIN), then run add again."
    fi
    systemctl reload apache2
    echo "Done: https://$DOMAIN now serves Lead Orbit with the agency's brand."
    ;;

  remove)
    need_domain
    a2dissite -q "agency-$DOMAIN-le-ssl" >/dev/null 2>&1 || true
    a2dissite -q "agency-$DOMAIN" >/dev/null 2>&1 || true
    rm -f "$SITES/agency-$DOMAIN.conf" "$SITES/agency-$DOMAIN-le-ssl.conf"
    certbot delete --cert-name "$DOMAIN" --non-interactive >/dev/null 2>&1 || true
    apache2ctl configtest && systemctl reload apache2
    echo "Removed $DOMAIN."
    ;;

  list)
    ls "$SITES" | sed -n 's/^agency-\(.*\)\.conf$/\1/p' | grep -v -- '-le-ssl$' || echo "(none)"
    ;;

  *)
    sed -n '2,10p' "$0"
    exit 1
    ;;
esac
