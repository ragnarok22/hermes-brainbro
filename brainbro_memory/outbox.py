"""Private, profile-local durable operation queue and recall tombstones."""

import fcntl
import hashlib
import json
import os
import sqlite3
import stat
import time
from contextlib import contextmanager
from pathlib import Path
from uuid import UUID, uuid4

from .client import BrainBroError, ErrorCode

CAPTURE_WINDOW = 23 * 3600


def fingerprint(title):
    return hashlib.sha256(title.encode("utf-8")).hexdigest()


def fact_key(target, text):
    return fingerprint("fact\n" + target + "\n" + text.strip())


def item_key(item_id):
    return fingerprint("item\n" + item_id)


def reconciliation():
    return BrainBroError(
        "Memory operation requires administrator reconciliation.",
        code=ErrorCode.RECONCILIATION_REQUIRED,
    )


def _retry_block(old_credential, credential, age, kind):
    # The offline inspection command has no token to compare.
    if credential is not None and old_credential != credential:
        return "credential_changed"
    if age < 0:
        return "clock_changed"
    if kind == "capture" and age >= CAPTURE_WINDOW:
        return "capture_expired"
    return None


def open_private(path, *, create=True, exclusive=False):
    try:
        flags = os.O_RDWR | os.O_NOFOLLOW
        if create:
            flags |= os.O_CREAT
        if exclusive:
            flags |= os.O_EXCL
        descriptor = os.open(path, flags, 0o600)
    except FileExistsError:
        if exclusive:
            raise
        raise BrainBroError(
            "BrainBro state file is unavailable.", code=ErrorCode.LOCAL_STATE_UNAVAILABLE
        ) from None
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
        # Offline recovery deliberately opens the queue without a credential.
        token = getattr(settings, "credential", None)
        self._credential = fingerprint("credential\n" + token) if token else None
        self.path = directory / (scope + ".sqlite3")
        self.lock_path = directory / (scope + ".lock")
        self.guard_path = directory / (scope + ".guard")
        if self.guard_path.exists() and not self.path.exists():
            # A surviving marker without its database cannot prove tombstones survived.
            self.block_recall()
        os.close(open_private(self.path))
        os.close(open_private(self.lock_path))
        with self.transaction() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS queue (seq INTEGER PRIMARY KEY AUTOINCREMENT, "
                "operation TEXT UNIQUE NOT NULL, payload TEXT NOT NULL, unhide TEXT, last_error TEXT)"
            )
            # Upgrade in the same write transaction so concurrent sessions cannot race the migration.
            columns = {column[1] for column in db.execute("PRAGMA table_info(queue)")}
            for name, definition in (
                ("last_error", "TEXT"),
                ("queued_at", "REAL"),
                ("attempt_count", "INTEGER NOT NULL DEFAULT 0"),
                ("last_attempt_at", "REAL"),
            ):
                if name not in columns:
                    db.execute(f"ALTER TABLE queue ADD COLUMN {name} {definition}")
            db.execute(
                "CREATE TABLE IF NOT EXISTS tombstone "
                "(fingerprint TEXT PRIMARY KEY, generation INTEGER NOT NULL)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS generation (id INTEGER PRIMARY KEY, n INTEGER NOT NULL)"
            )
            db.execute("INSERT OR IGNORE INTO generation VALUES (1, 0)")
            db.execute("CREATE TABLE IF NOT EXISTS guard_initialized (id INTEGER PRIMARY KEY)")
            if not db.execute("SELECT 1 FROM guard_initialized WHERE id=1").fetchone():
                self._initialize_guard(directory)
                db.execute("INSERT INTO guard_initialized VALUES (1)")
            db.execute(
                "CREATE TABLE IF NOT EXISTS managed "
                "(identity TEXT PRIMARY KEY, item_id TEXT NOT NULL UNIQUE)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS attempt "
                "(operation TEXT PRIMARY KEY, credential TEXT NOT NULL, "
                "started REAL NOT NULL, plan TEXT NOT NULL)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS official_state "
                "(id INTEGER PRIMARY KEY, needs_migration INTEGER NOT NULL)"
            )
            legacy = (
                db.execute("SELECT n FROM generation WHERE id=1").fetchone()[0]
                or db.execute("SELECT COUNT(*) FROM queue").fetchone()[0]
            )
            db.execute("INSERT OR IGNORE INTO official_state VALUES (1, ?)", (bool(legacy),))
            db.execute(
                "UPDATE generation SET n=MAX(n, COALESCE((SELECT MAX(seq) FROM queue),0), "
                "COALESCE((SELECT MAX(generation) FROM tombstone),0)) WHERE id=1"
            )

    def _initialize_guard(self, directory):
        # Create a fixed-size, private marker before any local mutation. Keeping
        # it independent of SQLite protects recall even when SQLite cannot commit.
        try:
            descriptor = open_private(self.guard_path, exclusive=True)
        except FileExistsError:
            return
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            if os.fstat(descriptor).st_size == 0:
                self._set_guard(descriptor, b"0")
            parent = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(parent)
            finally:
                os.close(parent)
        except OSError:
            raise BrainBroError(
                "BrainBro recall guard unavailable.", code=ErrorCode.LOCAL_STATE_UNAVAILABLE
            ) from None
        finally:
            os.close(descriptor)

    @staticmethod
    def _set_guard(descriptor, state):
        if os.pwrite(descriptor, state, 0) != 1:
            raise OSError("Could not write recall guard.")
        os.ftruncate(descriptor, 1)
        os.fsync(descriptor)

    @contextmanager
    def _guard(self, *, exclusive=False):
        descriptor = open_private(self.guard_path, create=False)
        try:
            mode = fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH | fcntl.LOCK_NB
            fcntl.flock(descriptor, mode)
            yield descriptor
        except BlockingIOError:
            raise BrainBroError(
                "BrainBro recall guard is busy.", code=ErrorCode.RECALL_BLOCKED
            ) from None
        except OSError:
            raise BrainBroError(
                "BrainBro recall guard unavailable.", code=ErrorCode.LOCAL_STATE_UNAVAILABLE
            ) from None
        finally:
            os.close(descriptor)

    def _require_clean(self, descriptor):
        if os.pread(descriptor, 2, 0) != b"0":
            raise BrainBroError(
                "BrainBro recall requires reconciliation.", code=ErrorCode.RECALL_BLOCKED
            )

    def ensure_recall(self):
        with self._guard() as descriptor, self.transaction() as db:
            self._require_clean(descriptor)
            self._require_mapped(db)

    def recall_blocked(self):
        try:
            self.ensure_recall()
        except BrainBroError:
            return True
        return False

    def block_recall(self):
        with self._guard(exclusive=True) as descriptor:
            self._set_guard(descriptor, b"1")

    @contextmanager
    def _protect_mutation(self, hide):
        if not hide:
            yield
            return
        with self._guard(exclusive=True) as descriptor:
            was_clean = os.pread(descriptor, 2, 0) == b"0"
            # Dirty before SQLite writes; clear only after a committed mutation
            # and never erase an existing reconciliation requirement.
            self._set_guard(descriptor, b"1")
            yield
            if was_clean:
                self._set_guard(descriptor, b"0")

    def clear_recall_after_reconciliation(self):
        # Host administrator only: no agent tool or RPC can call this method.
        with self._guard(exclusive=True) as descriptor, self.transaction() as db:
            if db.execute("SELECT COUNT(*) FROM queue").fetchone()[0]:
                raise BrainBroError("Reconcile all pending operations before clearing recall.")
            db.execute("UPDATE official_state SET needs_migration=0 WHERE id=1")
            self._set_guard(descriptor, b"0")

    @contextmanager
    def transaction(self, *, path=None):
        try:
            db = sqlite3.connect(path or self.path, timeout=3, isolation_level=None)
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

    @staticmethod
    def _hide(db, identity, generation):
        db.execute(
            "INSERT INTO tombstone VALUES (?, ?) "
            "ON CONFLICT(fingerprint) DO UPDATE SET generation=MAX(generation, excluded.generation)",
            (identity, generation),
        )

    @staticmethod
    def _lookup(db, identity):
        row = db.execute("SELECT item_id FROM managed WHERE identity=?", (identity,)).fetchone()
        return row[0] if row else None

    def mapped(self, identity):
        with self.transaction() as db:
            return self._lookup(db, identity)

    def migration_required(self):
        with self.transaction() as db:
            return bool(db.execute("SELECT needs_migration FROM official_state").fetchone()[0])

    @staticmethod
    def _require_mapped(db):
        if db.execute("SELECT needs_migration FROM official_state").fetchone()[0]:
            raise reconciliation()
        # A create may have committed without its acknowledgement. A later
        # forget must not expose that item before its UUID becomes known.
        if db.execute(
            "SELECT 1 FROM queue p JOIN tombstone t "
            "ON t.fingerprint=json_extract(p.payload, '$.identity') AND t.generation>p.seq "
            "WHERE json_extract(p.payload, '$.action') IN ('add','replace') "
            "AND NOT EXISTS (SELECT 1 FROM managed m "
            "WHERE m.identity=t.fingerprint) LIMIT 1"
        ).fetchone():
            raise BrainBroError("Recall awaits a pending identity.", code=ErrorCode.RECALL_BLOCKED)

    def enqueue(self, payload, *, hide=None, unhide=None, remote=True):
        operation = str(uuid4())
        with self._protect_mutation(hide), self.transaction() as db:
            if db.execute("SELECT needs_migration FROM official_state").fetchone()[0]:
                raise reconciliation()
            db.execute("UPDATE generation SET n=n+1 WHERE id=1")
            generation = db.execute("SELECT n FROM generation WHERE id=1").fetchone()[0]
            if hide:
                self._hide(db, hide, generation)
                item_id = self._lookup(db, hide)
                if item_id:
                    self._hide(db, item_key(item_id), generation)
            if remote:
                db.execute(
                    "INSERT INTO queue(seq, operation, payload, unhide, queued_at) VALUES (?, ?, ?, ?, ?)",
                    (
                        generation,
                        operation,
                        json.dumps(payload, ensure_ascii=False),
                        unhide,
                        time.time(),
                    ),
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
            self.ensure_recall()
            return []
        fingerprints = [(fingerprint(note["title"]), item_key(note["id"])) for note in notes]
        with self._guard() as descriptor, self.transaction() as db:
            self._require_clean(descriptor)
            self._require_mapped(db)
            keys = [key for pair in fingerprints for key in pair]
            placeholders = ",".join("?" for _ in keys)
            hidden = {
                row[0]
                for row in db.execute(
                    f"SELECT fingerprint FROM tombstone WHERE fingerprint IN ({placeholders})",
                    keys,
                )
            }
            return [
                note
                for note, identities in zip(notes, fingerprints, strict=True)
                if not hidden.intersection(identities)
            ]

    def begin_manual_capture(self, settings, arguments):
        """Bind explicit capture retries to their first connection and payload.

        Use a profile-wide journal, not the default collection's queue database:
        a changed endpoint or default must not make an old operation look new.
        Keep only fingerprints and timestamps, never raw credentials or notes.
        """
        path = self.path.parent / "manual-captures.db"
        os.close(open_private(path))
        operation = arguments["idempotency_key"]
        credential = fingerprint(json.dumps([settings.url, settings.credential]))
        payload = fingerprint(json.dumps(arguments, sort_keys=True))
        with self.transaction(path=path) as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS capture_attempt "
                "(operation TEXT PRIMARY KEY, credential TEXT NOT NULL, "
                "payload TEXT NOT NULL, started REAL NOT NULL)"
            )
            existing = db.execute(
                "SELECT credential, payload, started FROM capture_attempt WHERE operation=?",
                (operation,),
            ).fetchone()
            now = time.time()
            if existing is None:
                db.execute(
                    "INSERT INTO capture_attempt VALUES (?, ?, ?, ?)",
                    (operation, credential, payload, now),
                )
                return
            old_credential, old_payload, started = existing
            age = now - started
            # BrainBro's 24-hour receipts are per connection. Retain bindings
            # even after success or expiry, so a stale UUID cannot start over.
            if (
                old_credential != credential
                or old_payload != payload
                or not 0 <= age < CAPTURE_WINDOW
            ):
                raise reconciliation()

    def begin_attempt(self, operation, plan):
        """Commit intent before sending a mutating request; retain it across restarts."""
        if self._credential is None:
            raise reconciliation()
        with self.transaction() as db:
            existing = db.execute(
                "SELECT credential, started, plan FROM attempt WHERE operation=?", (operation,)
            ).fetchone()
            if existing:
                old_credential, started, saved = existing
                stored = json.loads(saved)
                age = time.time() - started
                # BrainBro's capture receipts last 24 hours per connection.
                # Leave a one-hour margin for clock skew and request duration.
                if _retry_block(old_credential, self._credential, age, stored["kind"]):
                    raise reconciliation()
                return stored
            db.execute(
                "INSERT INTO attempt VALUES (?, ?, ?, ?)",
                (operation, self._credential, time.time(), json.dumps(plan)),
            )
            return plan

    def attempted(self, operation):
        with self.transaction() as db:
            row = db.execute(
                "SELECT credential, started, plan FROM attempt WHERE operation=?", (operation,)
            ).fetchone()
            if row is None:
                return None
            credential, started, raw = row
            plan = json.loads(raw)
            # Skip network discovery for a blocked retry. begin_attempt checks
            # again immediately before the write in case the window just closed.
            if _retry_block(credential, self._credential, time.time() - started, plan["kind"]):
                raise reconciliation()
            return plan

    def _finish(self, db, seq, operation, payload, unhide, result):
        identity = payload["identity"]
        action = payload["action"]
        item_id = result.get("id")
        if item_id is not None:
            try:
                item_id = str(UUID(item_id))
            except (TypeError, ValueError, AttributeError):
                raise reconciliation() from None
        if action == "remove":
            if item_id:
                self._hide(db, item_key(item_id), seq)
            db.execute("DELETE FROM managed WHERE identity=?", (identity,))
        else:
            if item_id is None:
                raise reconciliation()
            previous = payload.get("hide")
            if previous and previous != identity:
                db.execute("DELETE FROM managed WHERE identity=?", (previous,))
            # A response may not bind an unrelated existing UUID to a new fact.
            other = db.execute(
                "SELECT identity FROM managed WHERE item_id=? AND identity<>?",
                (item_id, identity),
            ).fetchone()
            if other:
                raise reconciliation()
            db.execute(
                "INSERT INTO managed VALUES (?, ?) ON CONFLICT(identity) "
                "DO UPDATE SET item_id=excluded.item_id",
                (identity, item_id),
            )
            latest = db.execute(
                "SELECT generation FROM tombstone WHERE fingerprint=?", (identity,)
            ).fetchone()
            if latest and latest[0] > seq:
                self._hide(db, item_key(item_id), latest[0])
            else:
                db.execute(
                    "DELETE FROM tombstone WHERE fingerprint=? AND generation<=?",
                    (item_key(item_id), seq),
                )
        if unhide:
            db.execute(
                "DELETE FROM tombstone WHERE fingerprint=? AND generation<=?",
                (unhide, seq),
            )
        db.execute("DELETE FROM attempt WHERE operation=?", (operation,))
        db.execute("DELETE FROM queue WHERE seq=? AND operation=?", (seq, operation))

    def reconcile_head(self, operation, item_id=None):
        """Offline host administrator only, after verifying the actual remote result."""
        descriptor = open_private(self.lock_path, create=False)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.transaction() as db:
                row = db.execute(
                    "SELECT seq, operation, payload, unhide FROM queue ORDER BY seq LIMIT 1"
                ).fetchone()
                if not row or row[1] != operation:
                    raise reconciliation()
                seq, _, raw, unhide = row
                payload = json.loads(raw)
                # Legacy pending operations must never be sent to the new API.
                if "identity" not in payload:
                    payload["identity"] = fact_key(payload["target"], payload["text"])
                    if payload["action"] == "replace":
                        payload["hide"] = fact_key(payload["target"], payload["previous"])
                if payload["action"] != "remove" and not item_id:
                    raise reconciliation()
                if not item_id:
                    item_id = self._lookup(db, payload["identity"])
                self._finish(db, seq, operation, payload, unhide, {"id": item_id})
        except OSError:
            raise reconciliation() from None
        finally:
            os.close(descriptor)

    def _entries(self, db, offset, limit):
        # Project metadata only. Never return payloads, mutation plans or fingerprints.
        rows = db.cursor()
        rows.row_factory = sqlite3.Row
        rows.execute(
            "SELECT q.seq, q.operation, json_extract(q.payload, '$.action') AS action, "
            "json_extract(q.payload, '$.target') AS target, json_extract(q.payload, '$.protocol') AS protocol, "
            "q.last_error, q.queued_at, q.attempt_count, q.last_attempt_at, "
            "a.credential, a.started, json_extract(a.plan, '$.kind') AS kind "
            "FROM queue q LEFT JOIN attempt a USING(operation) ORDER BY q.seq LIMIT ? OFFSET ?",
            (limit, offset),
        )
        now = time.time()
        entries = []
        for row in rows:
            action, target = row["action"], row["target"]
            queued, last = row["queued_at"], row["last_attempt_at"]
            count, error = row["attempt_count"], row["last_error"]
            try:
                if action not in ("add", "replace", "remove") or target not in ("user", "memory"):
                    raise ValueError
                if type(count) is not int or count < 0:
                    raise ValueError
                blocked = None
                remaining = None
                if row["protocol"] != 2:
                    blocked = "legacy_protocol"
                elif target == "user":
                    blocked = "user_profile"
                elif row["started"] is not None:
                    age = now - row["started"]
                    blocked = _retry_block(row["credential"], self._credential, age, row["kind"])
                    if row["kind"] == "capture" and not blocked:
                        remaining = int(CAPTURE_WINDOW - age)
                entries.append(
                    {
                        "sequence": row["seq"],
                        "operation_id": str(UUID(row["operation"])),
                        "action": action,
                        "target": target,
                        "last_error": error if error in ErrorCode._value2member_map_ else None,
                        "age_seconds": max(0, int(now - queued)) if queued is not None else None,
                        "attempt_count": count if queued is not None or count else None,
                        "last_attempt_seconds_ago": max(0, int(now - last))
                        if last is not None
                        else None,
                        "capture_retry_seconds": remaining,
                        "blocked_reason": blocked,
                    }
                )
            except (ValueError, TypeError, AttributeError, OverflowError):
                raise BrainBroError(
                    "Invalid local queue record.", code=ErrorCode.LOCAL_STATE_UNAVAILABLE
                ) from None
        return entries

    def queue_summary(self, *, offset=0, limit=20):
        with self.transaction() as db:
            entries = self._entries(db, offset, limit + 1)
            return {
                "items": entries[:limit],
                "next_offset": offset + limit if len(entries) > limit else None,
            }

    def pending(self):
        with self.transaction() as db:
            return db.execute("SELECT COUNT(*) FROM queue").fetchone()[0]

    def sync_status(self):
        with self.transaction() as db:
            pending = db.execute("SELECT COUNT(*) FROM queue").fetchone()[0]
            head = self._entries(db, 0, 1)
            return pending, head[0] if head else None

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
                if row is not None:
                    db.execute(
                        "UPDATE queue SET attempt_count=attempt_count+1, last_attempt_at=? WHERE seq=?",
                        (time.time(), row[0]),
                    )
            if row is None:
                return False
            seq, operation, payload, unhide = row
            try:
                try:
                    value = json.loads(payload)
                except (ValueError, TypeError):
                    raise reconciliation() from None
                if not isinstance(value, dict) or value.get("protocol") != 2:
                    raise reconciliation()
                result = send(operation, value)
                if result.get("applied") is not True:
                    raise BrainBroError(
                        "BrainBro did not acknowledge the operation.",
                        code=ErrorCode.INVALID_RESPONSE,
                    )
                with self.transaction() as db:
                    self._finish(db, seq, operation, value, unhide, result)
            except BrainBroError as exc:
                with self.transaction() as db:
                    db.execute(
                        "UPDATE queue SET last_error=? WHERE seq=? AND operation=?",
                        (exc.code.value, seq, operation),
                    )
                raise
            return True
        except OSError:
            raise BrainBroError(
                "BrainBro replay lock is unavailable.", code=ErrorCode.LOCAL_STATE_UNAVAILABLE
            ) from None
        finally:
            os.close(descriptor)
