# 0143 The filters stay responsive with a long list

Source: the owner, 2026-11-24: with a large filter applied the window
freezes; the drop-downs and everything else take no clicks while the list
of cards reloads.
Scope: app

## Business
"Show" set to the denied statuses lists every answered vacancy: about 900
cards for sharp (558 rejected, 210 bugged, 116 expired on 2026-11-24).
Measured in the UI test harness with 900 cards: a click on a drop-down row
held the page for ~0.5 s, the list that followed for another ~2 s in one
piece, and the documents' state that came after it rebuilt all the cards
once more. Every task-queue event did the same full rebuild, so a running
collection froze the window too. The base is read on its own thread already
(task of 2026-10-12, `main/store-worker.js`); the time went to the renderer
building every card again on every redraw.

## Implementation
- `render()` asks for a redraw on the next animation frame; any number of
  calls before it make one redraw (`renderNow()` draws at once).
- A card is kept between redraws and drawn again only when what it shows
  changed: its row, the language, the identity, its tasks, its documents,
  its results, its opened timeline entries. A card with a form open is
  always drawn again, as before.
- Rows the reload brings back unchanged keep their objects, so their cards
  are kept.
- New cards are drawn a few milliseconds per frame; between frames the page
  takes clicks. The list, its sections and its cards stay in the page across
  redraws, so a redraw no longer rebuilds the page under the cursor.

## Items
- DONE - redraws on animation frames, cards kept, new cards drawn in slices
- DONE - UI tests: a card nothing changed for is kept; a 400-card list fills to its end while a drop-down answers
