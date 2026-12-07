-- Migration 060 : journal du site (requêtes HTTP du site et lien avec le journal des évènements)
-- Idempotente. Rien n'est repris d'admin_logs ni d'audit_events : la table audit_events reçoit seulement une colonne.

-- Une ligne par requête API du site (méthode, chemin, statut, durée). Le corps n'est gardé que nettoyé.
CREATE TABLE IF NOT EXISTS site_requests (
    id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    occurred_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    method       VARCHAR(8)   NOT NULL,
    path         TEXT         NOT NULL,
    route        TEXT,
    query        TEXT,
    status       SMALLINT     NOT NULL,
    duration_ms  INTEGER      NOT NULL,
    user_id      BIGINT,
    ip           VARCHAR(64),
    user_agent   VARCHAR(255),
    body         JSONB
);
CREATE INDEX IF NOT EXISTS idx_site_requests_occurred ON site_requests(occurred_at DESC);
CREATE INDEX IF NOT EXISTS idx_site_requests_user     ON site_requests(user_id);
CREATE INDEX IF NOT EXISTS idx_site_requests_route    ON site_requests(route);
CREATE INDEX IF NOT EXISTS idx_site_requests_status   ON site_requests(status);

-- Lien entre une action du journal (audit_events) et la requête HTTP qui l'a produite.
ALTER TABLE audit_events ADD COLUMN IF NOT EXISTS request_id UUID;
CREATE INDEX IF NOT EXISTS idx_audit_events_request ON audit_events(request_id);
