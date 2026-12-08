"""Private, profile-local durable operation queue and recall tombstones."""

import hashlib
import json
import os
import sqlite3
import stat
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from .client import BrainBroError


def fingerprint(title):
    return hashlib.sha256(title.encode("utf-8")).hexdigest()


class Outbox:
    def __init__(self, home, settings):
        directory = Path(home) / "brainbro-memory"
        directory.mkdir(mode=0o700, exist_ok=True)
        info = directory.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise BrainBroError("BrainBro state directory must be private and owned by this user.")
        scope = fingerprint(settings.url + "\n" + settings.collection_id)
        self.path = directory / (scope + ".sqlite3")
        flags = os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW
        descriptor = os.open(self.path, flags, 0o600)
        try:
            info = os.fstat(descriptor)
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.getuid()
                or info.st_mode & 0o077
                or info.st_nlink != 1
            ):
                raise BrainBroError("BrainBro state file is not private.")
        finally:
            os.close(descriptor)
        with self.transaction() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS queue (seq INTEGER PRIMARY KEY AUTOINCREMENT, "
                "operation TEXT UNIQUE NOT NULL, payload TEXT NOT NULL, unhide TEXT)"
            )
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
            raise BrainBroError("BrainBro local state unavailable.") from None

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
            return db.execute(
                "SELECT 1 FROM tombstone WHERE fingerprint=?", (fingerprint(title),)
            ).fetchone() is not None

    def filter_visible(self, notes):
        # Check every result under the same database snapshot; a pending remove
        # wins over a stale response from the server.
        with self.transaction() as db:
            hidden = {row[0] for row in db.execute("SELECT fingerprint FROM tombstone")}
            return [note for note in notes if fingerprint(note["title"]) not in hidden]

    def pending(self):
        with self.transaction() as db:
            return db.execute("SELECT COUNT(*) FROM queue").fetchone()[0]

    def has(self, operation):
        with self.transaction() as db:
            return db.execute(
                "SELECT 1 FROM queue WHERE operation=?", (operation,)
            ).fetchone() is not None

    def replay_one(self, send):
        # Hold the transaction across one bounded remote request. A crash or
        # lost response rolls back locally; the server receipt makes replay safe.
        with self.transaction() as db:
            row = db.execute(
                "SELECT seq, operation, payload, unhide FROM queue ORDER BY seq LIMIT 1"
            ).fetchone()
            if row is None:
                return False
            seq, operation, payload, unhide = row
            result = send(operation, json.loads(payload))
            if result.get("applied") is not True:
                raise BrainBroError("BrainBro did not acknowledge the operation.")
            if unhide:
                db.execute(
                    "DELETE FROM tombstone WHERE fingerprint=? AND generation<=?",
                    (unhide, seq),
                )
            db.execute("DELETE FROM queue WHERE seq=?", (seq,))
            return True
