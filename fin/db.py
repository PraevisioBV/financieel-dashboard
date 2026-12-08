"""App database: clients, users and a log. The financial data of each client is in its own SQLite file
(config.client_db), filled by the nightly sync; nothing financial is stored here."""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS klanten (
    id          INTEGER PRIMARY KEY,
    slug        TEXT UNIQUE NOT NULL,
    naam        TEXT NOT NULL,
    opties      TEXT NOT NULL DEFAULT '[]',   -- JSON list of kpi.OPTIONAL_OVERRIDES keys, e.g. ["618_personeel"]
    aangemaakt  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY,
    email         TEXT UNIQUE NOT NULL COLLATE NOCASE,
    naam          TEXT,                   -- display name: "voornaam achternaam"
    voornaam      TEXT,
    achternaam    TEXT,
    pw_hash       TEXT NOT NULL,
    klant_id      INTEGER REFERENCES klanten(id),   -- NULL for admin (Praevisio)
    rol           TEXT NOT NULL CHECK (rol IN ('admin', 'klant')),
    totp_secret   TEXT,                   -- two-step login on when set
    totp_laatste  INTEGER,                -- last used time step: a code works only once
    laatste_login TEXT,
    aangemaakt    TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS logboek (
    id        INTEGER PRIMARY KEY,
    tijdstip  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    klant_id  INTEGER,
    door      TEXT NOT NULL,
    actie     TEXT NOT NULL,
    betreft   TEXT
);
"""


@contextmanager
def connect():
    """Connection that commits on success, rolls back on error, and is always closed."""
    config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(config.DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def init_db() -> None:
    with connect() as conn:
        conn.executescript(SCHEMA)


def log(conn, klant_id: int | None, door: str, actie: str, betreft: str = "") -> None:
    conn.execute("INSERT INTO logboek (klant_id, door, actie, betreft) VALUES (?,?,?,?)", (klant_id, door, actie, betreft))
