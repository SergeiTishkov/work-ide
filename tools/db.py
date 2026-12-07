"""
The SQLite knowledge base shared by every identity: data/workide.sqlite.

WHY SQLITE, AND NOT THE JSON FILES IT REPLACES
----------------------------------------------
Two writers touch the vacancy base: the pipeline, and the desktop app
recording a person's feedback on a vacancy. With one JSON file of 150 MB, every
click in the app meant rewriting the whole file, possibly while the pipeline
was rewriting it too, and one of the two would silently lose. SQLite gives each
writer its own columns inside one transactional file, so neither can overwrite
the other (the column ownership is written down in schemas/db.sql).

WHY ONE BASE FOR EVERY IDENTITY
-------------------------------
A vacancy is the same posting whoever looks at it; only its score, its class
and the person's answer depend on the identity. Since 2026-10-05 the facts
live once (`vacancies`) and the rest per identity (`vacancy_identity`), so a
vacancy fetched for one search is scored for every search.

The rest of the code did not have to change: load_vacancies() returns a plain
dict keyed by id — the facts with the active identity's `computed` and
`duplicate_of` on top — and save_vacancies() takes one and splits it again.

The schema lives in schemas/db.sql, shared with the app's tests.
"""
from __future__ import annotations

import json
import sqlite3
import sys
import unicodedata
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Iterator, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

# 8: one base for every identity. The per-identity files of versions 1-7 are
# not upgraded in place: tools/merge_shared_base.py merged them once.
SCHEMA_VERSION = 12
SCHEMA_PATH = common.ROOT / "schemas" / "db.sql"

# How long a writer waits for another writer's transaction before giving up.
# The pipeline's largest transaction (saving the whole base) takes seconds.
BUSY_TIMEOUT_MS = 60_000

FEEDBACK_STATUSES = ("new", "applied", "rejected", "bugged", "expired",
                     "contacted", "interview", "awaiting_final", "awaiting_offer",
                     "declined", "offered", "started")

# The keys of a loaded record that belong to the identity, not to the vacancy.
PER_IDENTITY_KEYS = ("computed", "duplicate_of")

# Copied onto a record for one scoring pass (kb.attach_company_reputation);
# the company table is where they live. `_feedback`: the person's answer when
# it is not "new" (load_vacancies), for kb.mark_duplicates.
TRANSIENT_KEYS = ("_company_reputation", "_company_intel", "_ai_screen", "_feedback")


class SchemaVersionError(RuntimeError):
    """The database was created by a different version of the schema."""


def db_path() -> Path:
    return common.DB_PATH


def exists() -> bool:
    return db_path().exists()


def identity() -> str:
    common.require_identity()
    return common.ACTIVE_IDENTITY


def _to_9(conn: sqlite3.Connection) -> None:
    """A market's name in every language its configuration gives (2026-10-06).
    Older selections keep NULL and are shown by their English name."""
    columns = {row[1] for row in conn.execute("PRAGMA table_info(selection_segments)")}
    if "names" not in columns:
        with conn:
            conn.execute("ALTER TABLE selection_segments ADD COLUMN names TEXT")


def _to_10(conn: sqlite3.Connection) -> None:
    """Which market holds the whole shortlist: the app's "all markets" row
    (2026-10-07). Older selections did not record it; there it is the market
    holding every vacancy of a selection with more than one market, the last
    such one when several do (the configuration lists it last)."""
    columns = {row[1] for row in conn.execute("PRAGMA table_info(selection_segments)")}
    with conn:
        if "everything" not in columns:
            conn.execute("ALTER TABLE selection_segments "
                         "ADD COLUMN everything INTEGER NOT NULL DEFAULT 0")
        rows = conn.execute("""
            SELECT s.selection_id, s.slug, s.position,
                   (SELECT COUNT(*) FROM selection_items i
                    WHERE i.selection_id = s.selection_id AND i.segment = s.slug) AS held,
                   (SELECT COUNT(DISTINCT vacancy_id) FROM selection_items i
                    WHERE i.selection_id = s.selection_id) AS total,
                   (SELECT COUNT(*) FROM selection_segments o
                    WHERE o.selection_id = s.selection_id) AS markets
            FROM selection_segments s""").fetchall()
        chosen = {}
        for selection_id, slug, position, held, total, markets in rows:
            if markets > 1 and total and held == total:
                if selection_id not in chosen or position > chosen[selection_id][1]:
                    chosen[selection_id] = (slug, position)
        conn.executemany(
            "UPDATE selection_segments SET everything = 1 WHERE selection_id = ? AND slug = ?",
            ((selection_id, slug) for selection_id, (slug, _) in chosen.items()))


def _to_11(conn: sqlite3.Connection) -> None:
    """An identity can be turned off (2026-10-20): identities.active."""
    columns = {row[1] for row in conn.execute("PRAGMA table_info(identities)")}
    if "active" not in columns:
        with conn:
            conn.execute("ALTER TABLE identities ADD COLUMN active INTEGER NOT NULL DEFAULT 1")


def _to_12(conn: sqlite3.Connection) -> None:
    """What the person wrote when they applied (2026-11-20, task 0131):
    vacancy_identity.applied_comment. Earlier applications have NULL."""
    columns = {row[1] for row in conn.execute("PRAGMA table_info(vacancy_identity)")}
    if "applied_comment" not in columns:
        with conn:
            conn.execute("ALTER TABLE vacancy_identity ADD COLUMN applied_comment TEXT")


# version reached -> the step that reaches it. Version 8 started the shared
# base afresh.
MIGRATIONS: dict = {9: _to_9, 10: _to_10, 11: _to_11, 12: _to_12}


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    row = conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
    if row is None:
        with conn:
            conn.execute("INSERT INTO meta (key, value) VALUES ('schema_version', ?)",
                         (str(SCHEMA_VERSION),))
        return
    version = int(row[0])
    if version > SCHEMA_VERSION:
        raise SchemaVersionError(
            f"the database has schema version {row[0]}, newer than this code "
            f"({SCHEMA_VERSION}); update the code before using it."
        )
    while version < SCHEMA_VERSION:
        version += 1
        step = MIGRATIONS.get(version)
        if step is None:
            raise SchemaVersionError(
                f"the database has schema version {row[0]} and there is no step to "
                f"version {version}: a base from before the shared one (version 8) is "
                "merged by tools/merge_shared_base.py, not upgraded in place.")
        step(conn)
        with conn:
            conn.execute("UPDATE meta SET value = ? WHERE key = 'schema_version'",
                         (str(version),))


def connect(path: Optional[Path] = None) -> sqlite3.Connection:
    """Opens (creating if needed) the database and applies the schema."""
    path = path or db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=BUSY_TIMEOUT_MS / 1000)
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.create_function("fold", 1, fold, deterministic=True)
    ensure_schema(conn)
    return conn


def fold(text):
    """The SQL function fold(text) the text filter compares with (WORDS in
    schemas/queries.sql; app/main/fold.js is the app's copy): lower case in
    every alphabet, accents dropped. Lower case first: "İ" lowers to "i" plus
    a dot mark, which the second step drops."""
    if text is None:
        return None
    return "".join(c for c in unicodedata.normalize("NFKD", str(text).lower())
                   if not unicodedata.category(c).startswith("M"))


@contextmanager
def session(path: Optional[Path] = None) -> Iterator[sqlite3.Connection]:
    """A connection that is committed on success and always closed."""
    with closing(connect(path)) as conn:
        with conn:
            yield conn


def dumps(value) -> str:
    return json.dumps(value, ensure_ascii=False)


def now_iso() -> str:
    """The one timestamp format of the base: seconds, "+00:00". Feedback and
    review times are compared as strings, so every writer — the app included
    (store.js nowIso) — must agree on it."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def ensure_identity(conn: sqlite3.Connection, prefix: Optional[str] = None,
                    display_name: Optional[str] = None) -> str:
    """The identity's row, created on first use; the display name refreshed
    when given. Returns the prefix."""
    prefix = prefix or identity()
    conn.execute("INSERT INTO identities (id, display_name, created_at) VALUES (?, ?, ?) "
                 "ON CONFLICT(id) DO NOTHING", (prefix, display_name, now_iso()))
    if display_name is not None:
        conn.execute("UPDATE identities SET display_name = ? WHERE id = ?",
                     (display_name, prefix))
    return prefix


def set_identity_active(conn: sqlite3.Connection, prefix: str, active: bool) -> None:
    """identities.active: nothing collects for an identity turned off
    (identity.skip_if_inactive)."""
    from selections import load_queries   # the app's own statement, one text for both
    conn.execute(load_queries()["set_identity_active"],
                 {"identity": prefix, "at": now_iso(), "active": 1 if active else 0})


# --- Vacancies and companies ------------------------------------------------

def split_record(record: dict) -> tuple:
    """(facts, computed, duplicate_of) of one loaded record."""
    facts = {k: v for k, v in record.items()
             if k not in PER_IDENTITY_KEYS and k not in TRANSIENT_KEYS}
    return facts, record.get("computed"), record.get("duplicate_of")


def join_record(data: str, computed: Optional[str], duplicate_of: Optional[str]) -> dict:
    record = json.loads(data)
    if computed is not None:
        record["computed"] = json.loads(computed)
    if duplicate_of is not None:
        record["duplicate_of"] = duplicate_of
    return record


def any_from_source(source: str) -> bool:
    """Whether the base holds a vacancy of `source`, without loading it (the
    LinkedIn run's window, before it waits for the base)."""
    if not exists():
        return False
    with session() as conn:
        return conn.execute("SELECT 1 FROM vacancies WHERE json_extract(data, '$.source') = ? LIMIT 1",
                            (source,)).fetchone() is not None


def count_vacancies() -> int:
    """How many vacancies the base holds (the count of the load's bar)."""
    if not exists():
        return 0
    with session() as conn:
        return conn.execute("SELECT COUNT(*) FROM vacancies").fetchone()[0]


def load_vacancies(ids: Optional[Iterable[str]] = None, tick=None) -> dict:
    """Every vacancy in the base, keyed by id, with the active identity's
    verdict on it. A vacancy the identity has not scored yet comes without
    `computed`. A missing database reads as empty — reading must not create
    files (tests and fresh identities rely on that).

    `ids`: only those vacancies, the ones the base holds (the LinkedIn run's
    merge of one pair, task 0153: its own vacancies, not 200 000).
    `tick`: called for each vacancy read (a progress.Progress, task 0155)."""
    prefix = identity()
    if not exists():
        return {}
    with session() as conn:
        only = ""
        if ids is not None:
            conn.execute("CREATE TEMP TABLE IF NOT EXISTS wanted_ids (id TEXT PRIMARY KEY)")
            conn.execute("DELETE FROM wanted_ids")
            conn.executemany("INSERT OR IGNORE INTO wanted_ids (id) VALUES (?)", ((i,) for i in ids))
            only = " AND {col} IN (SELECT id FROM wanted_ids)"
        rows = conn.execute(
            "SELECT v.id, v.data, vi.computed, vi.duplicate_of FROM vacancies v "
            "LEFT JOIN vacancy_identity vi ON vi.vacancy_id = v.id AND vi.identity_id = ?"
            + (" WHERE 1" + only.format(col="v.id") if only else ""),
            (prefix,))
        records = {}
        for vid, data, computed, dup in rows:
            records[vid] = join_record(data, computed, dup)
            if tick is not None:
                tick()
        # The copy the person answered stays the one shown (kb.mark_duplicates).
        for vid, status in conn.execute(
                "SELECT vacancy_id, feedback_status FROM vacancy_identity "
                "WHERE identity_id = ? AND feedback_status != 'new'" + only.format(col="vacancy_id"),
                (prefix,)):
            if vid in records:
                records[vid]["_feedback"] = status
        # The cheap model's answers (tools/ai_screen.py), for score.py to read.
        for vid, th, bh, result in conn.execute(
                "SELECT vacancy_id, text_hash, brief_hash, result FROM ai_screens WHERE identity_id = ?"
                + only.format(col="vacancy_id"),
                (prefix,)):
            if vid in records:
                try:
                    records[vid]["_ai_screen"] = {**json.loads(result), "text_hash": th, "brief_hash": bh}
                except json.JSONDecodeError:
                    pass
        return records


def load_vacancy(vacancy_id: str) -> Optional[dict]:
    """One vacancy as load_vacancies() gives it (verdict, answer, screening
    answer), without reading the whole base; None when it is not there."""
    prefix = identity()
    if not exists():
        return None
    with session() as conn:
        row = conn.execute(
            "SELECT v.data, vi.computed, vi.duplicate_of, vi.feedback_status FROM vacancies v "
            "LEFT JOIN vacancy_identity vi ON vi.vacancy_id = v.id AND vi.identity_id = ? "
            "WHERE v.id = ?", (prefix, vacancy_id)).fetchone()
        if row is None:
            return None
        record = join_record(row[0], row[1], row[2])
        if row[3] and row[3] != "new":
            record["_feedback"] = row[3]
        screen = conn.execute(
            "SELECT text_hash, brief_hash, result FROM ai_screens "
            "WHERE identity_id = ? AND vacancy_id = ?", (prefix, vacancy_id)).fetchone()
        if screen:
            try:
                record["_ai_screen"] = {**json.loads(screen[2]), "text_hash": screen[0],
                                        "brief_hash": screen[1]}
            except json.JSONDecodeError:
                pass
        return record


SAVE_CHUNK = 5000


def save_vacancies(vacancies: dict, tick=None) -> None:
    """Upserts the facts and the active identity's verdict, in one
    transaction. The feedback columns belong to the app and are never touched
    here; rows are never deleted, the pipeline has never removed a vacancy
    from the base. `tick(n)`: told of every SAVE_CHUNK vacancies written (a
    progress.Progress over len(vacancies), task 0155)."""
    prefix = identity()
    facts_rows, verdict_rows = [], []
    for vid, record in vacancies.items():
        facts, computed, duplicate_of = split_record(record)
        facts_rows.append((vid, dumps(facts)))
        c = computed or {}
        verdict_rows.append((prefix, vid, dumps(computed) if computed is not None else None,
                             c.get("score"), c.get("classification"), duplicate_of))
    with session() as conn:
        ensure_identity(conn, prefix)
        for at in range(0, len(facts_rows), SAVE_CHUNK):
            conn.executemany(
                "INSERT INTO vacancies (id, data) VALUES (?, ?) "
                "ON CONFLICT(id) DO UPDATE SET data = excluded.data", facts_rows[at:at + SAVE_CHUNK])
            conn.executemany(
                "INSERT INTO vacancy_identity (identity_id, vacancy_id, computed, score, class, "
                "duplicate_of) VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(identity_id, vacancy_id) DO UPDATE SET computed = excluded.computed, "
                "score = excluded.score, class = excluded.class, "
                "duplicate_of = excluded.duplicate_of", verdict_rows[at:at + SAVE_CHUNK])
            if tick is not None:
                tick(len(facts_rows[at:at + SAVE_CHUNK]))


def load_companies() -> dict:
    if not exists():
        return {}
    with session() as conn:
        return {key: json.loads(data)
                for key, data in conn.execute("SELECT key, data FROM companies")}


def save_companies(companies: dict) -> None:
    """Companies are rebuilt whole on every run (kb.build_companies_from_vacancies),
    so the table is replaced whole too.

    A reputation in the table that is newer than the one being saved is kept:
    the app's "Collect reputation" (tools/reputation_lookup.py) may record one
    while a pipeline that loaded the companies hours ago is still running."""
    with session() as conn:
        for key, data in conn.execute("SELECT key, data FROM companies"):
            stored = (json.loads(data) or {}).get("reputation")
            entry = companies.get(key)
            if not stored or entry is None:
                continue
            mine = entry.get("reputation") or {}
            if (stored.get("checked_at") or "") > (mine.get("checked_at") or ""):
                entry["reputation"] = stored
        conn.execute("DELETE FROM companies")
        conn.executemany("INSERT INTO companies (key, data) VALUES (?, ?)",
                         ((key, dumps(c)) for key, c in companies.items()))
