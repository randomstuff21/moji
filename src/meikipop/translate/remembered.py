# meikipop/translate/remembered.py
"""Short translations, kept on this PC so that a menu that was translated once appears at once the next time, also after a restart.

They never leave this PC, and Settings > Downloads can clear them. If the file can't be used, everything works without it."""
import logging
import os
import sqlite3
import threading

from meikipop.utils.paths import paths

logger = logging.getLogger(__name__)

LONGEST = 60    # letters. Menus and names come back, whole sentences hardly ever do
MOST = 20000    # texts, about 3 MB


class RememberedTranslations:
    def __init__(self, path=None):
        self._path = path
        self._lock = threading.Lock()
        self._db = None
        self._broken = False
        self._new = 0  # since the last time that old ones were removed

    def _open(self):
        """The file, or None if it can't be used. Only called with the lock."""
        if self._db or self._broken:
            return self._db
        path = self._path or os.path.join(paths.cache_dir, "translations.db")
        for again in (False, True):
            db = None
            try:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                db = sqlite3.connect(path, timeout=1, check_same_thread=False, isolation_level=None)
                # It can all be translated again, so being quick matters more than surviving a power cut
                db.execute("PRAGMA journal_mode = MEMORY")
                db.execute("PRAGMA synchronous = OFF")
                db.execute("CREATE TABLE IF NOT EXISTS translations (engine TEXT, source TEXT, target TEXT, text TEXT, translation TEXT, "
                           "PRIMARY KEY (engine, source, target, text))")
                db.execute("SELECT * FROM translations LIMIT 1").fetchone()
                self._db = db
                return db
            except (sqlite3.Error, OSError) as e:
                logger.warning(f"The saved translations can't be used: {e}")
                if db:
                    db.close()
                if not again and isinstance(e, sqlite3.DatabaseError) and not isinstance(e, sqlite3.OperationalError):
                    try:
                        os.remove(path)  # damaged: start again
                        continue
                    except OSError:
                        pass
                break
        self._broken = True
        return None

    def _do(self, work, otherwise):
        with self._lock:
            db = self._open()
            if db is None:
                return otherwise
            try:
                return work(db)
            except sqlite3.Error as e:
                logger.warning(f"The saved translations can't be used now: {e}")
                return otherwise

    def get(self, key) -> str:
        """`key` is (engine, source language, target language, text). "" if it isn't known."""
        if len(key[3]) > LONGEST:
            return ""
        row = self._do(lambda db: db.execute(
            "SELECT translation FROM translations WHERE engine = ? AND source = ? AND target = ? AND text = ?", key).fetchone(), None)
        return row[0] if row else ""

    def get_many(self, keys) -> dict:
        """The ones of a whole menu that are known. One question for all of them: each one lets the PC's other work go
        first, and that adds up."""
        found, short = {}, [key for key in dict.fromkeys(keys) if len(key[3]) <= LONGEST]
        for i in range(0, len(short), 200):
            part = short[i:i + 200]
            rows = self._do(lambda db: db.execute(
                "SELECT engine, source, target, text, translation FROM translations WHERE (engine, source, target, text) IN "
                f"(VALUES {', '.join(['(?, ?, ?, ?)'] * len(part))})", [v for key in part for v in key]).fetchall(), [])
            found.update({tuple(row[:4]): row[4] for row in rows})
        return found

    def add(self, found: dict):
        rows = [(*key, translation) for key, translation in found.items()
                if translation and not translation.startswith("⚠") and len(key[3]) <= LONGEST]
        if not rows:
            return

        def work(db):
            db.execute("BEGIN")
            db.executemany("INSERT OR REPLACE INTO translations VALUES (?, ?, ?, ?, ?)", rows)
            self._new += len(rows)
            if self._new > 500:
                self._new = 0
                db.execute("DELETE FROM translations WHERE rowid <= (SELECT MAX(rowid) FROM translations) - ?", (MOST,))
            db.execute("COMMIT")
        self._do(work, None)

    def count(self) -> int:
        return self._do(lambda db: db.execute("SELECT COUNT(*) FROM translations").fetchone()[0], 0)

    def clear(self):
        def work(db):
            db.execute("DELETE FROM translations")
            db.execute("VACUUM")  # so nothing of them is left in the file
        self._do(work, None)

    def close(self):
        with self._lock:
            if self._db:
                self._db.close()
            self._db = None


remembered_translations = RememberedTranslations()
