"""Durable session messages and run state in a local SQLite transaction."""
from contextlib import closing, contextmanager
import json
from pathlib import Path
import sqlite3


_UNSET = object()


class StaleHistoryWrite(RuntimeError):
    """The caller no longer owns the canonical revision or active attempt."""


def _database(root: Path) -> Path:
    return root / "session-history.sqlite3"


def _dump(value) -> str:
    return json.dumps(value, default=str, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


@contextmanager
def _read(root):
    path = _database(root)
    if not path.is_file():
        yield None
        return
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as connection:
        connection.execute("BEGIN")
        if connection.execute("PRAGMA user_version").fetchone()[0] == 0:
            yield None
            return
        yield connection


@contextmanager
def _write(root):
    root.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(_database(root), timeout=15)) as connection:
        connection.execute("PRAGMA synchronous=FULL")
        connection.execute("BEGIN IMMEDIATE")
        try:
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                connection.execute("""
                    CREATE TABLE sessions (
                        id TEXT PRIMARY KEY, metadata TEXT NOT NULL
                    )
                """)
                connection.execute("""
                    CREATE TABLE messages (
                        session_id TEXT NOT NULL, ordinal INTEGER NOT NULL, payload TEXT NOT NULL,
                        PRIMARY KEY (session_id, ordinal)
                    ) WITHOUT ROWID
                """)
                connection.execute("""
                    CREATE TABLE runs (
                        session_id TEXT PRIMARY KEY, state TEXT NOT NULL
                    )
                """)
            if version < 2:
                connection.execute("""
                    CREATE TABLE model_context (
                        session_id TEXT PRIMARY KEY, summary TEXT NOT NULL
                    )
                """)
            if version < 3:
                connection.execute("""
                    CREATE TABLE requests (
                        client_key TEXT PRIMARY KEY,
                        session_id TEXT NOT NULL,
                        request_id TEXT NOT NULL UNIQUE,
                        input_sha256 TEXT NOT NULL,
                        state TEXT
                    )
                """)
                connection.execute("PRAGMA user_version=3")
            yield connection
            connection.commit()
        except BaseException:
            connection.rollback()
            raise


def _metadata(connection, session_id):
    row = connection.execute("SELECT metadata FROM sessions WHERE id = ?", (session_id,)).fetchone()
    return json.loads(row[0]) if row and row[0] is not None else None


def read_metadata(root, session_id):
    with _read(root) as connection:
        return _metadata(connection, session_id) if connection is not None else None


def read_history(root, session_id):
    with _read(root) as connection:
        if connection is None or (metadata := _metadata(connection, session_id)) is None:
            return None
        if metadata.get("deleted"):
            return metadata, []
        rows = connection.execute(
            "SELECT payload FROM messages WHERE session_id = ? ORDER BY ordinal", (session_id,)
        )
        return metadata, [json.loads(row[0]) for row in rows]


def read_reply_rows(root, session_id, reply_id):
    with _read(root) as connection:
        if connection is None:
            return []
        rows = connection.execute("""
            SELECT payload FROM messages WHERE session_id = ?
              AND json_extract(payload, '$.reply_id') = ? ORDER BY ordinal
        """, (session_id, reply_id))
        return [json.loads(row[0]) for row in rows]


def read_answer_rows(root, session_id):
    with _read(root) as connection:
        if connection is None or _metadata(connection, session_id) is None:
            return None
        rows = connection.execute("""
            SELECT payload FROM messages WHERE session_id = ?
              AND (json_type(payload, '$.answer_ref') = 'object'
                   OR json_type(payload, '$.canonical_transcript') = 'object') ORDER BY ordinal
        """, (session_id,))
        return [json.loads(row[0]) for row in rows]


def read_model_context(root, session_id):
    with _read(root) as connection:
        if connection is None or connection.execute("PRAGMA user_version").fetchone()[0] < 2:
            return None
        row = connection.execute("SELECT summary FROM model_context WHERE session_id = ?", (session_id,)).fetchone()
        return json.loads(row[0]) if row else None


def save_model_context(root, session_id, summary, expected):
    with _write(root) as connection:
        metadata = _metadata(connection, session_id)
        if (not metadata or metadata.get("deleted")
                or (metadata["history_revision"], metadata["history_sha256"]) != expected):
            raise StaleHistoryWrite("Canonical history changed before saving the model summary.")
        connection.execute("""
            INSERT INTO model_context (session_id, summary) VALUES (?, ?)
            ON CONFLICT (session_id) DO UPDATE SET summary = excluded.summary
        """, (session_id, _dump(summary)))


def append_source_delivery(root, session_id, request_id, history_sha256, reference):
    with _write(root) as connection:
        metadata = _metadata(connection, session_id)
        if (not metadata or metadata.get("deleted")
                or metadata["history_sha256"] != history_sha256):
            raise StaleHistoryWrite("Canonical history changed before saving the closed request proof.")
        checkpoint = metadata.get("source_delivery", {})
        if (not isinstance(checkpoint, dict) or checkpoint.get("request_id") != request_id
                or checkpoint.get("schema") != "source_delivery_checkpoint.v1"
                or not isinstance(checkpoint.get("requests"), list)):
            checkpoint = {"schema": "source_delivery_checkpoint.v1", "request_id": request_id, "requests": []}
        if reference in checkpoint["requests"]:
            return
        checkpoint["requests"].append(reference)
        metadata["source_delivery"] = checkpoint
        connection.execute("UPDATE sessions SET metadata = ? WHERE id = ?", (_dump(metadata), session_id))


def _run(connection, session_id):
    row = connection.execute("SELECT state FROM runs WHERE session_id = ?", (session_id,)).fetchone()
    return json.loads(row[0]) if row else None


def read_run(root, session_id):
    with _read(root) as connection:
        return _run(connection, session_id) if connection is not None else None


def bind_request(root, *, key, session_id, proposed_session, proposed_request, input_sha256):
    with _write(root) as connection:
        row = connection.execute(
            "SELECT session_id, request_id, input_sha256 FROM requests WHERE client_key = ?", (key,)
        ).fetchone()
        if row:
            saved_session, request, saved_input = row
            if (session_id is not None and session_id != saved_session) or input_sha256 != saved_input:
                raise StaleHistoryWrite("The client request key is already bound to a different input.")
            return saved_session, request
        if (_metadata(connection, proposed_session) or {}).get("deleted"):
            raise StaleHistoryWrite("The session has been deleted.")
        connection.execute("INSERT INTO requests VALUES (?, ?, ?, ?, NULL)",
                           (key, proposed_session, proposed_request, input_sha256))
        return proposed_session, proposed_request


def read_request_state(root, session_id, request_id):
    with _read(root) as connection:
        if connection is None or connection.execute("PRAGMA user_version").fetchone()[0] < 3:
            return None
        row = connection.execute(
            "SELECT state FROM requests WHERE session_id = ? AND request_id = ?", (session_id, request_id)
        ).fetchone()
        return json.loads(row[0]) if row and row[0] else None


def _put_run(connection, session_id, state):
    connection.execute("""
        INSERT INTO runs (session_id, state) VALUES (?, ?)
        ON CONFLICT (session_id) DO UPDATE SET state = excluded.state
    """, (session_id, _dump(state)))
    connection.execute("""
        UPDATE requests SET state = ? WHERE session_id = ? AND request_id = ?
          AND (state IS NULL OR json_extract(state, '$.answer_id') IS NULL)
    """, (_dump(state), session_id, state.get("request_id")))


def write_run(root, session_id, state, *, expected_attempt, expected_status=None, expected_request=_UNSET):
    with _write(root) as connection:
        if (_metadata(connection, session_id) or {}).get("deleted"):
            raise StaleHistoryWrite("The session has been deleted.")
        previous = _run(connection, session_id)
        if (previous or {}).get("turn_id") != expected_attempt:
            raise StaleHistoryWrite("The active attempt changed before writing run state.")
        if expected_request is not _UNSET and (previous or {}).get("request_id") != expected_request:
            raise StaleHistoryWrite("The active request changed before writing run state.")
        if expected_status is not None and (previous or {}).get("status") != expected_status:
            raise StaleHistoryWrite("The run status changed before recovery.")
        if (previous and previous.get("turn_id") == state["turn_id"] and previous.get("answer_id")
                and previous.get("status") == "completed"):
            return previous
        _put_run(connection, session_id, state)
        return state


def replace_history(root, session_id, metadata, messages, expected, *, replace_from, completed_run=None):
    with _write(root) as connection:
        previous = _metadata(connection, session_id)
        if previous is not None and previous.get("deleted"):
            raise StaleHistoryWrite("The session has been deleted.")
        if previous is None and metadata.get("forked_from"):
            parent = _metadata(connection, metadata["forked_from"])
            if not parent or parent.get("deleted"):
                raise StaleHistoryWrite("The parent was deleted before saving the branch.")
            boundary = metadata["branch_boundary"]
            if (parent["history_revision"], parent["history_sha256"]) != (
                    boundary["parent_revision"], boundary["parent_sha256"]):
                raise StaleHistoryWrite("The parent history changed before saving the branch.")
        if previous is not None and (previous["history_revision"], previous["history_sha256"]) != expected:
            raise StaleHistoryWrite("Canonical history changed before the SQLite write.")
        if completed_run is not None:
            active = _run(connection, session_id)
            if (not active or active.get("turn_id") != completed_run["turn_id"]
                    or active.get("request_id") != completed_run["request_id"] or active.get("status") != "running"):
                raise StaleHistoryWrite("The attempt no longer owns publication.")
        if previous is not None and "source_delivery" in previous:
            # The closed-request writer can advance without changing the message revision.
            metadata = {**metadata, "source_delivery": previous["source_delivery"]}
        first_changed = replace_from if previous is not None else 0
        if previous is not None and first_changed < previous["message_count"]:
            connection.execute("DELETE FROM messages WHERE session_id = ? AND ordinal >= ?", (session_id, first_changed))
        connection.executemany("INSERT INTO messages VALUES (?, ?, ?)", (
            (session_id, ordinal, _dump(item)) for ordinal, item in enumerate(messages[first_changed:], first_changed)
        ))
        connection.execute("""
            INSERT INTO sessions (id, metadata) VALUES (?, ?)
            ON CONFLICT (id) DO UPDATE SET metadata = excluded.metadata
        """, (session_id, _dump(metadata)))
        if completed_run is not None:
            _put_run(connection, session_id, completed_run)


def mark_deleted(root, session_id, metadata):
    with _write(root) as connection:
        previous = _metadata(connection, session_id) or metadata
        if previous.get("deleted"):
            return False
        connection.execute("""
            INSERT INTO sessions (id, metadata) VALUES (?, ?)
            ON CONFLICT (id) DO UPDATE SET metadata = excluded.metadata
        """, (session_id, _dump({"deleted": True, "forked_from": previous.get("forked_from", "")})))
        connection.execute("DELETE FROM messages WHERE session_id = ?", (session_id,))
        connection.execute("DELETE FROM runs WHERE session_id = ?", (session_id,))
        connection.execute("DELETE FROM model_context WHERE session_id = ?", (session_id,))
        return True
