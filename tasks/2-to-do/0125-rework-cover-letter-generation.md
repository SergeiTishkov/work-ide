# 0125 Rework the cover letter generation

Source: the owner, 2026-11-20
Scope: tools, config

## Business
The owner asked for the cover letter generation to be reworked. The details
are to be discussed with the owner before any work.

## Items
- TO DO - Discuss with the owner what the cover letters should become
- DONE - The audit, 2026-11-20: the generation, the decisions behind it, the 372 letters of the archive, research on cover letters in 2025-2026; the owner's report (Russian, outside git) is data/identities/sharp/knowledge/cover_letter_audit_2026-11-20.md. Measured: 97% of the letters say "I would bring", 95% "8 years", the same 3-4 CV stories stand in 70-88% of them, CHAD and Work IDE in 1%; the person's own material has no place in the inputs
- TO DO - The owner answers the report's questions (a file of their own material, the length, which vacancies get a letter automatically, recording employers' answers)

________________________________________________________________________

## Comments

### Comment 2026-11-30
The owner asked for letters written by hand, outside the pipeline, for nine
vacancies: Constructor (PDF V2, then V3), BigID and Binance (PDF), KUBO
(a message, then the same text as a PDF), Itransition, Cognition, Talan,
Phorest and AltoVita (messages for a form or a chat). After the first one
the owner said the approach was much better than the pipeline's. What was
done differently, and what came back:

- The source was the owner's own material, not the CV alone: a dialog with
  a recruiter (Praxor, Russian) and answers written in application forms
  (Supabase, Northflank), collected in data/identities/sharp/workspace-cl/
  (outside git, about 17 KB). Most letters took a story or a phrasing from
  there: the freight app built as product owner and engineer, "agents write
  nearly all of my code, small review fixes by hand", "an instruction given
  twice becomes a skill", evals read line by line, questions sent with
  options and a recommended answer. The CV served to check the facts.
- The story was picked from the vacancy's own words: "advanced targeting"
  (Constructor) got the audience-definition model; "intake to verified
  fulfillment" (BigID) and "enquiry, consultation, documentation" (Phorest)
  got the freight app and the QCENTRIS documents; "PHP to C#" (KUBO) got
  Mishloha; "strong opinions about model behavior" (Binance) got the evals
  view. The freight app ended up in 8 of the 9 letters, to 9 different
  employers; the stock CV stories of the audit (dead-letter handling, the
  90 to 5 ms frame) in one. A repeated story was not the audit's problem by
  itself: the letters were CV recaps not tied to the vacancy's words.
- A gap the vacancy names got one plain sentence (FastAPI, Spring Boot,
  RAG) instead of a stretched claim. One gap was left to the conversation
  instead (KUBO's 4+ years of PHP against about 16 months), where an agency
  screen asks it on the first call.
- Two formats were needed. Messages for a form or a chat: 800-1500
  characters, one form limited to 1000, a greeting that names the role
  ("Hello! I'm writing about your <role> opening."), the links at the
  bottom. PDF letters: 200-370 words with the CV's header. The owner turned
  down a formal rewrite of a message ("Dear Itransition team, I am
  interested in...") and asked for the conversational one back with a
  better greeting.
- Tone by audience: a joke from the owner's own words ("where colleagues
  burned out, I just started joking less at stand-ups") went to a startup
  that asks for "high intensity" (Cognition) and was left out of the
  consulting, bank and product-company letters.
- What the owner needed to know before sending went into the conversation,
  not the letter: a location the employer requires (BigID Argentina,
  Binance Singapore, Talan CET hours, Cognition Dubai with 25-50% travel),
  a level below the owner's (Phorest), a degree requirement (Talan). The
  pipeline reports none of these.
- Tooling: `cover_letter.py --content` rendered the hand-written text with
  versioning, the log and the Word PDF; the task queue has no way to pass
  `--content`; a message has no place among the documents (KUBO's was saved
  as a .txt by hand); `closing` is required, so a message's last line went
  there. The fact check flagged only the technologies the letters name as
  not used yet (FastAPI, Spring Boot): it has no notion of a stated gap.
- A test set for any new generator: these nine vacancies with the story
  and the gap each hand-written letter used.

________________________________________________________________________

### Comment 2026-11-30, the owner's idea
Make the cover letter generation radically different from the CV's: instead
of the parent CV, retrieval (RAG) over a knowledge base about the person and
their career: their own texts, dialogs, form answers, the CVs, the projects'
READMEs, earlier letters with the owner's messages on them. The owner is not
sure how much it gives the letters; it would add RAG to the project either
way.

The agent's note: today's material fits one model context (workspace-cl
about 17 KB, the parent CV about 15 KB), so retrieval is not needed for
size yet. Where it can help is the step done by hand on 2026-11-30: matching
the vacancy's requirements to the one episode that answers them. That step
can be measured on the test set of the comment above: does retrieval pick
the story each hand-written letter used. An agent around the generation is
task 0146.

________________________________________________________________________

### Comment 2026-11-30, a variant for the RAG idea
The owner wants RAG in the project even where the letters alone do not need
it, as a line for the CV, and agreed to this variant: retrieval over the
vacancy base, where the size needs it. Measured on 2026-11-30: 234,759
vacancies, 61,735 with a description over 200 characters, 281 MB of
description text. Uses named in the conversation:

- "Find similar": vacancies close in meaning to the ones the owner applied
  to or marked "not for me", not only by keywords.
- Duplicates across boards: one vacancy on LinkedIn, justjoin and 4dayweek
  under different titles, which the rules miss today.
- Search in the app in plain words ("AI agent roles in the EU that hire
  from Georgia").
- The letters' story picking from the comment above, on the same machinery
  with the nine-vacancy test set.

A CV line it would support, once measured: semantic retrieval over 235k job
postings (embeddings, hybrid search, an eval set from real applications).

________________________________________________________________________

### Comment 2026-11-30, measure retrieval for the letters with an eval
The owner asked whether retrieval for the letters could save tokens, and
whether quality would drop with it. Today's material is 30-40k tokens a
letter. The conversation's answer, to be checked rather than taken:

- Saving: the owner's material is the same for every letter, so a cached
  prompt prefix cuts the cost of reading it without dropping anything from
  the context; retrieval saves tokens only by leaving material out.
- Quality: leaving material out removes the cross-check. Case from
  2026-11-30: the owner's Northflank text said their side projects were
  "never .NET", while the CV's freight app is C#/WPF; the contradiction was
  seen only with both texts in view. A retrieval that returned the Northflank
  passage for a TypeScript/Python vacancy would have put a false fact in the
  letter. (The phrase was removed from the owner's material on 2026-11-30 at
  the owner's request.)
- Where retrieval fits the letters: picking, not replacing. It chooses the
  story for the vacancy's words, then the chosen episode goes in in full
  with the whole CV for the fact check. And the archive of letters with the
  owner's messages on them (372 letters, more than a context holds) as the
  source of two or three approved letters for similar vacancies, as samples
  of voice.
- The eval: run the nine vacancies of the first comment two ways, the full
  material in context and retrieval-as-picking, and compare the story
  chosen, the fact errors and the input tokens. Either result is a finding
  for the project and for the owner's CV: tokens saved with no loss on the
  set, or the measured loss that keeps retrieval to picking.
