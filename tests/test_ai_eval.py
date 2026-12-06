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


MESSAGE = ("time-zone window, checked by a program: CET ±3h (daylight saving included): "
           "the person at UTC+4 is inside it\n"
           "title: Senior .NET Engineer\nlocation: Toronto, Canada (Remote)\ntags: ['market:Canada']\n"
           "remote work allowed from (the board says): USA\n\n"
           "text:\nWe hire in Canada only. Hours: CET +/- 3. A plus: Boston-based.")


def _no(kind, words):
    return {"verdict": "reject", "location_ok": "no", "location_limit_kind": kind, "location_limit": words}


def test_a_limit_in_the_posting_words_stands():
    assert ai_screen.location_limit_holds(_no("country_or_region", "We hire in Canada only"), MESSAGE)
    assert ai_screen.location_limit_holds(_no("country_or_region", "We hire in Canada ... only"), MESSAGE)
    assert ai_screen.location_limit_holds(
        _no("country_or_region", "remote work allowed from (the board says): USA"), MESSAGE)


def test_the_program_lifts_a_no_that_is_not_a_limit():
    assert not ai_screen.location_limit_holds(_no("preference", "Boston-based"), MESSAGE)
    assert not ai_screen.location_limit_holds(_no("place_named", "Toronto"), MESSAGE)
    assert not ai_screen.location_limit_holds(_no("country_or_region", "Toronto, Canada (Remote)"), MESSAGE), \
        "the location field alone is a place named"
    assert not ai_screen.location_limit_holds(_no("country_or_region", "market:Canada"), MESSAGE)
    assert not ai_screen.location_limit_holds(_no("country_or_region", "US persons only"), MESSAGE), \
        "words that are not in the posting"
    assert not ai_screen.location_limit_holds(_no("country_or_region", ""), MESSAGE)
    assert not ai_screen.location_limit_holds(_no("time_zone", "Hours: CET +/- 3"), MESSAGE), \
        "the program found the person inside the window"


GEORGIA = {"utc_offset": 4, "reaches": ["anywhere", "worldwide", "europe", "emea", "georgia"],
           "regions": ["europe", "emea", "georgia"]}


def test_the_board_list_is_a_limit_only_without_the_person_s_region():
    europe = MESSAGE.replace("(the board says): USA", "(the board says): Europe,  Ukraine")
    board = "remote work allowed from (the board says): Europe, Ukraine"
    assert not ai_screen.location_limit_holds(_no("country_or_region", board), europe, GEORGIA)
    usa = "remote work allowed from (the board says): USA"
    assert ai_screen.location_limit_holds(_no("place_named", usa), MESSAGE, GEORGIA), \
        "a list without the person's region holds, whatever kind the model named"


def test_hours_the_person_can_keep_are_not_a_limit():
    def tz(words):
        text = MESSAGE.split("\n", 1)[1] + " " + words
        return ai_screen.location_limit_holds(_no("time_zone", words), text, GEORGIA)
    assert not tz("with the ability to operate in GMT and GMT+1 timezones")
    assert not tz("overlap 4 h with Eastern Time (UTC-05:00)")
    assert not tz("Ability to overlap at least 4 hours daily with GMT+7")
    assert tz("your local time within about one hour of ET")
    assert tz("Must work US hours")
    assert tz("EST/CST Based")
    assert not tz("some working-hour overlap with U.S. Pacific Time"), "their morning is the person's evening"
    assert tz("overlap with Hawaii time (UTC-10)")
    assert not tz("working in alignment with our Saudi Arabia schedule (9:00 AM to 5:00 PM)")
    assert not tz("covering the US evening shift of 10PM – 6AM EST"), "07:00-15:00 for the person"
    assert tz("working 9am-5pm EST"), "18:00-02:00 for the person"
    assert tz("a shift of 8:00 AM to 4:00 PM PST")


def test_exclusions_benefits_and_the_text_against_the_board():
    context = {**GEORGIA, "country": "georgia"}
    text = MESSAGE + " We are unable to process applications from candidates located in Belarus or Russia."

    def holds(kind, words, message=text):
        return ai_screen.location_limit_holds(_no(kind, words), message, context)
    assert not holds("work_authorization",
                     "We are unable to process applications from candidates located in Belarus or Russia")
    assert holds("work_authorization", "We hire in Canada only"), "a limit beside it still holds"
    assert not holds("payroll_benefits", "401k for our US employees", text + " 401k for our US employees")
    usa_board = text.replace("(the board says): USA", "(the board says): Bulgaria,  Poland,  UK")
    board = "remote work allowed from (the board says): Bulgaria, Poland, UK"
    assert holds("country_or_region", board, usa_board)
    assert not holds("country_or_region", board, usa_board + " It can be executed from anywhere in Europe.")


def test_an_answer_without_the_limit_fields_keeps_its_no():
    assert ai_screen.location_limit_holds({"verdict": "reject", "location_ok": "no"}, MESSAGE)
    assert not ai_screen.location_limit_holds({"verdict": "reject", "location_ok": "unclear"}, MESSAGE)


def test_the_totals_apply_the_program_check():
    rows = [{"id": "k", "kind": "keep", "repeat": 0, "answer": _no("preference", "Boston-based")},
            {"id": "r", "kind": "refuse", "repeat": 0, "answer": _no("country_or_region", "We hire in Canada only")}]
    no_board = MESSAGE.replace("remote work allowed from (the board says): USA\n", "")
    t = ai_eval.totals(rows, {"k": no_board, "r": no_board})
    assert t["lost"] == "0/1" and t["caught"] == "1/1"
    t = ai_eval.totals(rows, {"k": MESSAGE, "r": no_board})
    assert t["lost"] == "1/1", "the board's list without the person's place refuses whatever the model said"


def test_the_program_refuses_a_limit_in_the_posting_s_own_words():
    context = {**GEORGIA, "country": "georgia"}

    def limit(text, board=None):
        head = "title: Senior .NET Engineer\nlocation: London\n"
        if board is not None:
            head += f"remote work allowed from (the board says): {board}\n"
        found = ai_screen.stated_limit(head + "\ntext:\n" + text, context)
        return found and found["rule"]
    assert limit("A remote role.", board="Brazil") == "board_list"
    assert not limit("A remote role.", board="Europe,  Ukraine"), "the person's region"
    assert not limit("Work from anywhere in the world.", board="USA"), "words of hiring abroad"
    assert not limit("Remote from anywhere in Europe.", board="Poland"), "the text opens the region"
    assert limit("Contract, Inside IR35, remote.") == "inside_ir35"
    assert not limit("Inside or outside IR35, remote.")
    assert limit("Remote - SC Eligible. Lead engineer.") == "clearance"
    assert limit("You must hold active DV clearance.") == "clearance"
    assert not limit("SC clearance not required.")
    assert limit("A remote-first company, working across the UK.") is None, "not 'remote ... across'"
    assert limit("Remote-first working across the UK.") == "remote_in_country"
    assert limit("This is a remote role in Canada.") == "remote_in_country"
    assert not limit("Remote in the US or Europe.")
    assert not limit("Remote within Georgia."), "the person's country: mostly the US state"
    assert not limit("Remote across the UK preferred.")
    assert not limit("Remote across the UK; we hire internationally through Deel.")
    assert not limit("Remote in US time zones.")


def test_a_quote_asking_the_person_to_be_somewhere_is_a_limit_whatever_its_kind():
    text = MESSAGE + " This remote role will be based in the East US (EST). We are based in Austin."
    assert ai_screen.location_limit_holds(
        _no("place_named", "This remote role will be based in the East US (EST)"), text)
    assert not ai_screen.location_limit_holds(_no("place_named", "We are based in Austin"), text)


def test_a_quote_of_two_sentences_is_found_sentence_by_sentence():
    text = MESSAGE + " Remote-first flexibility: work remotely from Canada."
    two = "We hire in Canada only. Remote-first flexibility: work remotely from Canada"
    assert ai_screen.location_limit_holds(_no("country_or_region", two), text)
