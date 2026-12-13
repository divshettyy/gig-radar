"""Check the Unicode migration against a temporary database with existing keys."""
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import store


def feeds(root):
    import store
    store.init()
    with closing(sqlite3.connect(store.DB)) as db, db:
        db.execute("DELETE FROM meta")
        db.execute("INSERT INTO seen_keys VALUES (?)", ("historic|position",))
        for i in range(20):
            db.execute("INSERT INTO jobs(id,title,company,url,first_seen) VALUES(?,?,?,?,?)",
                       (str(i), "開発者 " + str(i), "東京", "", 100))
    store.init()
    store.init()
    jobs = [{"id":"b"+str(i),"title":"開発者 "+str(i),"company":"東京"} for i in range(20)]
    duplicates = len(store.upsert_jobs(jobs))
    assert not store.upsert_jobs([dict(id="a",title="position",company="historic")])
    assert len(store.upsert_jobs([dict(id="z",title="designer",company="new")])) == 1
    store.prune(60)
    store.init()
    assert not store.upsert_jobs([dict(id="b",title="position",company="historic")])
    return {"repeated_alerts":duplicates,"tested":20,"retained_old_keys":True}


class MigrationTests(unittest.TestCase):
    def test_archived_keys_and_multilingual_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.object(store, "DB", str(root / "data.db")):
                self.assertEqual(feeds(root)["repeated_alerts"], 0)
