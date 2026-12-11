"""Classement des routes qui modifient quelque chose, pour le journal du site.

- ``gestion`` : action du staff ; la requête est journalisée avec son corps (secrets masqués).
- ``membre`` : action d'un membre (ou du staff sur un bien de membre) ; jamais de corps.
- ``apercu`` : simulation sans effet (``…/preview``) ; jamais de corps.

La clé est ``(méthode, gabarit complet de la route)``. ``test_every_mutating_route_classified``
vérifie qu'aucune route POST/PUT/PATCH/DELETE n'est oubliée et qu'aucune entrée n'est morte.
"""
from typing import Literal

Kind = Literal["gestion", "membre", "apercu"]

_GESTION = """
POST /articles
PUT /articles/{article_id}
DELETE /articles/{article_id}
POST /tags
PUT /tags/{tag_id}
DELETE /tags/{tag_id}
POST /media/upload
POST /admin/commands/toggle
POST /admin/kick
POST /admin/ban
POST /admin/timeout
POST /admin/warns
DELETE /admin/warns/{warn_id}
POST /admin/quest-templates
PUT /admin/quest-templates/{template_id}
DELETE /admin/quest-templates/{template_id}
POST /admin/quests/deploy
PATCH /admin/gallery/{item_id}
DELETE /admin/gallery/{item_id}
PUT /admin/access/batch
PUT /admin/access/{role_id}
POST /admin/roles
PATCH /admin/roles/{role_id}
DELETE /admin/roles/{role_id}
POST /admin/members/{user_id}/roles/{role_id}
DELETE /admin/members/{user_id}/roles/{role_id}
POST /admin/roles/{role_id}/bulk
POST /admin/role-rules
PATCH /admin/role-rules/{rule_id}
DELETE /admin/role-rules/{rule_id}
POST /admin/role-rules/{rule_id}/apply
POST /tickets/admin/types
PUT /tickets/admin/types/{type_id}
DELETE /tickets/admin/types/{type_id}
POST /tickets/admin/panel/refresh
PUT /admin/settings/{key}
POST /admin/settings/{key}/create-channel
POST /admin/stream-alerts
POST /admin/tests/{target}
POST /admin/tests/alert
PATCH /admin/stream-alerts/{alert_id}
DELETE /admin/stream-alerts/{alert_id}
PUT /admin/integrations/twitch
DELETE /admin/integrations/twitch
PUT /admin/integrations/youtube
DELETE /admin/integrations/youtube
PUT /admin/grades/{slug}
PUT /admin/staff/{user_id}
POST /admin/games
PUT /admin/games/{key}
DELETE /admin/games/{key}
POST /admin/games/{key}/reactivate
POST /admin/games/{key}/provision
POST /admin/games/resync-permissions
PUT /admin/pages/{slug}
POST /admin/channels
PATCH /admin/channels/{channel_id}
DELETE /admin/channels/{channel_id}
POST /admin/channels/staff-resync/apply
POST /admin/channels/{channel_id}/template/apply
PUT /admin/permissions/discord/{role_id}
PUT /admin/permissions/commands/{name}
PUT /automod/config
POST /automod/cases/{case_id}/lift
POST /automod/cases/{case_id}/kick
POST /automod/audit/fix
POST /modsuite/appeals/{appeal_id}/{action}
POST /modsuite/checks/{check_id}/{action}
POST /shop/admin/items
PUT /shop/admin/items/{item_id}
DELETE /shop/admin/items/{item_id}
POST /shop/admin/pieces
PUT /shop/admin/ads
PUT /voice-rooms/admin/config
POST /voice-rooms/admin/{rental_id}/end
PUT /voice-rooms/admin/bans/{user_id}
DELETE /voice-rooms/admin/bans/{user_id}
PUT /community-events/admin/config
POST /community-events/admin/announce-channel
"""

_MEMBRE = """
POST /notifications/{notif_id}/read
POST /notifications/read-all
POST /endorsements
POST /comments
DELETE /comments/{comment_id}
POST /comments/{comment_id}/vote
POST /tickets/open
POST /tickets/{ticket_id}/messages
POST /tickets/{ticket_id}/messages/image
POST /tickets/{ticket_id}/close
PUT /staff/me
POST /lfg
DELETE /lfg/{post_id}
POST /lfg/{post_id}/join
DELETE /lfg/{post_id}/join
POST /shop/buy
POST /shop/events/{event_id}/stake
POST /voice-rooms/renew
POST /voice-rooms/abandon
PUT /push/preferences
POST /push/subscriptions
DELETE /push/subscriptions
PUT /birthday/me
DELETE /birthday/me
PUT /community-events/{event_id}/signup
POST /community-events
PATCH /community-events/{event_id}
POST /community-events/{event_id}/cancel
"""

_APERCU = """
POST /automod/test-phrase
POST /admin/simulations/{kind}
POST /admin/channels/staff-resync/preview
POST /admin/channels/{channel_id}/template/preview
"""


def _parse(text: str, kind: str) -> dict:
    out = {}
    for line in text.strip().splitlines():
        method, path = line.split()
        out[(method, path)] = kind
    return out


CLASSES: dict[tuple[str, str], Kind] = {
    **_parse(_GESTION, "gestion"), **_parse(_MEMBRE, "membre"), **_parse(_APERCU, "apercu"),
}


def is_gestion(method: str, route: str | None) -> bool:
    """Vrai si la route est classée ``gestion`` (seul cas où le corps est conservé)."""
    return route is not None and CLASSES.get((method.upper(), route)) == "gestion"
