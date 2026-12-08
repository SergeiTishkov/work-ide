# 0165 The AI run ends failed on vacancies whose answer was given before it

Source: the owner, 2026-12-08 ("a whole lot of errors in the task list")
Scope: tools

## Business
On 2026-12-08 the task list showed 27 AI runs (`ai`, auto) ended failed,
#357 to #405, one after most LinkedIn pair merges of the day's walk. Each
said, for example: "AI check of the top: screened 0 ... considered 0", then
"13 vacancies wait for the AI read", and ended with exit 1 (`--ai` exits 1
while vacancies wait).

Why: the vacancies waited with their answer already given. The walk merges
each LinkedIn pair (task 0153) and queues an AI run; the AI run reads and
saves the answers; a pair's merge that loaded the base before that save
writes the vacancies' class back as "not processed with AI". The next AI run
finds every waiting vacancy answered (the worklist skips a current answer),
reads nothing, and so did not rescore (run_ai rescored only when it read
something): the vacancies stayed waiting, the run failed, the next merge
queued the next one. The run at the walk's end rescored the base, and the
count went to 0.

## Implementation
run_ai rescores the top also when vacancies still wait after the check:
the check attaches the answers given (ai_screen.attach), the rescore takes
them. A vacancy with no answer (the AI unavailable, a failed call) still
waits, and the run still ends failed for it.

## Items
- DONE - run_ai rescores when vacancies wait after the check; test (fails without the fix)
