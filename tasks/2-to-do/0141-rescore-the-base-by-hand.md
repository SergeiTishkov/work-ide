# 0141 The base rescored by hand

Source: the owner, 2026-11-24
Scope: tools, app, identity:sharp

## Business
The owner, 2026-11-24, on the agentic roles that kept 9 points after task
0140: "fix it, rescore. If you have no tool for a manual order to rescore,
make one and rescore!"

There was none: the base was rescored by a rest run (with links,
descriptions and the AI check) or a full run only.

The agentic roles: SHARP's forward deployed family (task 0124: applied AI,
agentic, GenAI, AI agents) gave +20 by title patterns that wanted the words
side by side ("agentic engineer", "applied ai engineer"). Measured on
SHARP's titles: "agentic" anywhere adds 41 (32 of them rejected on other
grounds), "AI agent(s)" 9, "applied AI" 10, GenAI 27. A broad
"agent ... engineer" (22) is left out: "Billing Agents", "Creative Agents".

The owner, 2026-11-24: is an agent engineer closer to an AI-native software
engineer or to a forward deployed one? Some are Node.js with Cursor, some
build agents. Close to FDE: +20; a mix with ordinary development: +10.

Measured on SHARP's descriptions (over 400 characters), the share naming
the building of agents (agent frameworks, RAG, tool calling, MCP, evals,
vector stores, embeddings): forward deployed titles 70% (12 of 17);
"AI agent(s)", "Agentic AI", "Agentic Systems", "AI Agentic" 76% (35 of
46); "Agentic Software Engineer", "Agentic Engineering / Delivery / SDLC"
and the like 50% (5 of 10), the rest about working through coding agents
("YOU DON'T JUST USE AI CODING TOOLS", "help them adopt the tools").
The first two get +20, the third +10.

## Items
- DONE - `pipeline.py --rescore` (`run_rescore`), the queue's kind `rescore`, the app's label, steps and refresh; tests; the run-task skill, ARCHITECTURE
- DONE - SHARP (local, outside git): forward_deployed (+20) title patterns `\bai[ -]agents?\b`, `\bagentic (ai|systems?|automation|solutions?|search)\b`, `\bai agentic\b`, `\bapplied (ai|ml|llm)\b`, `\b(genai|gen ai|generative ai)\b`; a new signal `agentic_development` (+10) for the other "agentic" titles; `agentic (ai )?engineer` (task 0124) ends at a word boundary, so "Agentic Engineering" is no longer +20
- TO DO - Rescore SHARP with the new task after the running rest run (#309); restart the workers first (they build the commands with the code they started with, task 0110)
