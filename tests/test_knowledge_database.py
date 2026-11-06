from data_agent.knowledge.sqlite_store import KnowledgeDatabase
import gc
import hashlib
import pytest


def test_knowledge_database_sets_wal_and_busy_timeout(tmp_path):
    db = KnowledgeDatabase(tmp_path / "knowledge.sqlite3")

    with db.connect() as conn:
        journal_mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
        busy_timeout = conn.execute("PRAGMA busy_timeout").fetchone()[0]

    assert journal_mode.lower() == "wal"
    assert busy_timeout >= 5000


@pytest.mark.parametrize('rollback',[False,True])
def test_completed_database_transaction_cannot_change_a_later_file_snapshot(tmp_path,rollback):
    """A completed metadata operation owns its connection, not later GC."""
    db=KnowledgeDatabase(tmp_path/'knowledge.sqlite3')
    with db.connect() as conn:conn.execute('CREATE TABLE original_values(value INTEGER)')
    conn.close()
    enabled=gc.isenabled();gc.disable()
    def write():
        with db.connect() as conn:
            conn.execute('INSERT INTO original_values VALUES (17)')
            if rollback:raise ValueError('controlled original transaction rollback')
    def files():
        return {p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in tmp_path.iterdir() if p.is_file()}
    try:
        if rollback:
            with pytest.raises(ValueError):write()
        else:write()
        before=files();gc.collect();assert files()==before
        with db.connect() as conn:
            assert [r[0] for r in conn.execute('SELECT value FROM original_values')]==([] if rollback else [17])
    finally:
        if enabled:gc.enable()
