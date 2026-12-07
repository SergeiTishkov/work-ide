'use strict';
// main/steps.js: a collection's steps, read from its log as it comes.
const test = require('node:test');
const assert = require('node:assert/strict');
const { StepTracker, OUTLINES } = require('../../main/steps');

test('a collection shows its steps as its log comes', () => {
  let ms = 0;
  const steps = new StepTracker({ now: () => ms });
  steps.feed('> Bash: python tools/identity.py which');
  ms = 65000;
  steps.feed('> Bash: python tools/pipeline.py --identity sharp --skip-contracts');
  steps.feed('  | [04:14:11] >> fetch 19 sources: weworkremotely, remoteok');
  steps.feed('  | [04:19:48]    linkedin pairs: 1/168 (0%), ~12:44:56 left - 100 pages');
  let list = steps.steps();
  assert.deepEqual(list.map((s) => [s.key, s.state]), [['prepare', 'done'], ['fetch', 'running']]);
  assert.equal(list[0].duration, '1:05');
  assert.match(list[1].progress, /^linkedin pairs: 1\/168/);
  assert.equal(new Date(list[1].began).toTimeString().slice(0, 8), '04:14:11');   // the log's clock
  assert.ok(list[1].began <= ms);
  steps.feed('  | [06:53:16] ok fetch - 2:39:05 (17 906 records, 12 381 new)');
  steps.feed('  | [06:53:17] >> rescore the base, current criteria (58 984 vacancies)');
  steps.feed('  | [06:58:51] !! rescore the base, current criteria (58 984 vacancies) - failed after 5:34: MemoryError');
  steps.feed('  | [08:38:08] pipeline finished in 4:24:03');
  steps.feed('> Bash: python tools/kb.py --identity sharp dump --min-class long_shot');
  list = steps.steps();
  assert.deepEqual(list.map((s) => [s.key, s.state, s.duration]), [
    ['prepare', 'done', '1:05'], ['fetch', 'done', '2:39:05'], ['rescore', 'failed', '5:34'],
    ['checklist', 'running', null]]);
  assert.equal(list[1].note, '17 906 records, 12 381 new');
  assert.equal(list[2].note, 'MemoryError');
  steps.finish('done');
  assert.equal(steps.steps()[3].state, 'done');
});

test("a log read again after the app's restart keeps its steps' times from the log (task 0157)", () => {
  const at = (h, m, s, day = 7) => new Date(2026, 11, day, h, m, s).getTime();
  let ms = at(18, 55, 0);
  const steps = new StepTracker({ now: () => ms, agent: false });
  steps.feed('  | [16:09:56] >> wait for LinkedIn');
  steps.feed('  | [16:10:26] >> fetch LinkedIn (189 pairs, each for the days since its own collection: 3-7)');
  let list = steps.steps();
  assert.equal(list[0].duration, '0:30', 'closed by the next stage at its own time');
  assert.equal(list[1].began, at(16, 10, 26));
  // a stage begun before midnight, read after it
  ms = at(0, 10, 0, 8);
  const late = new StepTracker({ now: () => ms, agent: false });
  late.feed('  | [23:50:00] >> fetch LinkedIn');
  assert.equal(late.steps()[0].began, at(23, 50, 0));
});

test("the step's bar is the stage's own count; a count inside it does not move it (task 0158)", () => {
  const steps = new StepTracker({ agent: false });
  steps.feed('  | [16:10:26] >> fetch LinkedIn (189 pairs, each for the days since its own collection: 3-7)');
  steps.feed('  | [16:10:26]    linkedin pages (estimated): 0/3 433 (0%)');
  steps.feed('  | [16:10:26]    linkedin pages (estimated): 0/3 433 (0%) - pair 1/189: reading C# / UK, the last 7 days, ~16 pages');
  steps.feed('  | [16:40:00]    linkedin pages (estimated): 412/3 433 (12%), ~5:00:00 left - pair 9/189: C# / DE, page 3');
  steps.feed('  | [16:41:00]    rescore: 0/120 (0%)');
  steps.feed('  | [16:41:20]    descriptions: 30/40 (75%), ~10 s left');
  let step = steps.steps()[0];
  assert.equal(step.percent, 12, 'the merge of a pair leaves the bar where the walk is');
  assert.match(step.progress, /^descriptions: 30\/40/, 'and shows as the detail');
  steps.feed('  | [16:45:00]    linkedin pages (estimated): 450/3 433 (13%) - 429 on C# / DE, page 4: waiting 30 s');
  step = steps.steps()[0];
  assert.equal(step.percent, 13);
  steps.feed('  | [17:00:00] ok fetch LinkedIn - 50:00');
  steps.feed('  | [17:00:01] >> load the knowledge base');
  steps.feed('  | [17:00:01]    load: 0/236 965 (0%)');
  assert.equal(steps.steps()[1].percent, 0, 'each stage its own count');
});

test('the fast cycle ends with the summary by the agent instead of the checklist', () => {
  const steps = new StepTracker();
  steps.feed('> Bash: python tools/pipeline.py --identity sharp --top --skip-contracts');
  steps.feed('  | [04:14:11] >> fetch 19 sources (LinkedIn: posted in the last 1 day)');
  steps.feed('  | [04:40:11] ok fetch 19 sources (LinkedIn: posted in the last 1 day) - 26:00 (3 000 records, 900 new)');
  steps.feed('  | [04:52:44] >> AI brief');
  steps.feed('  | [04:52:44] ok AI brief - 0 s (current)');
  steps.feed('  | [05:00:00] pipeline finished in 45:49');
  assert.deepEqual(steps.steps().map((s) => [s.key, s.state]), [
    ['prepare', 'done'], ['fetch', 'done'], ['ai_brief', 'done'], ['summary', 'running']]);
});

test('the rest of the base shows the pipeline stages, with no agent steps', () => {
  const steps = new StepTracker({ agent: false });
  steps.feed('  | [04:14:11] >> check links');
  steps.feed('  | [04:15:00] ok check links - 49 s');
  steps.feed('  | [04:15:01] pipeline finished in 0:50');
  assert.deepEqual(steps.steps().map((s) => [s.key, s.state]), [['links', 'done']]);
});

test('the stages still to come are listed from the outline, and a stage passed over drops out', () => {
  const steps = new StepTracker({ agent: false, outline: OUTLINES.linkedin });
  assert.deepEqual(steps.steps().slice(0, 4).map((s) => [s.key, s.state]), [
    ['fetch', 'pending'], ['wait_base', 'pending'], ['merge_linkedin', 'pending'], ['load', 'pending']]);
  steps.feed('  | [04:14:11] >> fetch LinkedIn (2 pairs, each for the days since its own collection: 1-1)');
  // each pair is merged inside the fetch, on progress lines (task 0153)
  steps.feed('  | [04:17:11]    merged Python @ Germany: 12 new, 3 updated, 5 pages read, 1 covered');
  steps.feed('  | [04:20:11] ok fetch LinkedIn (2 pairs, each for the days since its own collection: 1-1) - 6:00');
  // the base was free and nothing was left pending: no wait, no merge stage
  steps.feed('  | [04:20:12] >> load the knowledge base');
  assert.deepEqual(steps.steps().slice(0, 3).map((s) => [s.key, s.state]), [
    ['fetch', 'done'], ['load', 'running'], ['rescore_top', 'pending']]);
  steps.finish('failed');
  assert.deepEqual(steps.steps().map((s) => [s.key, s.state]), [['fetch', 'done'], ['load', 'failed']]);
});

test('a stage that comes more than once is matched in order', () => {
  // a collection's top is the pipeline alone (task 0148)
  const steps = new StepTracker({ agent: false, outline: OUTLINES.collect });
  steps.feed('  | [04:14:11] >> load the knowledge base');
  steps.feed('  | [04:14:12] ok load the knowledge base - 1 s');
  steps.feed("  | [04:14:12] >> check the identity's template");
  steps.feed("  | [04:14:12] ok check the identity's template - 0 s (no updates)");
  steps.feed('  | [04:14:13] >> fetch 19 sources (LinkedIn apart)');
  steps.feed('  | [04:20:00] ok fetch 19 sources (LinkedIn apart) - 5:47');
  steps.feed('  | [04:20:01] >> rescore the top (900 vacancies)');
  steps.feed('  | [04:20:05] ok rescore the top (900 vacancies) - 4 s');
  const pending = steps.steps().filter((s) => s.state === 'pending').map((s) => s.key);
  assert.deepEqual(pending.slice(0, 3), ['remote_check', 'rescore_top', 'ai_brief']);
  assert.equal(pending[pending.length - 1], 'selection');
  assert.ok(!pending.includes('contracts'), 'skipped: --skip-contracts');
  assert.deepEqual(steps.steps().slice(0, 3).map((s) => [s.key, s.state]),
    [['load', 'done'], ['template', 'done'], ['fetch', 'done']]);
});

test('a task that failed fails the step it was in', () => {
  const steps = new StepTracker({ agent: false });
  steps.feed('  | [04:14:11] >> merge LinkedIn');
  steps.finish('failed');
  assert.deepEqual(steps.steps().map((s) => [s.key, s.state]), [['merge_linkedin', 'failed']]);
});

test('the links run\'s stages are the step "links" (tasks 0127, 0129)', () => {
  const { stageKey } = require('../../main/steps');
  assert.equal(stageKey('check that the shown vacancies are open (220 shown)'), 'links');
  assert.equal(stageKey('check that the unread vacancies are open (2 300 unread)'), 'links');
  assert.equal(stageKey('fetch missing descriptions of the open ones (700)'), 'descriptions');
});
