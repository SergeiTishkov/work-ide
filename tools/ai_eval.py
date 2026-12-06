"""How well the screening model answers WHERE a person can work from: an eval.

The owner, 2026-12-06 (task 0109): the screening stays on Haiku, and its
prompts are worked on against a fixed set of labelled postings until it
loses about 1% of the postings the person can take and still refuses at
least 80% of those that state a limit excluding them. On that day Haiku
rejected 146 of 458 fitting remote postings for naming one country, against
what the prompt asked.

    RUN IT ONLY WHEN THE RULES ON REMOTE-WITHIN-ONE-COUNTRY CHANGE: the
    location part of config/ai_screen_prompt.md, the reachability part of
    config/ai_brief_prompt.md or the brief, a program check of the location
    answer. Every case is a paid model call (about $0.007); it is not a test
    and never runs with them (the owner, 2026-12-06).

The cases are frozen in data/identities/<prefix>/evals/location/cases.jsonl,
one per line: the exact text the model reads (ai_screen.model_message), the
label and why, and the side of the split. Labels:

    keep    the person can take it: the posting says the hiring reaches them
    refuse  the text states a limit that excludes them
    either  nothing decides it (a country named as "Canada (Remote)" with no
            further words): removing it costs nothing, keeping it neither

`dev` is what prompts are worked on; `holdout` is read only to confirm the
final prompt, so the numbers there were not tuned to. Duplicates of one
posting are on one side.

A case counts as REMOVED FOR ITS LOCATION as the pipeline would remove it:
the verdict is "reject" and location_ok is "no" (score.py turns a reject
into a dealbreaker). The totals:

    lost      keep cases removed                 (target: about 1%)
    caught    refuse cases removed               (target: at least 80%)
    either    either cases removed               (the more the better, never at
                                                  the cost of `lost`)
    flips     cases whose answer differs between repeats

    python tools/ai_eval.py --identity sharp --split dev               # cost, then asks for --yes
    python tools/ai_eval.py --identity sharp --split dev --repeat 2 --yes --label baseline
    python tools/ai_eval.py --identity sharp --prompt my_prompt.md --brief my_brief.md --yes
    python tools/ai_eval.py --identity sharp --show <run file>         # the totals of a run again

Each run is written to evals/location/runs/<time>-<label>.jsonl (one line
per answer) with the totals in a .json beside it.
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
import threading
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import ai_screen
import common

KINDS = ("keep", "refuse", "either")
SPLITS = ("dev", "holdout", "all")
COST_PER_CALL = 0.007   # measured 2026-12-06: the eval runs of Haiku with the location fields


def eval_dir(prefix: str) -> Path:
    return common.ROOT / "data" / "identities" / prefix / "evals" / "location"


def load_cases(path: Path, split: str = "dev") -> list:
    cases = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return [c for c in cases if split == "all" or c.get("split") == split]


def removed(answer: Optional[dict], message: str = "", context: Optional[dict] = None) -> bool:
    """The pipeline drops it for its location: a reject whose location "no"
    stands after the program's check (ai_screen.location_limit_holds, with
    the person's `context`, ai_screen.location_context), or any answer to a
    posting the program refuses on its own words (ai_screen.stated_limit)."""
    if not answer:
        return False
    return ((answer.get("verdict") == "reject" and ai_screen.location_limit_holds(answer, message, context))
            or ai_screen.stated_limit(message, context) is not None)


def totals(rows: list, messages: Optional[dict] = None, context: Optional[dict] = None) -> dict:
    """rows: {"id", "kind", "hard", "repeat", "answer" or "error"};
    messages: {case id: the message read}, for the program's check. Shares
    are over every answer given (a case read twice counts twice)."""
    messages = messages or {}
    out = {"answers": 0, "errors": 0, "cost_usd": 0.0}
    by_kind = {k: Counter() for k in KINDS}
    seen = defaultdict(set)
    for row in rows:
        out["cost_usd"] += row.get("cost") or 0.0
        if row.get("error"):
            out["errors"] += 1
            continue
        out["answers"] += 1
        gone = removed(row["answer"], messages.get(row["id"], ""), context)
        seen[row["id"]].add(gone)
        tally = by_kind[row["kind"]]
        tally["n"] += 1
        tally["removed"] += gone
        if row["kind"] == "keep" and row.get("hard"):
            tally["hard_n"] += 1
            tally["hard_removed"] += gone

    def share(a, b):
        return round(100.0 * a / b, 1) if b else None

    keep, refuse, either = by_kind["keep"], by_kind["refuse"], by_kind["either"]
    out.update({
        "lost_pct": share(keep["removed"], keep["n"]),
        "lost": f"{keep['removed']}/{keep['n']}",
        "lost_hard": f"{keep['hard_removed']}/{keep['hard_n']}",
        "caught_pct": share(refuse["removed"], refuse["n"]),
        "caught": f"{refuse['removed']}/{refuse['n']}",
        "either_removed_pct": share(either["removed"], either["n"]),
        "either_removed": f"{either['removed']}/{either['n']}",
        "flips": sum(1 for v in seen.values() if len(v) > 1),
        "cost_usd": round(out["cost_usd"], 3),
    })
    return out


def run(cases: list, system_prompt: str, *, repeat: int = 1, workers: int = ai_screen.WORKERS,
        call=None, on_row=None, schema: Optional[dict] = None) -> list:
    """Sends every case `repeat` times; one row per answer. `call` stands in
    for ai_screen.call_model (tests). A failed call is a row with an error,
    never a stop, except the usage limit, which ends the run."""
    call = call or ai_screen.call_model
    rows, lock = [], threading.Lock()
    with tempfile.TemporaryDirectory() as workdir:
        prompt_file = Path(workdir) / "screen_prompt.md"
        prompt_file.write_text(system_prompt, encoding="utf-8")

        def one(job):
            case, k = job
            row = {"id": case["id"], "kind": case["kind"], "hard": case.get("hard", False), "repeat": k}
            try:
                extra = {"schema": schema} if schema else {}
                answer, cost = call(prompt_file, case["message"], workdir=workdir, **extra)
                row.update({"answer": answer, "cost": cost})
            except Exception as exc:  # noqa: BLE001 — one case must not stop the rest
                if type(exc).__name__ == "UsageLimit":
                    raise
                row["error"] = str(exc)[:200]
            with lock:
                rows.append(row)
                if on_row:
                    on_row(row)
            return row

        jobs = [(case, k) for k in range(repeat) for case in cases]
        with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            list(pool.map(one, jobs))
    return rows


def report(summary: dict) -> str:
    return (f"lost {summary['lost']} ({summary['lost_pct']}%), of them hard {summary['lost_hard']}; "
            f"caught {summary['caught']} ({summary['caught_pct']}%); "
            f"either removed {summary['either_removed']} ({summary['either_removed_pct']}%); "
            f"flips {summary['flips']}; errors {summary['errors']}; ${summary['cost_usd']}")


def main() -> None:
    import ai_brief
    import identity as identity_mod

    parser = argparse.ArgumentParser(
        description="Eval of the screening model's location answer. Paid: run it only when the rules "
                    "on remote-within-one-country change (prompt, brief, program check), never with the tests.")
    identity_mod.add_identity_arg(parser)
    parser.add_argument("--split", choices=SPLITS, default="dev")
    parser.add_argument("--repeat", type=int, default=1, help="read each case this many times")
    parser.add_argument("--prompt", type=Path, default=ai_screen.PROMPT_PATH, help="a screening prompt file to try")
    parser.add_argument("--brief", type=Path, default=None, help="a brief file to try (default: the identity's)")
    parser.add_argument("--schema", type=Path, default=None, help="an answer schema (JSON) to try")
    parser.add_argument("--label", default="run", help="a word for the run file")
    parser.add_argument("--limit", type=int, default=None, help="only the first N cases")
    parser.add_argument("--yes", action="store_true", help="send the calls (without it: the cost only)")
    parser.add_argument("--show", type=Path, default=None, help="the totals of a stored run file")
    args = parser.parse_args()
    identity_mod.activate_or_exit(args.identity)
    prefix = common.ACTIVE_IDENTITY
    import score
    context = ai_screen.location_context(score.load_criteria(), common.load_profile(prefix))

    if args.show:
        rows = [json.loads(x) for x in args.show.read_text(encoding="utf-8").splitlines() if x.strip()]
        cases = load_cases(eval_dir(prefix) / "cases.jsonl", "all")
        print(report(totals(rows, {c["id"]: c["message"] for c in cases}, context)))
        return

    folder = eval_dir(prefix)
    cases = load_cases(folder / "cases.jsonl", args.split)[: args.limit]
    calls = len(cases) * args.repeat
    print(f"{len(cases)} cases ({dict(Counter(c['kind'] for c in cases))}) x {args.repeat}: "
          f"{calls} calls, about ${calls * COST_PER_CALL:.2f}")
    if not args.yes:
        print("not sent: add --yes")
        return

    brief = (args.brief.read_text(encoding="utf-8") if args.brief else ai_brief.load(prefix))
    languages = ai_screen.person_languages(common.load_profile(prefix))
    system_prompt = ai_screen.system_prompt_text(brief, languages, prompt=args.prompt)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    out = folder / "runs" / f"{stamp}-{args.label}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    done = [0]
    with open(out, "w", encoding="utf-8") as f:
        def on_row(row):
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            f.flush()
            done[0] += 1
            if done[0] % 25 == 0:
                print(f"  {done[0]}/{calls}", flush=True)
        schema = json.loads(args.schema.read_text(encoding="utf-8")) if args.schema else None
        try:
            rows = run(cases, system_prompt, repeat=args.repeat, on_row=on_row, schema=schema)
        except Exception as exc:  # the usage limit: what was answered stays in the file
            print(f"stopped after {done[0]} of {calls} answers: {str(exc)[:200]}")
            print(f"answers so far: {out} (--show it)")
            return 1
    summary = {**totals(rows, {c["id"]: c["message"] for c in cases}, context), "split": args.split, "repeat": args.repeat, "label": args.label,
               "prompt": str(args.prompt), "schema": str(args.schema or "ai_screen.SCHEMA"), "brief": str(args.brief or "identity"),
               "system_prompt_hash": ai_screen.hashlib.sha256(system_prompt.encode("utf-8")).hexdigest()[:16]}
    out.with_suffix(".json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print(report(summary))
    print(f"answers: {out}")


if __name__ == "__main__":
    sys.exit(main())
