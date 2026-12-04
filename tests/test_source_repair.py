"""tools/source_repair.py: a broken source repaired by the agent, then
collected (the owner, 2026-12-04, task 0148). The contract checks and the
agent's sessions are stand-ins; nothing reaches the network or `claude`."""
import subprocess

import pytest

import ai_limit
import source_repair
import taskq
import tasks as tasks_tool


def contracts(*statuses):
    """A check() that answers the statuses in turn."""
    answers = list(statuses)
    return lambda source: {"status": answers.pop(0), "detail": "cards: 0 parsed"}


class Doctor:
    def __init__(self, limit=None):
        self.calls, self.limit = [], limit

    def __call__(self, source, attempt, before):
        self.calls.append((source, attempt, list(before)))
        return {"ending": f"attempt {attempt}: the card markup moved", "limit": self.limit, "code": 0}


class Recorder:
    def __init__(self):
        self.tickets, self.queued = [], []

    def ticket(self, source, title, business, comment):
        self.tickets.append((source, title, comment))

    def queue(self, identity, source):
        self.queued.append((identity, source))
        return {"source": 11, "cv_batch": 12, "batch_added": True}


def run(check, doctor=None, rec=None):
    rec = rec or Recorder()
    doctor = doctor or Doctor()
    code = source_repair.repair("ftf", "jobicy", check=check, doctor=doctor,
                                make_ticket=rec.ticket, queue=rec.queue)
    return code, doctor, rec


def test_a_source_repaired_on_the_second_attempt_is_collected():
    code, doctor, rec = run(contracts("broken", "broken", "ok"))
    assert code == 0
    assert [c[1] for c in doctor.calls] == [1, 2]
    assert doctor.calls[1][2] == ["attempt 1: the card markup moved"], "the next attempt hears how the last ended"
    assert rec.queued == [("ftf", "jobicy")] and rec.tickets == []


def test_three_failed_attempts_leave_a_ticket_and_collect_nothing():
    code, doctor, rec = run(contracts("broken", "broken", "broken", "broken"))
    assert code == 1
    assert len(doctor.calls) == source_repair.MAX_ATTEMPTS == 3
    assert rec.queued == []
    [(source, title, comment)] = rec.tickets
    assert "not repaired after 3 attempts" in title and "Attempt 3: attempt 3" in comment


def test_a_source_that_works_again_is_collected_without_a_session():
    code, doctor, rec = run(contracts("ok"))
    assert code == 0 and doctor.calls == [] and rec.queued == [("ftf", "jobicy")]


def test_an_unreachable_source_is_left_to_the_next_collection():
    code, doctor, rec = run(contracts("unreachable"))
    assert code == 0 and doctor.calls == [] and rec.queued == [] and rec.tickets == []


def test_a_blocked_source_is_a_ticket_not_a_repair():
    code, doctor, rec = run(contracts("blocked"))
    assert code == 0 and doctor.calls == [] and rec.queued == []
    assert "refuses anonymous requests" in rec.tickets[0][1]


def test_the_ai_unavailable_puts_the_repair_back(isolated_data_dir, capsys):
    limit = ai_limit.UsageLimit("Failed to authenticate", None, sign_in=True)
    code, doctor, rec = run(contracts("broken"), doctor=Doctor(limit=limit))
    assert code == ai_limit.EXIT_CODE
    assert ai_limit.from_line(capsys.readouterr().out.splitlines()[-1]) is not None, "the queue's mark"
    assert rec.tickets == [] and rec.queued == []


def test_the_prompt_says_nobody_is_there_and_how_the_attempts_ended():
    text = source_repair.doctor_prompt("jobicy", 2, ["the card markup moved"])
    assert "attempt 2 of 3" in text and "ask nothing" in text
    assert "Attempt 1 ended with: the card markup moved" in text


def _stages(tmp_path, monkeypatch):
    for stage in ("0-potential", "1-triage", "2-to-do", "3-done", "4-cancelled"):
        (tmp_path / "tasks" / stage).mkdir(parents=True)
    monkeypatch.setattr(tasks_tool, "TASKS", tmp_path / "tasks")
    monkeypatch.setattr(tasks_tool, "next_number", lambda: "0900")
    calls = []
    git = lambda *args: calls.append(args) or subprocess.CompletedProcess(args, 0, "", "")  # noqa: E731
    return calls, git


def test_the_ticket_goes_to_triage_and_is_committed_alone(tmp_path, monkeypatch):
    calls, git = _stages(tmp_path, monkeypatch)
    path = source_repair.ticket("jobicy", "The source jobicy is not repaired after 3 attempts",
                                "Business.", "Attempt 1: x", git=git, today="2026-12-04", root=tmp_path)
    assert path == tmp_path / "tasks" / "1-triage" / "0900-source-jobicy-not-repaired.md"
    text = path.read_text(encoding="utf-8")
    assert text.startswith("# 0900 The source jobicy is not repaired") and "Scope: tools" in text
    relative = "tasks/1-triage/0900-source-jobicy-not-repaired.md"
    assert calls[0] == ("add", "--", relative)
    assert calls[1][0] == "commit" and calls[1][-2:] == ("--", relative)


def test_a_ticket_still_open_gets_a_dated_comment(tmp_path, monkeypatch):
    import test_tasks

    calls, git = _stages(tmp_path, monkeypatch)
    first = source_repair.ticket("jobicy", "T", "Business.", "First.", git=git, today="2026-12-04", root=tmp_path)
    second = source_repair.ticket("jobicy", "T", "Business.", "Second.", git=git, today="2026-12-11", root=tmp_path)
    assert second == first
    lines = first.read_text(encoding="utf-8").splitlines()
    assert "### Comment 2026-12-11, the repair task" in lines and "Second." in lines
    assert test_tasks.comment_problems(lines) == [], "the comments section of tasks/README.md"
    third = source_repair.ticket("jobicy", "T", "B.", "Third.", git=git, today="2026-12-18", root=tmp_path)
    assert test_tasks.comment_problems(third.read_text(encoding="utf-8").splitlines()) == []


def test_a_repaired_source_queues_its_collection_and_a_batch(isolated_data_dir):
    queued = source_repair.queue_collection("ftf", "jobicy")
    with taskq.session() as conn:
        source = taskq.get(conn, queued["source"])
        batch = taskq.get(conn, queued["cv_batch"])
    assert (source["kind"], source["args"], source["title"], source["needs"]) == (
        "source", {"source": "jobicy"}, "jobicy", [])
    assert batch["kind"] == "cv_batch" and batch["after"] == [{"after_id": source["id"], "needs_done": 1}]
