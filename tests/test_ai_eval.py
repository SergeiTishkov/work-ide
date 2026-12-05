"""The eval of the screening model's location answer (tools/ai_eval.py). No
model is called: every test passes a `call` of its own."""
import json

import ai_eval
import ai_screen


def _case(cid, kind, message, hard=False, split="dev"):
    return {"id": cid, "kind": kind, "hard": hard, "split": split, "message": message}


def _answer(verdict, location_ok):
    return {"verdict": verdict, "location_ok": location_ok, "reason": "", "quote": ""}


def test_only_a_reject_for_location_counts_as_removed():
    assert ai_eval.removed(_answer("reject", "no"))
    assert not ai_eval.removed(_answer("reject", "yes")), "a reject on the CV is not the location's"
    assert not ai_eval.removed(_answer("keep", "no")), "score.py drops only a reject"
    assert not ai_eval.removed(None)


def test_the_totals_count_lost_caught_either_and_flips():
    rows = [
        {"id": "k1", "kind": "keep", "hard": True, "repeat": 0, "answer": _answer("reject", "no"), "cost": 0.01},
        {"id": "k1", "kind": "keep", "hard": True, "repeat": 1, "answer": _answer("keep", "yes"), "cost": 0.01},
        {"id": "k2", "kind": "keep", "hard": False, "repeat": 0, "answer": _answer("keep", "yes")},
        {"id": "k2", "kind": "keep", "hard": False, "repeat": 1, "answer": _answer("keep", "unclear")},
        {"id": "r1", "kind": "refuse", "repeat": 0, "answer": _answer("reject", "no")},
        {"id": "r1", "kind": "refuse", "repeat": 1, "answer": _answer("reject", "no")},
        {"id": "e1", "kind": "either", "repeat": 0, "answer": _answer("keep", "unclear")},
        {"id": "e1", "kind": "either", "repeat": 1, "error": "timeout"},
    ]
    t = ai_eval.totals(rows)
    assert (t["lost"], t["lost_pct"], t["lost_hard"]) == ("1/4", 25.0, "1/2")
    assert (t["caught"], t["caught_pct"]) == ("2/2", 100.0)
    assert t["either_removed"] == "0/1"
    assert t["flips"] == 1, "k1 was removed once and kept once"
    assert t["errors"] == 1 and t["answers"] == 7
    assert t["cost_usd"] == 0.02


def test_a_run_sends_the_frozen_message_with_the_prompt_tried(tmp_path):
    prompt = tmp_path / "try.md"
    prompt.write_text("# location rules to try", encoding="utf-8")
    system = ai_screen.system_prompt_text("## Who\nA .NET engineer.", ["english"], prompt=prompt)
    cases = [_case("a", "keep", "title: X\n\ntext:\nRemote worldwide"),
             _case("b", "refuse", "title: Y\n\ntext:\nUS only")]
    seen = []

    def call(system_prompt, text, workdir=None):
        seen.append((system_prompt.read_text(encoding="utf-8"), text))
        if "US only" in text:
            return _answer("reject", "no"), 0.01
        raise RuntimeError("no structured answer")

    rows = ai_eval.run(cases, system, repeat=2, workers=1, call=call)
    assert len(rows) == 4 and len(seen) == 4
    assert all(s.startswith("# location rules to try") and "A .NET engineer." in s for s, _ in seen)
    assert {t for _, t in seen} == {c["message"] for c in cases}
    t = ai_eval.totals(rows)
    assert t["errors"] == 2 and t["caught"] == "2/2" and t["lost"] == "0/0"


def test_cases_are_read_by_split(tmp_path):
    path = tmp_path / "cases.jsonl"
    path.write_text("\n".join(json.dumps(c) for c in (
        _case("a", "keep", "m"), _case("b", "refuse", "m", split="holdout"))), encoding="utf-8")
    assert [c["id"] for c in ai_eval.load_cases(path, "dev")] == ["a"]
    assert [c["id"] for c in ai_eval.load_cases(path, "holdout")] == ["b"]
    assert len(ai_eval.load_cases(path, "all")) == 2
