"""The shared SQLite knowledge base (tools/db.py): the dict contract the rest
of the code relies on, the split between what a vacancy is and what one
identity thinks of it, and column ownership between the pipeline and the app."""
import json
import sqlite3
import threading
import time

import pytest

import common
import db
import kb


def _vacancy(vid, title="Senior .NET Developer", **extra):
    return {"id": vid, "title": title, "company": "Acme",
            "computed": {"score": 50, "classification": "worth_a_look"}, **extra}


def _set_feedback(vid, status, reason=None, identity="ftf"):
    """What the app does — the only other writer of vacancy_identity."""
    column = {"rejected": "rejected_reason", "bugged": "bugged_reason"}.get(status)
    with db.session() as conn:
        conn.execute("UPDATE vacancy_identity SET feedback_status = ?, "
                     "feedback_at = '2026-09-29' WHERE identity_id = ? AND vacancy_id = ?",
                     (status, identity, vid))
        if column:
            conn.execute(f"UPDATE vacancy_identity SET {column} = ? "
                         "WHERE identity_id = ? AND vacancy_id = ?", (reason, identity, vid))


def _feedback(vid, identity="ftf"):
    """The feedback columns of one vacancy, or None when it has none."""
    if not db.exists():
        return None
    with db.session() as conn:
        row = conn.execute(
            "SELECT feedback_status, rejected_reason, bugged_reason FROM vacancy_identity "
            "WHERE identity_id = ? AND vacancy_id = ? AND feedback_status <> 'new'",
            (identity, vid)).fetchone()
    return dict(zip(("status", "rejected_reason", "bugged_reason"), row)) if row else None


def _as(monkeypatch, prefix):
    """Another identity looking at the same base. Only the prefix matters to
    the storage layer; activating a real second identity is what
    test_identity_isolation.py does."""
    monkeypatch.setattr(common, "ACTIVE_IDENTITY", prefix)


def test_vacancies_round_trip_unchanged(isolated_data_dir):
    vacancies = {
        "a1": _vacancy("a1", title="\u0420\u0430\u0437\u0440\u0430\u0431\u043e\u0442\u0447\u0438\u043a .NET", tags=["market:uk"]),
        "b2": _vacancy("b2", salary_raw=None, remote=True, duplicate_of="a1"),
    }
    kb.save_vacancies(vacancies)
    assert kb.load_vacancies() == vacancies


def test_some_vacancies_are_loaded_by_their_ids_with_their_verdicts(isolated_data_dir):
    """Task 0153: a LinkedIn pair's merge loads its own vacancies only."""
    kb.save_vacancies({vid: _vacancy(vid) for vid in ("a1", "b2", "c3")})
    _set_feedback("b2", "rejected", "on-site")
    some = kb.load_vacancies({"b2", "c3", "zz"})
    assert set(some) == {"b2", "c3"}
    assert some == {vid: v for vid, v in kb.load_vacancies().items() if vid in ("b2", "c3")}
    assert kb.load_vacancies(set()) == {}


def test_the_vacancy_is_stored_once_and_the_verdict_per_identity(isolated_data_dir):
    kb.save_vacancies({"a1": _vacancy("a1", _company_reputation={"overall_rating": 4})})
    with db.session() as conn:
        data = json.loads(conn.execute("SELECT data FROM vacancies").fetchone()[0])
        verdict = conn.execute(
            "SELECT identity_id, score, class, json_extract(computed, '$.score') "
            "FROM vacancy_identity").fetchall()
    assert "computed" not in data, "the score belongs to the identity, not the vacancy"
    assert "_company_reputation" not in data, "copied for scoring, kept in companies"
    assert verdict == [("ftf", 50, "worth_a_look", 50)]


def test_another_identity_sees_the_vacancy_but_not_the_verdict(isolated_data_dir, monkeypatch):
    """The owner, 2026-10-05: a vacancy is one entity, its score one per
    identity. A vacancy one identity fetched is there for the next one to
    score; the first one's score and the person's answer are not."""
    kb.save_vacancies({"a1": _vacancy("a1", duplicate_of="zz")})
    _set_feedback("a1", "rejected", "too much travel")

    _as(monkeypatch, "other")
    seen = kb.load_vacancies()
    assert seen["a1"]["title"] == "Senior .NET Developer"
    assert "computed" not in seen["a1"] and "duplicate_of" not in seen["a1"]

    kb.save_vacancies({"a1": {**seen["a1"], "computed": {"score": 80,
                                                         "classification": "hot_lead"}}})
    assert _feedback("a1", identity="other") is None

    _as(monkeypatch, "ftf")
    mine = kb.load_vacancies()["a1"]
    assert mine["computed"]["score"] == 50 and mine["duplicate_of"] == "zz"
    assert _feedback("a1")["rejected_reason"] == "too much travel"


def test_a_fact_learned_under_one_identity_is_there_for_the_other(isolated_data_dir, monkeypatch):
    kb.save_vacancies({"a1": _vacancy("a1")})
    _as(monkeypatch, "other")
    record = kb.load_vacancies()["a1"]
    record["description_text"] = "The page, read once."
    kb.save_vacancies({"a1": record})
    _as(monkeypatch, "ftf")
    assert kb.load_vacancies()["a1"]["description_text"] == "The page, read once."


def test_load_and_save_count_the_vacancies_for_the_bar(isolated_data_dir, monkeypatch):
    """Task 0155: the load and the save of the base (40 s to 7 minutes)
    show how far they are: the load per vacancy, the save per chunk."""
    import db
    monkeypatch.setattr(db, "SAVE_CHUNK", 2)
    vacancies = {f"v{i}": _vacancy(f"v{i}") for i in range(5)}
    saved = []
    kb.save_vacancies(vacancies, tick=saved.append)
    assert saved == [2, 2, 1]
    assert kb.load_vacancies() == vacancies, "the chunks write every vacancy"
    assert kb.count_vacancies() == 5
    loaded = []
    kb.load_vacancies(tick=lambda: loaded.append(1))
    assert len(loaded) == 5


def test_companies_round_trip_and_are_replaced_whole(isolated_data_dir):
    kb.save_companies({"acme": {"name": "Acme"}, "old": {"name": "Old"}})
    kb.save_companies({"acme": {"name": "Acme", "notes": "x"}})
    assert kb.load_companies() == {"acme": {"name": "Acme", "notes": "x"}}


def test_missing_database_reads_as_empty_without_creating_it(isolated_data_dir):
    assert kb.load_vacancies() == {}
    assert kb.load_companies() == {}
    assert _feedback("a1") is None
    assert not common.DB_PATH.exists()


def test_save_does_not_overwrite_feedback(isolated_data_dir):
    kb.save_vacancies({"a1": _vacancy("a1")})
    _set_feedback("a1", "bugged", "Java, not .NET")

    kb.save_vacancies({"a1": _vacancy("a1", title="Senior .NET Developer (updated)")})

    assert kb.load_vacancies()["a1"]["title"] == "Senior .NET Developer (updated)"
    feedback = _feedback("a1")
    assert feedback["status"] == "bugged"
    assert feedback["bugged_reason"] == "Java, not .NET"


def test_feedback_stays_out_of_vacancy_records(isolated_data_dir):
    """Vacancy records feed the scorer; feedback must not leak into them."""
    kb.save_vacancies({"a1": _vacancy("a1"), "b2": _vacancy("b2")})
    _set_feedback("a1", "rejected", "too much travel")
    assert "feedback" not in kb.load_vacancies()["a1"]
    assert _feedback("a1")["status"] == "rejected" and _feedback("b2") is None


def test_the_answer_is_loaded_for_duplicates_and_never_saved_as_a_fact(isolated_data_dir):
    """kb.mark_duplicates keeps the answered copy; the answer stays the app's."""
    kb.save_vacancies({"a1": _vacancy("a1"), "b2": _vacancy("b2")})
    _set_feedback("a1", "applied")
    records = kb.load_vacancies()
    assert records["a1"]["_feedback"] == "applied" and "_feedback" not in records["b2"]
    kb.save_vacancies(records)
    with db.session() as conn:
        data = conn.execute("SELECT data FROM vacancies WHERE id = 'a1'").fetchone()[0]
    assert "_feedback" not in json.loads(data)


def test_feedback_written_during_a_pipeline_save_is_not_lost(isolated_data_dir):
    kb.save_vacancies({"a1": _vacancy("a1"), "b2": _vacancy("b2")})

    pipeline = db.connect()
    pipeline.execute("BEGIN IMMEDIATE")
    pipeline.execute("UPDATE vacancies SET data = ? WHERE id = 'b2'",
                     (json.dumps({"id": "b2", "title": "changed"}),))

    errors = []

    def app_click():
        try:
            _set_feedback("a1", "applied")
        except Exception as exc:  # noqa: BLE001 — reported through the assert below
            errors.append(exc)

    app = threading.Thread(target=app_click)
    app.start()
    time.sleep(0.3)          # the app is now waiting on the pipeline's lock
    pipeline.commit()
    pipeline.close()
    app.join(timeout=10)

    assert not errors
    assert _feedback("a1")["status"] == "applied"
    assert kb.load_vacancies()["b2"]["title"] == "changed"


def test_schema_rejects_unknown_feedback_status(isolated_data_dir):
    kb.save_vacancies({"a1": _vacancy("a1")})
    with pytest.raises(sqlite3.IntegrityError):
        _set_feedback("a1", "maybe")


def test_schema_version_mismatch_is_refused(isolated_data_dir):
    kb.save_vacancies({"a1": _vacancy("a1")})
    with db.session() as conn:
        conn.execute("UPDATE meta SET value = '999' WHERE key = 'schema_version'")
    with pytest.raises(db.SchemaVersionError):
        kb.load_vacancies()


def test_version_8_gains_the_markets_names_in_other_languages(isolated_data_dir):
    kb.save_vacancies({"a1": _vacancy("a1")})
    with db.session() as conn:
        # The table as version 8 made it (SQLite 3.34 has no DROP COLUMN).
        conn.execute("DROP TABLE selection_segments")
        conn.execute("CREATE TABLE selection_segments (selection_id INTEGER NOT NULL, "
                     "slug TEXT NOT NULL, name TEXT NOT NULL, position INTEGER NOT NULL, "
                     "is_default INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (selection_id, slug))")
        conn.execute("UPDATE meta SET value = '8' WHERE key = 'schema_version'")
    kb.load_vacancies()
    with db.session() as conn:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(selection_segments)")}
        version = conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()[0]
    assert "names" in columns
    assert version == str(db.SCHEMA_VERSION)


def test_version_10_marks_the_market_holding_the_whole_shortlist(isolated_data_dir):
    kb.save_vacancies({"a1": _vacancy("a1"), "b1": _vacancy("b1")})
    with db.session() as conn:
        # The table as version 9 made it, two selections: one with markets
        # (uk and worldwide split "full"), one with a single market.
        conn.execute("DROP TABLE selection_segments")
        conn.execute("CREATE TABLE selection_segments (selection_id INTEGER NOT NULL, "
                     "slug TEXT NOT NULL, name TEXT NOT NULL, names TEXT, position INTEGER NOT NULL, "
                     "is_default INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (selection_id, slug))")
        for selection_id in (1, 2):
            conn.execute("INSERT INTO selections (id, identity_id, run, created_at, kind) "
                         "VALUES (?, ?, ?, '2026-10-01', 'run')", (selection_id, db.identity(), selection_id))
        segments = [(1, "uk", 0), (1, "worldwide", 1), (1, "full", 2), (2, "full", 0)]
        conn.executemany("INSERT INTO selection_segments (selection_id, slug, name, position) "
                         "VALUES (?, ?, ?, ?)", [(s, slug, slug, p) for s, slug, p in segments])
        items = [(1, "uk", "a1"), (1, "worldwide", "b1"), (1, "full", "a1"), (1, "full", "b1"),
                 (2, "full", "a1")]
        conn.executemany("INSERT INTO selection_items (selection_id, segment, vacancy_id, class, "
                         "class_position, section_limit, score, eligibility_rank) "
                         "VALUES (?, ?, ?, 'hot_lead', 0, 15, 50, 1)", items)
        conn.execute("UPDATE meta SET value = '9' WHERE key = 'schema_version'")
    kb.load_vacancies()
    with db.session() as conn:
        rows = conn.execute("SELECT selection_id, slug, everything FROM selection_segments "
                            "ORDER BY selection_id, position").fetchall()
    # a selection of one market has no "all markets" row to stand for
    assert rows == [(1, "uk", 0), (1, "worldwide", 0), (1, "full", 1), (2, "full", 0)]


def test_a_base_from_before_the_shared_one_is_refused_with_the_way_out(isolated_data_dir):
    """Versions 1-7 were one file per identity; they were merged once by a
    script, never upgraded in place — an upgrade could not know which
    identity the rows belong to."""
    kb.save_vacancies({"a1": _vacancy("a1")})
    with db.session() as conn:
        conn.execute("UPDATE meta SET value = '7' WHERE key = 'schema_version'")
    with pytest.raises(db.SchemaVersionError, match="merge_shared_base"):
        kb.load_vacancies()


def test_dump_gives_the_shortlist_with_full_descriptions(isolated_data_dir, capsys):
    """RUNBOOK step 1.5 reads full descriptions; the base is no longer a file
    one can open, so `kb.py dump` is the way in."""
    import argparse

    import yaml

    def shortlisted(vid, cls, score):
        return _vacancy(vid, computed={"score": score, "classification": cls},
                        description_text=f"Full text of {vid}")

    kb.save_vacancies({
        "h": shortlisted("h", "hot_lead", 70),
        "l": shortlisted("l", "long_shot", 30),
        "r": shortlisted("r", "rejected", 0),
        "d": {**shortlisted("d", "hot_lead", 90), "duplicate_of": "h"},
    })
    kb.cmd_dump(argparse.Namespace(id=None, min_class="long_shot"))
    records = yaml.safe_load(capsys.readouterr().out)
    assert [r["id"] for r in records] == ["h", "l"]
    assert records[0]["description_text"] == "Full text of h"

    kb.cmd_dump(argparse.Namespace(id=None, min_class="hot_lead"))
    assert [r["id"] for r in yaml.safe_load(capsys.readouterr().out)] == ["h"]


def test_version_11_gives_every_identity_the_active_flag_on(isolated_data_dir):
    kb.save_vacancies({"a1": _vacancy("a1")})
    with db.session() as conn:
        # The table as version 10 made it.
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute("ALTER TABLE identities RENAME TO identities_new")
        conn.execute("CREATE TABLE identities (id TEXT PRIMARY KEY, display_name TEXT, "
                     "created_at TEXT NOT NULL)")
        conn.execute("INSERT INTO identities SELECT id, display_name, created_at FROM identities_new")
        conn.execute("DROP TABLE identities_new")
        conn.execute("UPDATE meta SET value = '10' WHERE key = 'schema_version'")
    kb.load_vacancies()
    with db.session() as conn:
        rows = conn.execute("SELECT id, active FROM identities").fetchall()
    assert rows == [(db.identity(), 1)]


def test_version_12_gives_the_applications_an_empty_comment(isolated_data_dir):
    kb.save_vacancies({"a1": _vacancy("a1")})
    _set_feedback("a1", "applied")
    with db.session() as conn:
        # The table as version 11 made it (SQLite 3.34 has no DROP COLUMN).
        kept = ", ".join(row[1] for row in conn.execute("PRAGMA table_info(vacancy_identity)")
                         if row[1] != "applied_comment")
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute(f"CREATE TABLE vacancy_identity_11 AS SELECT {kept} FROM vacancy_identity")
        conn.execute("DROP TABLE vacancy_identity")
        conn.execute("ALTER TABLE vacancy_identity_11 RENAME TO vacancy_identity")
        conn.execute("UPDATE meta SET value = '11' WHERE key = 'schema_version'")
    kb.load_vacancies()
    with db.session() as conn:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(vacancy_identity)")}
        version = conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()[0]
        row = conn.execute("SELECT feedback_status, applied_comment FROM vacancy_identity "
                           "WHERE identity_id = 'ftf' AND vacancy_id = 'a1'").fetchone()
    assert "applied_comment" in columns
    assert version == "12" == str(db.SCHEMA_VERSION)
    assert row == ("applied", None)
