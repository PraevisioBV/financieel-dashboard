-- Exact Online dashboard: local store per client, filled by sync.py.
-- Only what the dashboard needs: no contact details, no descriptions of bank lines.

CREATE TABLE IF NOT EXISTS divisions (
    division     INTEGER PRIMARY KEY,
    name         TEXT,
    currency     TEXT
);

CREATE TABLE IF NOT EXISTS gl_accounts (
    id           TEXT PRIMARY KEY,
    division     INTEGER,
    code         TEXT,
    description  TEXT,
    balance_type TEXT              -- B = balance sheet, W = profit and loss
);

CREATE TABLE IF NOT EXISTS relations (
    id           TEXT PRIMARY KEY,
    division     INTEGER,
    code         TEXT,
    name         TEXT,
    is_supplier  INTEGER
);

CREATE TABLE IF NOT EXISTS transaction_lines (
    id               TEXT PRIMARY KEY,
    division         INTEGER,
    entry_date       TEXT,          -- YYYY-MM-DD
    financial_year   INTEGER,
    financial_period INTEGER,
    gl_account       TEXT,          -- gl_accounts.id
    relation         TEXT,          -- relations.id, may be NULL
    journal_code     TEXT,
    entry_type       INTEGER,       -- 10 = opening balance
    amount_dc        REAL,          -- debit positive, credit negative, in division currency
    invoice_number   INTEGER,
    due_date         TEXT
);
CREATE INDEX IF NOT EXISTS ix_tl_period ON transaction_lines (division, financial_year, financial_period);
CREATE INDEX IF NOT EXISTS ix_tl_gl ON transaction_lines (gl_account);

CREATE TABLE IF NOT EXISTS open_items (
    kind          TEXT,             -- AR or AP
    division      INTEGER,
    relation_code TEXT,
    relation_name TEXT,
    invoice_date  TEXT,
    due_date      TEXT,
    amount_dc     REAL,
    days_overdue  INTEGER
);
CREATE INDEX IF NOT EXISTS ix_oi ON open_items (division, kind);

CREATE TABLE IF NOT EXISTS sync_log (
    started_at   TEXT,
    finished_at  TEXT,
    status       TEXT,              -- ok or error
    detail       TEXT
);
