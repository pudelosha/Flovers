"""Admission control and a killable deadline around all untrusted image work."""
from contextlib import contextmanager
import json
import logging
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from django.conf import settings
from django.db import connection

from .errors import RecognitionError
from .limits import MAX_OUTPUT_BYTES

logger = logging.getLogger(__name__)
LOCK_KEY = (0x464C5653, 0x5245434F)  # Flovers / recognition; unrelated to row-lock IDs.


@contextmanager
def recognition_slot():
    """One active job across PostgreSQL-connected web workers/replicas; never queue."""
    if connection.vendor == "postgresql":
        acquired = False
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_try_advisory_lock(%s, %s)", LOCK_KEY)
                acquired = cursor.fetchone()[0]
            if not acquired:
                raise RecognitionError("recognition_busy")
            yield
        finally:
            if acquired:
                try:
                    with connection.cursor() as cursor:
                        cursor.execute("SELECT pg_advisory_unlock(%s, %s)", LOCK_KEY)
                        if not cursor.fetchone()[0]:
                            raise RuntimeError("Recognition lock was lost")
                except BaseException:
                    connection.close()  # A closed PostgreSQL session releases its advisory locks.
                    raise
    else:
        # Local SQLite development: OS locks also coordinate different processes.
        # Keep the inode in place; unlinking a lock file can create two lock owners.
        path = Path(tempfile.gettempdir()) / "flovers-recognition.lock"
        flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(path, flags, 0o600)
        acquired = False
        try:
            if os.name == "nt":
                import msvcrt
                if os.fstat(fd).st_size == 0:
                    os.write(fd, b"\x00")
                os.lseek(fd, 0, os.SEEK_SET)
                try:
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                except OSError:
                    raise RecognitionError("recognition_busy")
            else:
                import fcntl
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    raise RecognitionError("recognition_busy")
            acquired = True
            yield
        finally:
            if acquired and os.name == "nt":
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            os.close(fd)


def _environment():
    # No Django/SMTP/Firebase/database credentials are needed in the image process.
    allowed = {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "LANG", "LC_ALL"}
    result = {key: value for key, value in os.environ.items() if key.upper() in allowed}
    result.update({"PLANT_MODEL": os.environ.get("PLANT_MODEL", "web_scrapped_resnet18_v1"),
                   "PYTHONDONTWRITEBYTECODE": "1", "OMP_NUM_THREADS": "1",
                   "MKL_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1",
                   "NUMEXPR_NUM_THREADS": "1"})
    return result


def _predictions(value, topk):
    if not isinstance(value, list) or not 1 <= len(value) <= topk:
        raise ValueError("Invalid worker prediction count")
    for row in value:
        if (not isinstance(row, dict) or
                any(not isinstance(row.get(key), str) or not 1 <= len(row[key]) <= 256 for key in ("name", "latin")) or
                type(row.get("score")) not in (float, int) or not math.isfinite(row["score"]) or not 0 <= row["score"] <= 1):
            raise ValueError("Invalid worker prediction")
    return value


def predict_topk(upload, topk=3):
    command = [sys.executable, "-m", "plant_recognition.worker", "--topk", str(topk),
               "--max-bytes", str(settings.RECOGNITION_MAX_UPLOAD_BYTES),
               "--max-pixels", str(settings.RECOGNITION_MAX_PIXELS),
               "--parent", str(os.getpid())]
    try:
        with recognition_slot():
            data = upload.read(settings.RECOGNITION_MAX_UPLOAD_BYTES + 1)
            if len(data) > settings.RECOGNITION_MAX_UPLOAD_BYTES:
                raise RecognitionError("upload_too_large")
            # run() kills and waits for the child on TimeoutExpired. No timed-out
            # background thread continues competing with subsequent requests.
            result = subprocess.run(command, input=data, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, check=False,
                                    cwd=str(Path(__file__).resolve().parent.parent),
                                    env=_environment(), timeout=settings.RECOGNITION_TIMEOUT_SECONDS)
            if len(result.stdout) > MAX_OUTPUT_BYTES:
                raise ValueError("Worker output exceeds limit")
            if result.returncode < 0 or not result.stdout:
                raise RecognitionError("recognition_unavailable")
            payload = json.loads(result.stdout)
            if "error" in payload:
                allowed = {"invalid_image", "image_dimensions", "image_format", "recognition_failed", "recognition_unavailable"}
                if payload["error"] in {"recognition_failed", "recognition_unavailable"}:
                    logger.error("Recognition worker failed: %s", result.stderr.decode("utf-8", errors="replace")[-2000:])
                raise RecognitionError(payload["error"] if payload["error"] in allowed else "recognition_failed")
            if result.returncode != 0:
                raise RecognitionError("recognition_failed")
            return _predictions(payload["predictions"], topk)
    except subprocess.TimeoutExpired as exc:
        logger.warning("Recognition worker exceeded its deadline")
        raise RecognitionError("recognition_timeout") from exc
    except RecognitionError:
        raise
    except Exception as exc:
        logger.exception("Recognition worker could not complete")
        raise RecognitionError("recognition_unavailable") from exc
