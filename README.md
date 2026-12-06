# Hermes

Bot Discord et plateforme web de la communauté **SaucisseLand** : modération (automod, avertissements, contestations), tickets, statistiques vocales et messages, quêtes, WafiPiece et boutique, événements, anniversaires, ancienneté.

---

## Architecture

Cinq conteneurs Docker (`compose.yml`) sur un réseau interne `hermes` :

| Service | Dossier | Rôle |
|---|---|---|
| `db` | `db/` | PostgreSQL 15 ; schéma `db/init.sql`, migrations `db/migrations/` |
| `bot` | `bot/` | Bot Discord (discord.py) + API interne FastAPI (port 8001, réseau Docker seulement) |
| `web-api` | `web-api/` | API REST FastAPI, jamais exposée : le site la joint par `/api/proxy/[...path]` |
| `web` | `web/` | Site Next.js (App Router, BetterAuth / Discord OAuth2), seul service publié (port 3000) |
| `backup` | `backup/` | Sauvegarde nocturne de la base et des médias dans `./backups/`, test de restauration |

```
.
├── bot/            # Bot Discord : main.py, api.py, cogs/<domaine>/, utils/<domaine>/, tests/ (domaines : bot/CLAUDE.md)
├── web-api/        # API REST : main.py, routes/, middleware/, tests/
├── web/            # Site Next.js : src/app/[locale]/, src/components/, src/lib/
├── backup/         # Service de sauvegarde (run.sh, restore.sh, lib/)
├── db/
│   ├── init.sql    # Schéma d'une base neuve
│   ├── migrate.sh  # Applique les migrations en attente
│   ├── migrations/ # NNN_nom.sql, idempotentes
│   └── oneshot/    # Scripts ponctuels (import des données v1)
├── ci/             # Scripts de CI (POSIX sh), lançables en local
├── .gitlab/ci/     # Jobs GitLab CI
├── prometheus/     # Configuration de collecte des métriques du bot (bot:9101)
├── docs/           # Exploitation (docs/ops/) et conceptions (docs/superpowers/)
├── compose.yml
└── .env.example    # Modèle du .env racine
```

---

## Installation

Prérequis : Docker avec Compose, une application Discord (jeton du bot, client OAuth2).

```bash
git clone <url-du-depot>
cd HermesBot
cp .env.example .env          # puis renseigner les valeurs
GIT_SHA=$(git rev-parse --short HEAD) docker compose up -d --build
```

Le site répond sur `http://localhost:3000`. Une base neuve est créée par `db/init.sql`.

### Base existante : migrations

```bash
db/migrate.sh --status     # état de chaque migration
db/migrate.sh --dry-run    # ce qui serait appliqué
db/migrate.sh              # applique les migrations en attente
```

Une base de production sans historique doit d'abord être marquée avec `db/migrate.sh --baseline NNN` (voir `CLAUDE.md`).

### Sauvegarde et restauration

Voir `docs/ops/restauration.md`.

---

## Développement

```bash
cd bot     && pip install -r requirements.txt -r requirements-dev.txt && pytest
cd web-api && pip install -r requirements.txt -r requirements-dev.txt && pytest
cd web     && npm ci && npm test && npm run lint
```

Ajouter une commande au bot : voir `bot/CLAUDE.md` (les cogs de `bot/cogs/<catégorie>/` sont chargés automatiquement).

Conventions générales, flux d'authentification et règles métier : `CLAUDE.md`.

---

## Sécurité

Voir `SECURITY.md`.

## Licence

MIT.

## Auteur

**Dr.TableBasse** — [homepage.drtablebasse.fr](https://homepage.drtablebasse.fr) · [@drtablebasse](https://github.com/drtablebasse)
