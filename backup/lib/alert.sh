# Alertes Discord par webhook. À sourcer (sh POSIX).
# L'URL du webhook est un secret : elle n'est jamais écrite dans une sortie. Rien de sensible ne part
# sur Discord : tout texte et tout fichier passent par redact_stream, et si le nettoyage échoue le
# fichier n'est pas joint (l'embed part seul).

# alert_send <texte> : texte brut, sans mention. 0 si Discord a accepté, 1 sinon.
alert_send() {
  [ -n "${ALERT_WEBHOOK_URL:-}" ] || { echo "alerte sans webhook configuré" >&2; return 1; }
  _text=$(printf '%s' "$1" | sed -e 's|[\\]|&&|g' -e 's|"|\\"|g' | tr '\n' ' ')
  _body="{\"content\":\"$_text\",\"allowed_mentions\":{\"parse\":[]}}"
  _alert_post_json "$_body" || { echo "webhook injoignable" >&2; return 1; }
}

# _alert_post_json <json> : POST JSON simple (curl, sinon wget). Aucune sortie.
_alert_post_json() {
  if command -v curl >/dev/null 2>&1; then
    curl -sS -f -m 10 -o /dev/null -H 'Content-Type: application/json' -d "$1" \
      "$ALERT_WEBHOOK_URL" >/dev/null 2>&1
  else
    wget -q -T 10 -O /dev/null --header 'Content-Type: application/json' \
      --post-data "$1" "$ALERT_WEBHOOK_URL" >/dev/null 2>&1
  fi
}

# Règles de nettoyage (sed -E), même esprit que alert_format.redact côté Python.
_redact_rules() {
  cat <<'RULES'
s#https?://([A-Za-z0-9-]+\.)?discord(app)?\.com/api(/v[0-9]+)?/webhooks/[0-9]+/[A-Za-z0-9_-]+#[webhook masqué]#g
s#\b[MNO][A-Za-z0-9_-]{23,27}\.[A-Za-z0-9_-]{6,7}\.[A-Za-z0-9_-]{27,}#[jeton masqué]#g
s#^([ \t]*(proxy-)?(authorization|cookie|set-cookie)[ \t]*:[ \t]*).*$#\1[masqué]#I
s#[Bb][Ee][Aa][Rr][Ee][Rr][ \t]+[A-Za-z0-9._~+/=-]+#Bearer [masqué]#g
s#([A-Za-z][A-Za-z0-9+.-]*://)[^ \t/@:]+:[^ \t/@]*@#\1[masqué]@#g
s#([A-Za-z0-9._-]*(password|passwd|pwd|secret|token|api[_-]?key|session)[A-Za-z0-9._-]*["']?[ \t]*[=:][ \t]*["']?)[^ \t"',;&}]+#\1[masqué]#Ig
s#[A-Za-z0-9._+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+#[email masqué]#g
s#(^|[^0-9.])(10\.[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3})#\1@@P@@\2#g
s#(^|[^0-9.])(172\.(1[6-9]|2[0-9]|3[01])\.[0-9]{1,3}\.[0-9]{1,3})#\1@@P@@\2#g
s#(^|[^0-9.])(192\.168\.[0-9]{1,3}\.[0-9]{1,3})#\1@@P@@\2#g
s#(^|[^0-9.])(127\.[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3})#\1@@P@@\2#g
s#(^|[^0-9.])(169\.254\.[0-9]{1,3}\.[0-9]{1,3})#\1@@P@@\2#g
s#(^|[^0-9.@])([0-9]{1,3}\.){3}[0-9]{1,3}#\1[ip masquée]#g
s#@@P@@##g
RULES
}

# redact_stream : stdin → stdout, sans secret. Code ≠ 0 si le nettoyage n'a pas pu se faire.
# Les valeurs littérales de PGPASSWORD et d'ALERT_WEBHOOK_URL sont masquées en premier.
redact_stream() {
  _rs_script=$(mktemp) || return 1
  : > "$_rs_script"
  for _rs_name in PGPASSWORD ALERT_WEBHOOK_URL; do
    eval "_rs_val=\${$_rs_name:-}"
    if [ "${#_rs_val}" -ge 6 ]; then
      printf 's#%s#[masqué]#g\n' "$(printf '%s' "$_rs_val" | sed 's/[][\\.*^$#&]/\\&/g')" >> "$_rs_script"
    fi
  done
  _redact_rules >> "$_rs_script"
  sed -E -f "$_rs_script"
  _rs_rc=$?
  rm -f "$_rs_script"
  return "$_rs_rc"
}

# _alert_text <texte> : texte nettoyé puis échappé pour JSON (une seule ligne).
_alert_text() {
  _at_clean=$(printf '%s' "$1" | redact_stream) || _at_clean="[masqué : nettoyage impossible]"
  printf '%s' "$_at_clean" | sed -e 's|[\\]|&&|g' -e 's|"|\\"|g' | tr '\n' ' '
}

# alert_embed <kind> <titre> <description> [fichier_logs] : embed Discord, ping de ALERT_PING_USER_ID
# pour backup_failed et backup_stale seulement, fichier logs-backup-….txt (300 dernières lignes,
# nettoyé puis tronqué). kind : backup_failed, backup_stale, backup_ok. 0 si Discord a accepté.
alert_embed() {
  _ae_kind=$1; _ae_log=${4:-}
  [ -n "${ALERT_WEBHOOK_URL:-}" ] || { echo "alerte sans webhook configuré" >&2; return 1; }
  case $_ae_kind in
    backup_failed) _ae_color=15158332 ;;  # rouge
    backup_stale)  _ae_color=15105570 ;;  # orange
    *)             _ae_color=3066993 ;;   # vert
  esac
  _ae_content=""; _ae_allowed='{"parse":[]}'
  case $_ae_kind in
    backup_failed|backup_stale)
      _ae_id=${ALERT_PING_USER_ID:-}
      case $_ae_id in
        ''|*[!0-9]*) ;;
        *) if [ "${#_ae_id}" -ge 15 ] && [ "${#_ae_id}" -le 25 ]; then
             _ae_content="<@$_ae_id>"
             _ae_allowed="{\"parse\":[],\"users\":[\"$_ae_id\"]}"
           fi ;;
      esac ;;
  esac

  # Fichier de logs : nettoyé d'abord, tronqué ensuite ; en cas d'échec du nettoyage, pas de fichier.
  _ae_file=""; _ae_omit=""
  if [ -n "$_ae_log" ] && [ -s "$_ae_log" ]; then
    _ae_tmp=$(mktemp)
    if tail -n 300 "$_ae_log" > "$_ae_tmp.raw" && redact_stream < "$_ae_tmp.raw" > "$_ae_tmp.red"; then
      # La marque UTF-8 en tête évite que Discord affiche le fichier en ISO-8859-1.
      { printf '\357\273\277'; cut -c1-2000 "$_ae_tmp.red" | tail -c 262144; } > "$_ae_tmp"
      [ -s "$_ae_tmp.red" ] && _ae_file=$_ae_tmp
    else
      _ae_omit=',{"name":"Logs","value":"omis (échec du nettoyage)","inline":true}'
    fi
    rm -f "$_ae_tmp.raw" "$_ae_tmp.red"
  fi

  _ae_json=$(printf '{"content":"%s","allowed_mentions":%s,"embeds":[{"title":"%s","description":"%s","color":%s,"fields":[{"name":"Service","value":"backup","inline":true},{"name":"Version","value":"%s","inline":true},{"name":"Heure","value":"%s","inline":true}%s],"timestamp":"%s","footer":{"text":"Hermes"}}]}' \
    "$_ae_content" "$_ae_allowed" "$(_alert_text "$2")" "$(_alert_text "$3")" "$_ae_color" \
    "$(_alert_text "${GIT_SHA:-inconnue}")" "$(date +%H:%M)" "$_ae_omit" "$(date -u +%Y-%m-%dT%H:%M:%SZ)")

  _ae_ok=1
  if [ -n "$_ae_file" ] && command -v curl >/dev/null 2>&1; then
    curl -sS -f -m 20 -o /dev/null --form-string "payload_json=$_ae_json" \
      -F "files[0]=@$_ae_file;filename=logs-backup-$(date +%Y%m%d-%H%M).txt;type=text/plain" \
      "$ALERT_WEBHOOK_URL" >/dev/null 2>&1 && _ae_ok=0
  fi
  # Aucune alerte perdue : si l'envoi avec fichier échoue (ou sans curl), on renvoie l'embed seul.
  [ "$_ae_ok" = 0 ] || { _alert_post_json "$_ae_json" && _ae_ok=0; }
  [ -z "$_ae_file" ] || rm -f "$_ae_file"
  [ "$_ae_ok" = 0 ] || { echo "webhook injoignable" >&2; return 1; }
}
