#!/usr/bin/env python3
"""
A broken source repaired by the agent and collected once it works again (the
owner, 2026-12-04, task 0148).

python tools/source_repair.py --identity sharp --source jobicy

A collection's top run checks every source's live contract and queues this
for each one that is broken (pipeline.py queue_repairs), as a task of the
queue ("repair", tools/taskq.py). The loop is here, in Python; the agent is
called only for the repair itself:

  1. the contract is checked. ok: the source is collected (4). unreachable:
     the network today, nothing to repair; the next collection checks again.
     blocked: the source refuses anonymous requests; no code repairs that,
     so a ticket in triage says it (3);
  2. broken: a session of `claude -p "/source-doctor <source>"`, then the
     contract again, up to MAX_ATTEMPTS sessions; each one is told how the
     ones before it ended;
  3. still broken after the last: a ticket in tasks/1-triage, or a dated
     comment on the ticket of this source still open, committed alone;
  4. ok: the source's own collection is queued (`pipeline.py --source`, the
     top run's processing of what it brings), and a CV/CL batch after it,
     so a week of its vacancies does not wait for the next collection.

The AI unavailable during a session (the usage limit, a failed sign-in):
the tool prints ai_limit's mark and exits with ai_limit.EXIT_CODE, and the
queue puts the repair back until the AI answers (tools/taskd.py).
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Callable, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ai_limit  # noqa: E402
import common  # noqa: E402

MAX_ATTEMPTS = 3
# One session: a repair measures the source before and after; 2-3 hours
# leaves room for that, as the collection's session had (taskd.AGENT_ENV).
SESSION_SECONDS = 3 * 3600
SEPARATOR = "_" * 72


def say(text: str) -> None:
    print(f"[{datetime.now():%H:%M:%S}] {text}", flush=True)


def check(source: str) -> dict:
    import source_contract
    return source_contract.check_source(source)


def doctor_prompt(source: str, attempt: int, before: List[str]) -> str:
    """What the session is told besides the skill: that nobody is there to
    ask, and how the attempts before it ended."""
    lines = [
        f"This session was started by the task queue (tools/source_repair.py) to repair the source "
        f"'{source}', attempt {attempt} of {MAX_ATTEMPTS}. No person follows it: ask nothing, "
        f"decide as the source-doctor skill says, and publish a repair the skill's way "
        f"(a task, then tools/source_doctor.py publish). The tool checks the source's contract "
        f"after this session. End with one paragraph: what changed at the source, what was "
        f"repaired, or why it could not be repaired within the source's scope."]
    for number, ending in enumerate(before, 1):
        lines.append(f"Attempt {number} ended with: {ending[:1500]}")
    return "\n\n".join(lines)


def run_doctor(source: str, attempt: int, before: List[str],
               popen: Callable = subprocess.Popen) -> dict:
    """One `/source-doctor` session. {"ending": its last message,
    "limit": an ai_limit.UsageLimit or None, "code": its exit code}."""
    import taskd

    claude = taskd.claude_executable()
    if not claude:
        return {"ending": "the `claude` command was not found", "code": None,
                "limit": ai_limit.UsageLimit("the `claude` command was not found", None, sign_in=True)}
    argv = [claude, "-p", f"/source-doctor {source}", "--output-format", "stream-json", "--verbose",
            "--allowedTools", ",".join(taskd.ALLOWED_TOOLS),
            "--append-system-prompt", doctor_prompt(source, attempt, before)]
    env = {**os.environ, **taskd.AGENT_ENV, "PYTHONIOENCODING": "utf-8"}
    proc = popen(argv, cwd=str(common.ROOT), env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                 stderr=subprocess.STDOUT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    ending, limit = "", None
    for raw in iter(proc.stdout.readline, b""):
        line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
        if not line.strip():
            continue
        found = ai_limit.from_line(line)
        if found is not None and limit is None:
            limit = found
        try:
            event = json.loads(line)
        except ValueError:
            event = None
        if isinstance(event, dict) and event.get("type") == "result":
            ending = str(event.get("result") or "")
        shown = taskd.describe_event(line)
        if shown:
            print(f"    {shown}", flush=True)
    try:
        code = proc.wait(timeout=SESSION_SECONDS)
    except subprocess.TimeoutExpired:
        taskd.kill_tree(proc.pid)
        code = None
        ending = ending or f"the session did not end in {SESSION_SECONDS // 3600} hours"
    return {"ending": ending or f"the session ended with exit code {code} and no last message",
            "limit": limit, "code": code}


def _git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=common.ROOT, capture_output=True, text=True,
                          encoding="utf-8", errors="replace")


def ticket(source: str, title: str, business: str, comment: str, *,
           git: Callable = _git, today: Optional[str] = None, root: Optional[Path] = None) -> Path:
    """A ticket in triage for a source the loop could not repair, or a dated
    comment on the one still open for it (tasks/README.md, "Comments").
    Committed alone: a commit of task files needs no task."""
    import tasks as tasks_tool

    today = today or datetime.now().strftime("%Y-%m-%d")
    slug = f"source-{source.replace('_', '-')}-not-repaired"
    open_ones = [path for stage in ("1-triage", "2-to-do")
                 for path in sorted((tasks_tool.TASKS / stage).glob(f"[0-9][0-9][0-9][0-9]-{slug}.md"))]
    if open_ones:
        path = open_ones[0]
        text = path.read_text(encoding="utf-8").rstrip("\n")
        if "\n## Comments\n" not in text:
            text += f"\n\n{SEPARATOR}\n\n## Comments\n"
        else:
            text += f"\n\n{SEPARATOR}\n"
        text += f"\n### Comment {today}, the repair task\n{comment}\n"
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        message = f"Tasks: {source} is still not repaired ({today})"
    else:
        path = tasks_tool.new("triage", slug, title, f"the repair task (tools/source_repair.py), {today}",
                              business + "\n\n" + comment, "tools")
        message = f"Tasks: {title}"
    relative = path.relative_to(root or common.ROOT).as_posix()
    added = git("add", "--", relative)
    done = git("commit", "-m", message, "--", relative) if added.returncode == 0 else added
    if done.returncode != 0:
        say(f"!! the ticket is written but not committed: {(done.stdout + done.stderr).strip()[:300]}")
    return path


def queue_collection(identity: str, source: str) -> dict:
    """The repaired source's own collection, and a CV/CL batch after it."""
    import taskq

    with taskq.session() as conn:
        collected = taskq.add(conn, "source", identity, origin="auto", title=source, args={"source": source})
        batch = taskq.add(conn, "cv_batch", identity, origin="auto", after=[collected["task"]["id"]])
    return {"source": collected["task"]["id"], "cv_batch": batch["task"]["id"],
            "batch_added": batch["added"]}


def repair(identity: str, source: str, *, check: Callable = check, doctor: Callable = run_doctor,
           make_ticket: Callable = ticket, queue: Callable = queue_collection) -> int:
    """The loop of the module's docstring. Returns the exit code."""
    result = check(source)
    say(f"{source}: the contract says {result['status']}" + (f" - {result['detail'][:300]}" if result.get("detail") else ""))
    if result["status"] == "unreachable":
        say(f"{source}: not reachable today; nothing to repair, the next collection checks it again")
        return 0
    if result["status"] == "blocked":
        make_ticket(source, f"The source {source} refuses anonymous requests",
                    f"The live contract of {source} says it is blocked: {result.get('detail') or '-'}. "
                    f"No change to its fetcher answers that (the source-doctor skill, step 0); "
                    f"what to do with the source is the owner's decision.",
                    f"Checked by the repair task: {result['status']} - {result.get('detail') or '-'}")
        return 0
    endings: List[str] = []
    attempt = 0
    while result["status"] not in ("ok", "no_contract") and attempt < MAX_ATTEMPTS:
        attempt += 1
        say(f"{source}: repair attempt {attempt} of {MAX_ATTEMPTS} (/source-doctor {source})")
        session = doctor(source, attempt, endings)
        if session.get("limit") is not None:
            ai_limit.record(session["limit"])
            print(f"!! {ai_limit.mark(session['limit'])}; the repair of {source} waits for the AI", flush=True)
            return ai_limit.EXIT_CODE
        endings.append(session["ending"])
        say(f"{source}: attempt {attempt} ended: {session['ending'][:500]}")
        result = check(source)
        say(f"{source}: the contract says {result['status']}" + (f" - {result['detail'][:300]}" if result.get("detail") else ""))
    if result["status"] in ("ok", "no_contract"):
        queued = queue(identity, source)
        say(f"{source}: works" + (f" after {attempt} repair attempt(s)" if attempt else "")
            + f"; its collection is queued (task #{queued['source']}), a CV/CL batch after it "
            + f"(task #{queued['cv_batch']}{'' if queued['batch_added'] else ', already queued'})")
        return 0
    attempts = "\n".join(f"- Attempt {n}: {ending[:800]}" for n, ending in enumerate(endings, 1))
    make_ticket(source, f"The source {source} is not repaired after {MAX_ATTEMPTS} attempts",
                f"The live contract of {source} failed in a collection of {identity}; the repair task "
                f"ran /source-doctor {MAX_ATTEMPTS} times and the contract still fails. Its vacancies "
                f"are fetched as the fetcher stands (a broken contract does not stop the fetch), "
                f"so what changed at the source may be missing from them.",
                f"The contract after the last attempt: {result['status']} - {result.get('detail') or '-'}\n"
                f"{attempts}")
    say(f"{source}: still {result['status']} after {MAX_ATTEMPTS} attempts; a ticket in triage says so")
    return 1


def main(argv=None) -> int:
    import identity as identity_mod

    parser = argparse.ArgumentParser(description="A broken source repaired by the agent, then collected")
    identity_mod.add_identity_arg(parser)
    parser.add_argument("--source", required=True, help="the source's name (config/sources.catalog.yaml)")
    args = parser.parse_args(argv)
    prefix = identity_mod.activate_or_exit(args.identity)
    return repair(prefix, args.source)


if __name__ == "__main__":
    sys.exit(main())
