"""Rotation de web-api.log quand plusieurs workers écrivent le même fichier : aucune ligne perdue."""
import glob
import logging
import logging.handlers
import os

import pytest

import log_rotation

pytestmark = pytest.mark.skipif(log_rotation.fcntl is None, reason="verrou de fichier POSIX (Linux, images)")


def _handler(path):
    h = logging.handlers.RotatingFileHandler(path, maxBytes=2000, backupCount=50, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(message)s"))
    log_rotation.make_multiprocess_safe(h)
    return h


def test_two_writers_lose_no_line(tmp_path):
    path = str(tmp_path / "web-api.log")
    a, b = _handler(path), _handler(path)  # deux workers : deux handlers sur le même fichier
    sent = []
    for i in range(600):
        message = f"ligne {i:04d} " + "x" * 40
        sent.append(message)
        (a if i % 2 else b).emit(logging.LogRecord("t", logging.INFO, __file__, 1, message, None, None))
    a.close()
    b.close()
    written = []
    for f in glob.glob(path + "*"):
        if not f.endswith(".lock"):
            with open(f, encoding="utf-8") as fh:
                written += fh.read().splitlines()
    assert sorted(written) == sorted(sent)
    assert len([f for f in glob.glob(path + ".*") if not f.endswith(".lock")]) > 1  # il a bien tourné
    assert os.path.getsize(path) < 4000
