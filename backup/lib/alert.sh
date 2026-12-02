# Alerte Discord par webhook. À sourcer (sh POSIX).

# alert_send <texte> : 0 si Discord a accepté le message, 1 sinon. Aucune mention possible.
# L'URL du webhook est un secret : elle n'est jamais écrite dans une sortie.
alert_send() {
  [ -n "${ALERT_WEBHOOK_URL:-}" ] || { echo "alerte sans webhook configuré" >&2; return 1; }
  _text=$(printf '%s' "$1" | sed -e 's|[\\]|&&|g' -e 's|"|\\"|g' | tr '\n' ' ')
  _body="{\"content\":\"$_text\",\"allowed_mentions\":{\"parse\":[]}}"
  if command -v curl >/dev/null 2>&1; then
    curl -sS -f -m 10 -o /dev/null -H 'Content-Type: application/json' -d "$_body" \
      "$ALERT_WEBHOOK_URL" >/dev/null 2>&1
  else
    wget -q -T 10 -O /dev/null --header 'Content-Type: application/json' \
      --post-data "$_body" "$ALERT_WEBHOOK_URL" >/dev/null 2>&1
  fi || { echo "webhook injoignable" >&2; return 1; }
}
