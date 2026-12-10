# Image de sauvegarde : même version de PostgreSQL que la base (pg_dump compatible, initdb/gosu
# pour le test de restauration), plus rclone (copie externe), curl (alertes) et tzdata (heure de Paris).
FROM postgres:19-alpine@sha256:5486f5ec5895b1865a92723024e364ed90d09f3def5380251a0523df50608baa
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
# Reste root : gosu doit lancer initdb en tant que « postgres ».
ENTRYPOINT ["/opt/backup/run.sh"]
