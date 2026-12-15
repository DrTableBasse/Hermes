"""Rotation de ``web-api.log`` sûre quand plusieurs workers écrivent le même fichier.

``RotatingFileHandler`` suppose un seul processus : avec plusieurs workers, chacun renommerait le fichier à
son tour et les autres continueraient d'écrire dans l'ancien. Ici, la rotation se fait sous un verrou de
fichier partagé et n'a lieu que si le fichier sur disque dépasse encore la taille ; un worker dont le fichier
a été renommé par un autre le rouvre avant d'écrire. ``alert_format.py`` (identique dans le bot) n'est pas
touché.
"""
import logging
import logging.handlers
import os
from typing import Optional

try:
    import fcntl
except ImportError:  # Windows (postes de développement) : un seul processus, rien à protéger
    fcntl = None


def _same_file(handler: logging.handlers.RotatingFileHandler) -> bool:
    try:
        return os.fstat(handler.stream.fileno()).st_ino == os.stat(handler.baseFilename).st_ino
    except (OSError, ValueError, AttributeError):
        return False


def _reopen(handler: logging.handlers.RotatingFileHandler) -> None:
    if handler.stream:
        handler.stream.close()
    handler.stream = handler._open()


def make_multiprocess_safe(handler: logging.handlers.RotatingFileHandler) -> None:
    if fcntl is None:
        return
    lock_path = handler.baseFilename + ".lock"
    base_should = handler.shouldRollover
    base_do = handler.doRollover

    def should_rollover(record) -> bool:
        if handler.stream is not None and not _same_file(handler):
            _reopen(handler)  # un autre worker a fait tourner le fichier
        return base_should(record)

    def do_rollover() -> None:
        with open(lock_path, "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                if os.path.exists(handler.baseFilename) and \
                        os.path.getsize(handler.baseFilename) < handler.maxBytes:
                    _reopen(handler)  # déjà fait par un autre worker
                else:
                    base_do()
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)

    handler.shouldRollover = should_rollover
    handler.doRollover = do_rollover


def protect(path: Optional[str]) -> None:
    """Rend sûr le handler de fichier posé par ``alert_format.setup_file_logging`` pour ``path``."""
    if not path:
        return
    for handler in logging.getLogger().handlers:
        if handler.get_name() == f"alert-file:{path}" and \
                isinstance(handler, logging.handlers.RotatingFileHandler):
            make_multiprocess_safe(handler)
