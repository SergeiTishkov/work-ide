# 0142 One extra signal cancelled by another

Source: the agent, 2026-11-24 (the rescore of task 0141); the fix of the owner's 0141 split
Scope: tools, identity:sharp

## Business
The owner, 2026-11-24 (task 0141): "agentic" titles that build agents are
+20 like forward deployed, the mixed ones +10. After the rescore, "AI
Engineer (GenAI, Agentic Infrastructure)", "Agentic Ontology Software
Engineer" and others got both, 30: the +20 came from another of its
patterns or from "forward deployed" in the text, which the +10's title
pattern cannot see.

## Items
- DONE - `extra_signals[].unless_signals`: a signal scores nothing when one it names scored (`cancelled_by` in the breakdown); test
- DONE - SHARP (local, outside git): `agentic_development` names `forward_deployed`
- TO DO - Rescore SHARP (the queue's `rescore`, after the running rest run)
