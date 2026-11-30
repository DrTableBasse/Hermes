"""Services de push autorisés pour les abonnements.

``web-api`` contacte l'URL d'abonnement fournie par le navigateur d'un membre : sans filtre, un membre
pourrait lui faire appeler une adresse interne (SSRF). Seuls HTTPS et les services de push des
navigateurs courants (Google FCM, Mozilla, Apple, Microsoft) sont acceptés ; ni identifiants dans
l'URL, ni port autre que 443.
"""
from urllib.parse import urlsplit

_EXACT = {"fcm.googleapis.com", "updates.push.services.mozilla.com"}
_SUFFIXES = (".push.apple.com", ".notify.windows.com")


def endpoint_allowed(url: str) -> bool:
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
        port = parts.port
    except ValueError:
        return False
    if parts.scheme != "https" or parts.username or parts.password:
        return False
    if port not in (None, 443):
        return False
    return host in _EXACT or host.endswith(_SUFFIXES)
