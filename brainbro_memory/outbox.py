"""Private, profile-local durable operation queue and recall tombstones."""

import fcntl
import hashlib
import json
import os
import sqlite3
import stat
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from .client import BrainBroError, ErrorCode


def fingerprint(title):
    return hashlib.sha256(title.encode("utf-8")).hexdigest()


def open_private(path):
    try:
        descriptor = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    except OSError:
        raise BrainBroError(
            "BrainBro state file is unavailable.", code=ErrorCode.LOCAL_STATE_UNAVAILABLE
        ) from None
    info = os.fstat(descriptor)
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_uid != os.getuid()
        or info.st_mode & 0o077
        or info.st_nlink != 1
    ):
        os.close(descriptor)
        raise BrainBroError(
            "BrainBro state file is not private.", code=ErrorCode.LOCAL_STATE_UNAVAILABLE
        )
    return descriptor


class Outbox:
    def __init__(self, home, settings):
        directory = Path(home) / "brainbro-memory"
        try:
            directory.mkdir(mode=0o700, exist_ok=True)
            info = directory.lstat()
        except OSError:
            raise BrainBroError(
                "BrainBro state directory is unavailable.", code=ErrorCode.LOCAL_STATE_UNAVAILABLE
            ) from None
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise BrainBroError(
                "BrainBro state directory must be private and owned by this user.",
                code=ErrorCode.LOCAL_STATE_UNAVAILABLE,
            )
        scope = fingerprint(settings.url + "\n" + settings.collection_id)
        self.path = directory / (scope + ".sqlite3")
        self.lock_path = directory / (scope + ".lock")
        os.close(open_private(self.path))
        os.close(open_private(self.lock_path))
        with self.transaction() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS queue (seq INTEGER PRIMARY KEY AUTOINCREMENT, "
                "operation TEXT UNIQUE NOT NULL, payload TEXT NOT NULL, unhide TEXT, last_error TEXT)"
            )
            # Upgrade in the same write transaction so concurrent sessions cannot race the migration.
            if "last_error" not in {column[1] for column in db.execute("PRAGMA table_info(queue)")}:
                db.execute("ALTER TABLE queue ADD COLUMN last_error TEXT")
            db.execute(
                "CREATE TABLE IF NOT EXISTS tombstone "
                "(fingerprint TEXT PRIMARY KEY, generation INTEGER NOT NULL)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS generation (id INTEGER PRIMARY KEY, n INTEGER NOT NULL)"
            )
            db.execute("INSERT OR IGNORE INTO generation VALUES (1, 0)")

    @contextmanager
    def transaction(self):
        try:
            db = sqlite3.connect(self.path, timeout=3, isolation_level=None)
            try:
                db.execute("PRAGMA secure_delete=ON")
                db.execute("BEGIN IMMEDIATE")
                yield db
                db.commit()
            except BaseException:
                db.rollback()
                raise
            finally:
                db.close()
        except (sqlite3.Error, OSError):
            raise BrainBroError(
                "BrainBro local state unavailable.", code=ErrorCode.LOCAL_STATE_UNAVAILABLE
            ) from None

    def enqueue(self, payload, *, hide=None, unhide=None, remote=True):
        operation = str(uuid4())
        with self.transaction() as db:
            db.execute("UPDATE generation SET n=n+1 WHERE id=1")
            generation = db.execute("SELECT n FROM generation WHERE id=1").fetchone()[0]
            if hide:
                db.execute(
                    "INSERT INTO tombstone VALUES (?, ?) "
                    "ON CONFLICT(fingerprint) DO UPDATE SET generation=excluded.generation",
                    (hide, generation),
                )
            if remote:
                db.execute(
                    "INSERT INTO queue(seq, operation, payload, unhide) VALUES (?, ?, ?, ?)",
                    (generation, operation, json.dumps(payload, ensure_ascii=False), unhide),
                )
        return operation

    def hidden(self, title):
        with self.transaction() as db:
            return (
                db.execute(
                    "SELECT 1 FROM tombstone WHERE fingerprint=?", (fingerprint(title),)
                ).fetchone()
                is not None
            )

    def filter_visible(self, notes):
        if not notes:
            return []
        fingerprints = [fingerprint(note["title"]) for note in notes]
        with self.transaction() as db:
            # Only inspect these bounded candidates, not the entire tombstone history.
            # Values are bound parameters; placeholders contain no user input.
            placeholders = ",".join("?" for _ in fingerprints)
            hidden = {
                row[0]
                for row in db.execute(
                    f"SELECT fingerprint FROM tombstone WHERE fingerprint IN ({placeholders})",
                    fingerprints,
                )
            }
            return [
                note
                for note, identity in zip(notes, fingerprints, strict=True)
                if identity not in hidden
            ]

    def pending(self):
        return self.sync_status()[0]

    def sync_status(self) -> tuple[int, str | None]:
        with self.transaction() as db:
            return db.execute(
                "SELECT COUNT(*), (SELECT last_error FROM queue ORDER BY seq LIMIT 1) FROM queue"
            ).fetchone()

    def has(self, operation):
        with self.transaction() as db:
            return (
                db.execute("SELECT 1 FROM queue WHERE operation=?", (operation,)).fetchone()
                is not None
            )

    def replay_one(self, send):
        # An OS lock serializes replayers across agents/processes. Unlike holding
        # a SQLite write transaction during HTTP, this permits an immediate
        # local tombstone while a slow remote request is in flight.
        descriptor = open_private(self.lock_path)
        try:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return False
            with self.transaction() as db:
                row = db.execute(
                    "SELECT seq, operation, payload, unhide FROM queue ORDER BY seq LIMIT 1"
                ).fetchone()
            if row is None:
                return False
            seq, operation, payload, unhide = row
            try:
                result = send(operation, json.loads(payload))
                if result.get("applied") is not True:
                    raise BrainBroError(
                        "BrainBro did not acknowledge the operation.",
                        code=ErrorCode.INVALID_RESPONSE,
                    )
            except BrainBroError as exc:
                with self.transaction() as db:
                    db.execute(
                        "UPDATE queue SET last_error=? WHERE seq=? AND operation=?",
                        (exc.code.value, seq, operation),
                    )
                raise
            with self.transaction() as db:
                if unhide:
                    db.execute(
                        "DELETE FROM tombstone WHERE fingerprint=? AND generation<=?",
                        (unhide, seq),
                    )
                db.execute("DELETE FROM queue WHERE seq=? AND operation=?", (seq, operation))
            return True
        except OSError:
            raise BrainBroError(
                "BrainBro replay lock is unavailable.", code=ErrorCode.LOCAL_STATE_UNAVAILABLE
            ) from None
        finally:
            os.close(descriptor)
