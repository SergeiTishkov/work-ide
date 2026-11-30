# 0146 An agent writes the CV and the cover letter

Source: the owner, 2026-11-30
Scope: tools

## Business
The CV and the cover letter are made today by one model call each: a fixed
prompt, the parent CV and the vacancy in, a JSON document out, and code
checks the facts afterwards. On 2026-11-30 nine letters were written by hand
in a session instead (task 0125, comment of that day), and the work there
was a sequence of steps, not one answer: read the vacancy, find the owner's
own material that answers its words, pick one story, check every fact
against the CV and the owner's texts, name the gaps, check what the owner
should know before sending (location, level, degree), write, count the
characters against the form's limit, revise on the owner's word. The owner's
idea is to give that sequence to a separate agent some day, with tools
(retrieval over the owner's material as in 0125's RAG comment, the fact
check, the renderer) instead of a single prompt. Not agreed work: the owner
said "some day", and whether it beats a better single prompt is open.

## Items
- TO DO - The owner decides, after 0125 settles what the letters should be, whether the generation becomes an agent; until then nothing is built
