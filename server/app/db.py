"""SQLite en modo WAL. Una conexión corta por operación: sirve desde cualquier hilo.

Con synchronous=NORMAL un corte de energía no daña la base; como mucho pierde la
última transacción. El cursor del historial va en la MISMA transacción que las
filas, así que lo perdido se vuelve a pedir al ESP32.
"""
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

# Cada elemento sube user_version en 1. No editar los ya publicados: agregar.
MIGRATIONS = (
    """
    CREATE TABLE readings (
        ts INTEGER NOT NULL,          -- inicio de la ventana de 5 min, epoch UTC
        channel_id TEXT NOT NULL,
        t REAL, h REAL, bat INTEGER, rssi INTEGER,
        ok INTEGER NOT NULL,
        PRIMARY KEY (ts, channel_id)  -- también es el índice por ts
    ) WITHOUT ROWID;
    CREATE TABLE forecast (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        fetched_at INTEGER NOT NULL,
        data TEXT NOT NULL
    );
    CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
    """,
)


class Database:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as con:
            con.execute("PRAGMA journal_mode=WAL")
            version = con.execute("PRAGMA user_version").fetchone()[0]
            for number, script in enumerate(MIGRATIONS[version:], version + 1):
                con.executescript(f"BEGIN;{script};PRAGMA user_version={number};COMMIT;")

    @contextmanager
    def connect(self):
        """Transacción: confirma al salir, deshace si hay excepción."""
        con = sqlite3.connect(self.path, timeout=10)
        try:
            con.execute("PRAGMA synchronous=NORMAL")
            with con:
                yield con
        finally:
            con.close()

    def get_meta(self, key, default=None):
        with self.connect() as con:
            row = con.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return default if row is None else json.loads(row[0])

    def set_meta(self, **values):
        with self.connect() as con:
            _put_meta(con, values)

    def add_readings(self, rows, **meta):
        """rows: (ts, channel_id, t, h, bat, rssi, ok). Las repetidas se ignoran."""
        with self.connect() as con:
            con.executemany("INSERT OR IGNORE INTO readings VALUES (?,?,?,?,?,?,?)", rows)
            _put_meta(con, meta)

    def save_forecast(self, fetched_at, data):
        with self.connect() as con:
            con.execute("INSERT OR REPLACE INTO forecast VALUES (1,?,?)",
                        (fetched_at, json.dumps(data, ensure_ascii=False)))

    def load_forecast(self):
        with self.connect() as con:
            row = con.execute("SELECT fetched_at, data FROM forecast").fetchone()
        return None if row is None else (row[0], json.loads(row[1]))

    def stats(self):
        with self.connect() as con:
            count, first, last = con.execute(
                "SELECT COUNT(*), MIN(ts), MAX(ts) FROM readings").fetchone()
        files = (self.path, self.path.with_name(self.path.name + "-wal"))
        size = sum(f.stat().st_size for f in files if f.exists())
        return {"readings": count, "first_ts": first, "last_ts": last, "size_kb": size // 1024}


def _put_meta(con, values):
    con.executemany("INSERT OR REPLACE INTO meta VALUES (?,?)",
                    [(k, json.dumps(v, ensure_ascii=False)) for k, v in values.items()])
