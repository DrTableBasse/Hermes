# Image de sauvegarde : même version de PostgreSQL que la base (pg_dump compatible, initdb/su-exec
# pour le test de restauration), plus rclone (copie externe), curl (alertes) et tzdata (heure de Paris).
FROM postgres:15-alpine@sha256:71280c83ff4f237f613c69f706729310e1ab65f70f6c06824bc53ba6b7480875
RUN apk add --no-cache rclone curl tzdata
COPY run.sh restore.sh /opt/backup/
COPY lib /opt/backup/lib
RUN chmod +x /opt/backup/run.sh /opt/backup/restore.sh
# Dossier de logs partagé avec bot et web-api (uid 1000 = appuser de leurs images) : le volume prend les
# droits du premier conteneur qui le monte, quel que soit l'ordre de démarrage.
# Version déployée, affichée dans les alertes (passée au build par le déploiement).
ARG GIT_SHA=inconnue
ENV GIT_SHA=$GIT_SHA
ENV LOG_DIR=/logs
RUN mkdir -p /logs && chown 1000:1000 /logs
# Reste root : su-exec doit lancer initdb en tant que « postgres ».
ENTRYPOINT ["/opt/backup/run.sh"]
