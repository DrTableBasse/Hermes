import asyncio
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from media_files import MediaFiles
import os
from slowapi import _rate_limit_exceeded_handler
from slowapi.middleware import SlowAPIMiddleware
from slowapi.errors import RateLimitExceeded
from limiter import limiter
from json_response import SnowflakeJSONResponse
from dotenv import load_dotenv

load_dotenv()

# Logs dans le volume partagé (lus par le bot pour joindre les derniers logs aux alertes).
from alert_format import setup_file_logging
import log_rotation
log_rotation.protect(setup_file_logging("web-api"))  # plusieurs workers écrivent ce fichier

import database as db
import health_watch
import push_jobs
import journal
import leader
import shared_state
from rgpd import purge_loop
from error_reports import install as install_error_capture
from journal_middleware import RequestJournal
from routes import auth, users, leaderboard, articles, tags, media, admin, audit, access, roles
from routes import journal as journal_routes
from routes import xp, notifications, endorsements, activity, quests, comments, tickets, settings, grades, live, events, hermes, gallery, staff, content, achievements, channels, permissions_admin, lfg, push, automod, modsuite, shop, voice_rooms, birthdays, community_events, stream_alerts, me_export, checks


# Toute erreur journalisée part au salon d'alertes (health_watch.report_loop).
install_error_capture(health_watch.error_capture)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await db.init_pool()
    # Tâches de fond ; coupées par les tests. Chaque worker vide sa propre file du journal et ses
    # propres erreurs ; la surveillance du bot, la cloche et la purge RGPD ne tournent que chez le
    # worker qui tient le verrou (leader.py).
    tasks = []
    if os.getenv("HERMES_BACKGROUND_TASKS", "1") != "0":
        tasks = [asyncio.create_task(health_watch.report_loop()),
                 asyncio.create_task(journal.journal_loop()),
                 asyncio.create_task(leader.leader_loop(
                     [health_watch.watch_loop, push_jobs.bell_loop, purge_loop.purge_loop]))]
    yield
    for task in tasks:
        task.cancel()
    try:  # dernier vidage du journal : ne doit jamais empêcher l'arrêt
        await asyncio.gather(*tasks, return_exceptions=True)
        while await journal.flush_once() >= journal.BATCH_MAX:
            pass
    except Exception:
        pass
    await shared_state.close()
    await db.close_pool()


# Documentation OpenAPI désactivée (constat M5) : la carte de l'API interne n'est jamais servie,
# ni sur le réseau Docker ni via le proxy Next (/api/proxy/docs, /api/proxy/openapi.json).
app = FastAPI(
    title="Hermes Web API",
    lifespan=lifespan,
    default_response_class=SnowflakeJSONResponse,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.add_middleware(SlowAPIMiddleware)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://web:3000"],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization", "Cookie"],
)

app.include_router(auth.router)
app.include_router(users.router)
app.include_router(leaderboard.router)
app.include_router(articles.router)
app.include_router(tags.router)
app.include_router(media.router)
app.include_router(admin.router)
app.include_router(audit.router)
app.include_router(journal_routes.router)
app.include_router(access.router)
app.include_router(roles.router)
app.include_router(xp.router)
app.include_router(notifications.router)
app.include_router(endorsements.router)
app.include_router(activity.router)
app.include_router(quests.router)
app.include_router(comments.router)
app.include_router(tickets.router)
app.include_router(settings.router)
app.include_router(stream_alerts.router)
app.include_router(grades.router)
app.include_router(live.router)
app.include_router(events.router)
app.include_router(hermes.router)
app.include_router(gallery.router)
app.include_router(staff.router)
app.include_router(content.router)
app.include_router(achievements.router)
app.include_router(channels.router)
app.include_router(permissions_admin.router)
app.include_router(lfg.router)
app.include_router(automod.router)
app.include_router(modsuite.router)
app.include_router(shop.router)
app.include_router(voice_rooms.router)
app.include_router(push.router)
app.include_router(birthdays.router)
app.include_router(community_events.router)
app.include_router(me_export.router)
app.include_router(checks.router)
app.mount("/media", MediaFiles(directory="/app/media"), name="media")

# Ajouté en dernier : le plus externe, il voit aussi les 429 et les 500.
app.add_middleware(RequestJournal)


@app.get("/health")
async def health():
    return {"status": "ok"}
