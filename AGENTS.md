# MTGA Draft Coaching — Operating Manual

This is the manual for an **agent** (e.g. an LLM assistant) running live MTG Arena draft
coaching for a player. The repetitive data work (read pack → resolve names → fetch 17Lands →
rank) is automated by `src/mtg-draft.py`. Your job is the judgment: cross-referencing, color/curve
reads, and honest recommendations.

(Building or upgrading a **Commander** deck is a separate tool with its own rules; it has its own section at the
end of this manual: [Commander deck building](#commander-deck-building).)

## Quick start

**At the start of each draft**, do these one-time prep steps so every pick is fast:

```bash
python3 src/mtg-draft.py warm  --set <SET>                      # caches card text + mana value
python3 src/mtg-draft.py cards --set <SET> > data/cache/cards_<SET>.ndjson   # whole-set lean data
```

**Build the `cards` NDJSON once, then grep the pack's IDs out of it per pick.** It's one JSON record
*per line* — `id, name, color, cmc, pt, type, grade, vs_set, gih, gp, pr, alsa, iwd, n, text, guide, inflation`
(where **gp** = Games Played win rate and **pr** = play rate, the % of decks that maindeck it) —
i.e. every card's stats AND oracle text AND **expert guide note AND inflation flag** (the last two
the live `pull` table does *not* print inline). It's all *static* for the draft, so it never needs
re-fetching. Each pick: run `pull --brief` (just the pack's IDs + the deck-state line — tiny), then
`grep '"id": "<id>"' data/cache/cards_<SET>.ndjson` for those IDs → the full card data, instant and
local. This kills per-pick oracle-text streaming and every "let me read the card" second fetch — the
main time-to-turn cost — AND surfaces the guide/inflation that the table omits. (A ~320-card set is
~34k tokens / one giant payload, so grep-per-pick beats loading it all into context; if you do want
it resident, the NDJSON reads in chunks by line.)

…and **fetch a tier list ONCE and keep the grades in context for the whole draft** — e.g.
`WebFetch https://cardgamebase.com/<set>-draft-tier-list/` asking for *every* card's letter grade
(and the set's color-pair archetypes while you're there). Hold that list; cross-reference it per
pick from memory with **no further fetches.** One fetch up front beats paying ~10s on every close
pick.

**Set-specific expert notes — read at draft start if they exist for the set.** Pre-digested
strategy guides live flat in [`draft-guides/lords-of-limited/`](./draft-guides/lords-of-limited/) as `<SET>-draft-guide.md`
(see its README for the index). For the drafted set, **load that set's `<SET>-draft-guide.md` and
hold it in context for the whole draft** — each is a dense, lookup-optimized synthesis (meta read,
archetype/guild tier table, format principles, a **card-notes table** to cross-reference per pick,
signals, supersessions). **This guide is the lead lens for every pick** — the set's archetypes,
which color pairs are strongest *in this set*, and the card's role within them drive the
recommendation — and it **decodes** the 17Lands columns: every GIH WR is *archetype-conditional* (the
soup deck's number, not yours), and the guide tells you which archetype's number you're reading. So
**ALSA** is the one orthogonal signal, and **GIH WR transfers or inflates by card type** (see Coaching rules).
Each guide encodes a **recency rule: on conflict
the newest source wins** (prerelease/preview takes are weak predictions; the format retrospective
is most authoritative — supersessions are marked inline). Each guide ends with a `## Source episodes`
list (`date — title (youtube_id)`); raw transcripts for the bulk sets live in `data/subs/lords-of-limited/<CODE>/`
(gitignored).

A **second** expert-notes source lives flat in [`draft-guides/numot/`](./draft-guides/numot/) as `<SET>.md` — draft tips
distilled from NumotTheNummy (Kenji Egashira) draft VODs (`draft-guides/numot/general-tips.md` holds the
evergreen principles). If the drafted set has a `draft-guides/numot/<SET>.md`, load it at draft start alongside
the LoL guide and treat both as lead-lens expert opinion (GIH WR remains a tiebreaker only).
`MKM.md`/`SOS.md` are deepest (full VOD coverage); the rest sample ~4 end-of-format VODs. Numot's
`vs Lords of Limited` sections flag where the two experts disagree.

Then, each pick (when the player says "next" or starts a draft):

```bash
python3 src/mtg-draft.py pull                  # set/fmt auto-detect from the draft's EventName,
                                               # colors from picks; --set/--fmt/--colors override
```

That reads the **current** pack from `Player.log` (locally by default), and prints (a) a **`DECK`
deck-state line** read from `data/drafts/current.json` — creature/spell counts, removal, two-drops,
curve, archetype lean, top themes (`THEMES:`), a `TRIBES:` **tribal-coherence** line —
the on-color dominant tribe and how many creatures FEED it (changelings count as every type, so
they're shown as `incl N changelings`), how many tribal PAYOFFS (lords / anthems / "whenever a
`<Type>` enters" / Patchwork-Banner "chosen type") you have and whether they're fed enough to turn
on (~3+), and the count of OFF-TRIBE "false friend" bodies (e.g. `Bird 9/16 (incl 2 changelings) ·
2 payoffs fed · 7 off-tribe`). In a typal set (BLB Squirrels/Birds, etc.) this is a **primary build
axis, not a footnote** — a fed tribe is a real closer, a scatter of mini-tribes turns nothing on,
and an off-tribe high-GIH card is a false friend whose number came from the deck that was actually
that tribe. (Falls back to the old raw `Detective 5` subtype counts for non-typal pools.) Also the
open-color signal, premiums passed by color, and a `NEED`
line of **progress-scaled** gaps (so it reads as a live priority, not end-state alarm-bells at
pick 3) — so the live deck picture is in front of you every pick; (b) a table ranked by GIH WR with
on-color cards marked `▸`; and (c) a **"what each card does"** section with oracle text + P/T.
**NEVER state a card count or how many copies of a card you have from memory — read the `POOL (N): …` line `pull` prints (the exact taken cards, live-sourced) every pick.** **Lead with the `DECK` line** and let its `NEED` steer the pick (creature-priority when bodies
are below target, stop stacking removal once at the cap, lean toward the open colors).

**Draft history (so you don't forget earlier picks):** a side-car capture mirrors the whole
`Player.log` stream and, each pick, auto-refreshes the structured store — **no manual `pull` needed
as long as the capture daemon runs.** Each draft is persisted as a self-contained bundle folder
`data/drafts/<set>_<YYYY-MM-DD>_<fingerprint>/` (the date is parsed from the draft's `EventName`
8-digit suffix — e.g. `QuickDraft_MKM_20260611` → `2026-06-11`, falling back to the bundle's
`raw.log` mtime when the EventName has no parseable date; it's **deterministic**, never wall-clock,
so it stays the idempotency key and a re-run overwrites the same folder) holding `draft.json` (the
enriched cumulative store), `raw.log`
(this draft's stream slice), and `replay.md` (the coached audit, auto-written **once** when the
draft first completes and never re-rendered after that — re-run `src/replay.py <draft.json>
<replay.md>` by hand to refresh one). The replay includes a model-written `🤖 Take` per pick (one
`claude -p` call fed each pick's point-in-time state) **by default whenever the gitignored
`claude-token.txt` exists at the repo root** — the token file is the opt-in; set `MTG_REPLAY_AI=0`
to force the deterministic-only replay (or `=1` to force takes on). The most recent draft's
`draft.json` is also mirrored to **`data/drafts/current.json`**.
Run `python3 src/mtg-draft.py draft` to (re)build on demand. **To answer any question about earlier
picks ("what did I pass at P1P5?", "what's my curve/colors so far?"), READ `data/drafts/current.json`
(or a specific draft's `draft.json`) instead of re-reading the raw log** — the live log only retains
the current pack.

**Results.** Every deck submitted and every match result is saved to `results.json` in the draft's folder
(a Sealed event gets a folder with only that file). Run `results` before saying how the player is doing,
and repeat what it says about sample size: never call a deck, a color or the coach's advice better or
worse from a handful of matches. The command itself only names a difference when both groups have 30
matches and luck is an unlikely explanation. Drafts before 2026-12-23 have no results: say so, don't
guess. When asked for a decklist, put it in the chat.

**Lost games.** Run `review` when the player asks why they lost, and coach the play from it: threats held
with mana up, turns without an attack, conceding early. It states facts from the log, not mistakes: it can't
see why a card was held. Ask before calling a turn wrong, and look for a pattern over several losses
(`review 2`, `review 3`) before calling something a habit. Where it says it can't tell, don't fill the gap.

*The follower is poll-based, not `tail -F`.* MTGA buffers/flushes its `Player.log` in bursts and
rewrites/truncates it; an `ssh tail -F` follows unreliably (it can stay alive but stop delivering
bytes — a silent wedge). The remote follower instead **polls**: each tick it reads the remote size
(`wc -c`) and fetches only the bytes past its offset (`tail -c +N`); a smaller size means truncation,
so it resets the offset and re-reads. After ten quiet minutes it looks every 15 s instead of every
second, so the first pack of a session can take that long to reach the stream. This keeps the capture **self-sufficient — `current.json` stays
fresh with no dependence on the `pull`/AI path** (verify with a standalone `watch`). Diagnostics (byte-arrival cadence,
truncation resets, ssh errors, idle gaps) log always-on to **`data/logs/capture-debug.log`** (capped).
A command-path health check still recycles a follower whose stream has gone stale.
*Lead every pick with the deck-state line `pull` prints* (`DECK (current.json): N creatures · …`,
read from the structured store): when creatures are below the 15–17 target, bias picks toward bodies.
*The ETL is truncation-resilient.* When a truncation makes the follower re-dump a short copy of a draft
already captured in full, the reconstructor collapses stream segments by fingerprint and **keeps the
most-complete (max-picks) instance**, so a truncated re-dump can never regress a draft's history. Each pick has a cumulative `running` block (curve, counts, what you've passed by color +
premiums passed by color, **plus `premiums_seen_by_color` / `premiums_seen_readable`** — premiums
SEEN (taken + passed) by color, the *unconfounded* openness read, plus **`needs` / `needs_readable`** — what the deck-so-far is still short
on, scaled to draft progress, e.g. `"2-drops (1), removal (~0)"` or `"on track"`; steer the next
pick toward these gaps), offered cards carry `wheel` (true only on a real lap of the table: pick≥9, or pick≥5 in a Pick-Two draft),
`tags`, and — when applicable — **`inflation`** (the card's GIH WR is selection-bias-inflated; a
Converge/colors-of-mana or `{X}` card whose number reflects soup/big-X pilots, NOT your 2-color
deck — the Snarl Song trap, with a plain-English caveat to read it well below the headline) and
**`guide`** (the LoL set guide's expert one-liner on that card), plus the typal flags **`changeling`**
(counts as every creature type — tribal glue, value it up) and **`tribal_payoff`** (`{tribes, flex,
kind}` — the card rewards a creature type; `flex` = Patchwork-Banner "chosen type"). The `running`
block also carries **`tribal` / `tribal_readable`** — the on-color tribal-coherence read (dominant
tribe, fed count incl. changelings, payoffs and whether fed, off-tribe count) so you can lead with
tribal fit on every pick of a typal set. The pool rolls up into `themes` +
`archetype_lean` + `tribal` / `tribal_readable` + `open_color_signal` (colors with premiums still SEEN — taken + passed — late,
pick≥5) — use these for signal reads and deckbuilding, don't recompute them.
**Read openness from premiums SEEN late, NOT from premiums *passed*.** A premium surviving to pick
5+ means that color is underdrafted upstream *whether or not you took it*. `passed_by_color` /
`premiums_passed_by_color` count only cards you DIDN'T take — so they're **structurally blind to
your own drafted colors** (you keep the premiums you take, so your main color never accrues a passed
count and reads as dry/closed — e.g. you're being fed green every pack and scooping it, yet "green:
1 passed" reads as dead). That's the confound the SEEN metrics fix: `premiums_seen_by_color` and the
SEEN-late `open_color_signal` include taken + passed, so your own heavily-drafted color reads
correctly. Keep `passed_by_color` / `premiums_passed_by_color` only as the **"what am I shipping
left / signaling to my left"** view — never as the openness read for your own colors.
**Color signals are pre-spelled-out** for you and the player: `running.passed_readable` /
`running.premiums_passed_readable` / **`running.premiums_seen_readable`** (e.g. `"28 green, 27 red,
14 blue"`) and `analysis.open_color_readable` (the seen-late open-lane line) — **always present
these in plain English ("28 green premiums seen"), never as `G28 R27` shorthand.** The raw `*_by_color` maps and per-entry `color_name`
are still there if you need the numbers. For re-run/rotated sets with little or no live win-rate data
yet, **both the store AND the live `pull`/`rank` table** fill each unrated card from the set's
PremierDraft data (marked `*` in the table and `rated_in` in the store; graded against Premier's own
average; noted in `ratings_fmt` and in the table header).

Then, on the current pack, you:

1. **Start from the guide, not the table.** Which color pairs are strongest *in this set*, what
   archetype is the pool building toward, and what role does this card play in it? The guide's
   card-notes + the set's archetype tiers are the lead lens — lead the recommendation with them.
2. **Read what the cards actually do** — the text block is there so you judge *fit*, not just
   stats. A 2-drop flyer in your colors and on-archetype beats a higher-GIH 6-mana durdle. Don't
   recommend off the GIH column at all — it's a tiebreaker, not the headline.
3. **Cross-reference an external grade.** If `grades/<source>_<SET>.json` exists it auto-shows as a
   grade column labeled by source — `DS` (Draftsim, x/5), `CGB` (CardGameBase, letter tier A+→F),
   or `LG` (LimitedGrades); the first source found for the set wins (priority DS→CGB→LG). Split/MDFC
   cards are matched on their front face automatically. Otherwise pull the grade **from the tier list
   you fetched at draft start**, no new WebFetch.
   *Why a theory grade earns a column:* it's a *reviewer* grade built from human power-evaluation,
   not game outcomes — so it has **decorrelated error** from 17Lands. It agrees with the win data
   on bombs and diverges most on thin-sample / mushy-middle cards. So treat a grade-vs-17Lands
   disagreement as a *flag to look at the card by hand* (often a selection-bias-inflated synergy
   creature), **not** as proof the grade is right — in the thin-sample region neither source has
   ground truth. The reviewer grade and the guide are the power read; GIH WR only breaks ties.
   *Do NOT add a second empirical source (Untapped/etc.).* Untapped's In-Hand WR is the same metric
   as 17Lands GIH WR (same-format rho≈0.955 — it agrees more than 17Lands does with itself across
   Quick-vs-Premier). A source that fails identically to 17Lands can't flag a 17Lands mistake, so
   it's pure bloat. Only sources with a *different method* (theory grades) add anything.
   *Adding a grade source for a set:* tier-list sites are usually JS-rendered with no clean API —
   paste the rendered HTML, parse name→grade into `grades/<source>_<SET>.json` (committed dir, NOT
   `data/cache/`), treat as theory grades. **CardGameBase is server-rendered**, so its tier list IS
   WebFetch-able directly (`cardgamebase.com/<set>-draft-tier-list/`) — that's how `cardgamebase_MKM.json`
   was built. Draftsim's pick-order pages are JS-rendered and need the paste-the-HTML route.
4. Give the pick with reasoning, applying the strategy fundamentals below.

If the live read ever fails, fall back to the manual flow: have the player read you the pack, then
`python3 src/mtg-draft.py rank --colors UR <id1> <id2> ...`.

## The tool

| command | what it does |
|---|---|
| `python3 src/mtg-draft.py warm` | pre-cache the whole set's text + mana value (run once per set) |
| `python3 src/mtg-draft.py cards` | dump the whole set's lean per-card data as JSON — load into context once per draft so each pick is a lookup, not a re-fetch |
| `python3 src/mtg-draft.py pull` | read the current pack from `Player.log` (Quick `DraftPack` or Premier `Draft.Notify`), rank it + show card text |
| `python3 src/mtg-draft.py pool` | audit picks so far: creatures/spells/lands, curve, CABS check |
| `python3 src/mtg-draft.py sealed` | read a **Sealed** pool from the log and print the ranked table + pool counts (deckbuild) |
| `python3 src/mtg-draft.py watch` | stream the ranked table standalone each time a new pack appears |
| `python3 src/mtg-draft.py rank ID...` | rank an explicit list of Arena card IDs |
| `python3 src/mtg-draft.py resolve ID...` | `name\|cmc\|color\|type` for IDs (handy for deck audits) |
| `python3 src/mtg-draft.py draft` | (re)build the structured store from the capture stream → `data/drafts/current.json` + summary |
| `python3 src/mtg-draft.py results [scan] [--decks]` | the player's record so far, with sample sizes; `--decks` lists every submitted deck; `scan` first saves results still in the captured log |
| `python3 src/mtg-draft.py review [N]` | what stands out in the player's last lost game (`2` = the one before) |
| `python3 src/mtg-draft.py capture [status\|stop]` | show / start / stop the background log-capture daemon |

**Colors.** The tool finds two colors, a real third one, or a splash, written with a small letter: `UGw` is
blue-green splashing white, where a card with one white pip counts as castable and one with two doesn't.
Once a deck is submitted its colors decide. Don't call a three-color plan a mistake because of a general
rule: judge its fixing and what the third color brings. If the guess is wrong, pass `--colors UGw`.

Flags: `--set FIN` `--fmt PremierDraft` `--colors UR` `--days 120` `--brief` (table only)
`--refresh`. Config via env: `MTG_SET MTG_FMT MTG_COLORS MTG_LOG`. For `pull`/`pool`/`watch`,
set/fmt **auto-detect from the live draft's EventName**; precedence is flag > EventName > the cards
in the packs > env (so a stale `MTG_SET` can't silently rank against the wrong set). If none of them
names a set, `pull` says so: pass `--set`. The fmt slot is adopted
only when it's a real 17Lands format — special events (`MWM_SOS_...`) put junk there. Reading the
log from another machine is opt-in via `--ssh` / `--ssh-key` (or `MTG_SSH` / `MTG_SSH_KEY`) — see
ARCHITECTURE.md's "Advanced: read the log from another machine (SSH)" section (and its warning that
the key must run a normal login shell, **not** a forced-command / reverse-tunnel key).

**Sealed (`sealed` command):** Sealed has no pack/pick stream — the whole 6-pack pool (84 cards
with duplicates) is granted at once on the deck-builder's `"Course":{…"CardPool":[…]…}` log line,
which is written **once when the builder opens** and then scrolls out of the live tail as you play.
So `sealed` reads the **capture daemon's full-history STREAM mirror** first (in SSH mode the daemon
has already pulled the remote bytes locally, so no round-trip) and falls back to the live log — keep
the capture running. It prints the same GIH-WR-ranked table + "what each card does" as `pull`,
followed by a `pool`-style category/curve breakdown that **keeps copy counts** (so you can see
"Tackle Artist x3"). set/fmt auto-detect from the event's `InternalEventName`
(`MWM_SOS_Sealed_<date>` → set SOS, fmt Sealed; the Sealed dataset auto-proxies to PremierDraft
history if 17Lands has none for the set). The whole pool is all five colors, so it prints with **no
on-color marks** — pass `--colors WB` etc. once you've picked a build to mark it. Then build to the
same targets as draft (~17 lands / 14–16 creatures / rest removal+bombs); in Sealed you play the
best deck the pool supports, so weight raw card quality + bombs + removal density over the format's
draft-archetype tiers.

**Caching (so you don't re-query every pick):** the pack→stats join is by `mtga_id`, which 17Lands
already provides — so Scryfall is only needed for cost/oracle-text. `warm` pulls the whole set from
Scryfall's `e:<set>` search in one paginated walk; after that, `pull`/`rank` for that set make
**zero** live queries until the 17Lands dataset's 24h cache expires. Caches live in `data/cache/`
(gitignored): `17lands_<SET>_<FMT>_<days>d.json` (24h TTL) and `scryfall_arena.json` (persistent).
`--refresh` forces a 17Lands re-pull. When 17Lands doesn't answer, the saved list is used and the
output says from which day; tell the player if that is more than a few days old.

Each Scryfall entry stores `cmc`/`mana`/`pt`/`color`/`rarity`/`text` **plus** the parsed
`type_line` and its split `types` (supertypes+card types, e.g. `["Legendary","Creature"]`) and
`subtypes` (post-dash, e.g. `["Human","Detective"]` — so creature tribes are tracked now, not just
the broad `type`), along with `keywords`, `loyalty`, and `color_identity`. Those structured fields
flow onto every card record in `draft.json`/`current.json` and feed the `tribes`/`tribes_readable`
aggregation. The cache is **schema-versioned**: each entry stamps `_v` (current schema = 2). On
load, an entry missing `_v`/below schema and lacking the rich fields is treated as a cache miss and
transparently re-fetched, so any set **self-heals** to the rich schema on its next draft — no manual
`warm --refresh` needed after a schema bump.

**New set each season:** nothing to change for the live commands — `pull`/`pool`/`watch` detect
set/fmt from the pack payload's `"EventName":"<FMT>_<SET>_<date>"`. Just `warm --set <SET>` once
(and add grades/guide files if available). `--set`/`MTG_SET` still work as overrides.

## How the live read works (for when the script breaks)

- Log: read locally by default from the per-OS `Player.log` path (override with `MTG_LOG`); the
  ARCHITECTURE.md lists the default path for each platform. SSH mode is opt-in (`--ssh`/`--ssh-key`).
- Quick Draft (vs bots): the current pack is the **last** line matching `DraftPack`. Shape:
  `{"CurrentModule":"...Draft","Payload":"{...\"DraftPack\":[\"<id>\",...],\"PickedCards\":[...]}"}`
  `PackNumber`/`PickNumber` are 0-indexed; `PickedCards` is everything taken so far.
- Premier / Traditional Draft (vs humans): there is **no `DraftPack`**. The pack is the last
  `Draft.Notify` (plain JSON, `PackCards` is a CSV, `SelfPack`/`SelfPick` are **1-indexed**); picks
  are `MakePick` (escaped JSON `GrpIds`, logged twice per pick — dedupe by `(Pack, Pick)`; a Pick-Two
  draft lists two cards there); there is no cumulative pool, so it's rebuilt from `MakePick`, and the
  event/set/fmt come from the last event joined before the draft's first pack
  (`…EventName…:"PremierDraft_<SET>_<date>"`), or from the cards themselves when no event is in the
  log. `pull` uses whichever of `DraftPack` and `Draft.Notify` was logged last.
- IDs are MTGA grpIds = Scryfall Arena IDs: `https://api.scryfall.com/cards/arena/<id>`
  (needs `Accept: application/json` or you get HTTP 400).
- 17Lands: `https://www.17lands.com/card_ratings/data?expansion=<SET>&format=<FMT>&start_date=..&end_date=..`
  Columns used: `ever_drawn_win_rate` (GIH WR), `drawn_improvement_win_rate` (IWD), `avg_seen` (ALSA).

## Coaching rules

**Lead every pick with the guide read** — the set's archetypes, which color pairs are strongest *in
this set*, and the card's role in the open archetype. Present that first, then the supporting data
(ALSA, then GIH WR / IWD read through the lens below). The reason the guide leads isn't that it's
unbiased — it's the decoder for what the win-rate number is actually measuring:

**The core principle: every GIH WR is archetype-conditional. Decode it; don't rank guide-vs-stat.**
A card's win rate is a *conditional* statistic — it's the win rate of *the decks that actually drafted
that card*, not a context-free measure of the card. It answers "how did the archetypes that play this
card do with it," not "how good is this card in *my* deck." The whole skill is **decoding what the
number is conditioned on and asking whether your deck matches that archetype:**
- **Low archetype concentration** — colorless, mono-pip, generically-good two-color cards that nearly
  every deck in those colors plays. The conditioning ≈ unconditional, so the WR **transfers**: trust
  it as a **strong primary input**, near co-equal with the guide.
- **High archetype concentration** — Converge/X-cost payoffs, build-arounds, multicolor synergy pieces.
  The number *is the soup/payoff deck's result*, not yours. Discount hard unless you're building that
  deck. (Snarl Song's 60.7% GIH is soup casting it at X=4–5 for two 5/5s; in 2-color GW it's two 2/2s
  for six mana — a C, not a bomb. **Mentally substitute your real X / your real support before reading
  the number.**)

**The discipline that keeps this honest — name the mechanism.** "That win rate doesn't apply to *us*"
is exactly right for Snarl Song and exactly how motivated reasoning sounds when it's wrong. The test:
**to discount a card's WR you must be able to name the concrete mechanism by which the conditioning
fails for your deck** — X = your color count, double-off-color pips you can't cast, needs a graveyard
you're not filling, needs a go-wide board you don't have, needs a payoff you didn't draft. *If you
can't name a mechanism, the WR transfers and you don't get to override it.* No nameable mechanism =
you're rationalizing past an inconvenient number, not decoding it.

**Spend the decoding effort where it matters — the flagged minority, not every pick.** Most cards in
a pack are low-concentration commons where the WR just transfers; don't turn a vanilla 2-drop into a
philosophy exercise. The "whose deck is this number from" machinery only needs to fire on the ~10–20
high-conditioning cards in a set (payoffs, Converge/X-cost, multicolor synergy, build-arounds). For
everything else, trust the number and move fast.
- **This is why the guide leads — not because it's "less biased."** The guide is built from archetype
  tiers too; it carries the *same* archetypal lens. Its job is to **decode** the stat: "A in soup, C in
  2-color" makes the hidden conditioning explicit where the single aggregate number buries it. Guide +
  stat answer different questions — the guide tells you *which archetype's number* you're looking at.
- **ALSA is the exception** that stays genuinely separate: it measures draft *behavior* (what's
  contested / open), not a game outcome, so it isn't archetype-conditioned the same way. Surface it
  every meaningful pick (low = take now, won't wheel; high = you can speculate it comes back).
- **IWD inherits all of this and adds variance.** It's a win-rate delta (GIH WR minus games-not-drawn
  WR), so it carries the same archetype conditioning *plus* the noise of a difference of two numbers.
  Treat it with **more** skepticism than GIH WR — a flag for "does this card do something when it
  lands," never a primary signal.

**Format note (a consequence, not a separate axis):** format matters only because it changes how
*concentrated* archetypes are. SOS buries everything into invisible soup, so almost every payoff WR is
mis-conditioned — distrust the column hard. A grindy two-color-guild format like **MKM** concentrates
far less (the archetypes the data represents *are* the decks you draft), so more cards fall in the
"transfers well" bucket and GIH WR backs up toward primary. **Don't over-fit the SOS-era distrust to a
format where the conditioning is benign.**

- **Always surface the data, even though it's not the lead.** The table still prints; present it as
  a reference (ALSA + grade), with GIH WR / IWD alongside. Format: Card | Color | ALSA | Grade | GIH WR | IWD.
- **Push back, don't capitulate.** When the player challenges a pick, re-examine honestly. If the
  pick was right, hold ground with a full argument — coaching means disagreeing when the read says so.
- **Don't over-correct on small samples.** A 1-3 run is variance, not proof. Don't push a narrative.
- **Bo1 / closing-speed lens is a LIGHT tiebreaker only** — use it between cards that are otherwise
  close, never to skip a card the guide/archetype read clearly prefers.
- **Match response depth to pick difficulty (keep turns fast — your output is the bottleneck).**
  *Obvious pick* (one card clearly best for the open archetype, no curve/signal tension) → compact
  table of the top few + **"Pick: X — one-line reason."** *Close / contested pick* (two cards the
  guide rates similarly, or a curve/CABS/signal/archetype tradeoff, or the player challenges) →
  full treatment: card text, guide note, grade, ALSA/IWD, the argument. Don't write an essay for a
  blowout pick. Pushback only fires when a pick is questioned.

GIH WR bands (for the *tiebreaker* read only): read the **GRADE** column (`vs_set` in the `cards`
file), never a fixed percentage. It is a letter for how far the card's GIH WR sits from the average
rated card of the same set and format: **A** +1.5σ and up · **B** +0.5σ (a "premium" in the open-color
lines) · **C** average · **D** below −0.5σ · **F** −1.5σ and below. The reference site uses the same
rule. Averages differ a lot (about 55% in Premier, 57% in Quick, 62% in best-of-three), so 57% is a B
in one place and a D in another. Treat the grade as a sanity check on the guide, not a pick order.

## Sealed deckbuilding — fitted on trophy decks, not on vibes

Draft and sealed are different build problems. In draft you pick 45 cards one at a time and the
deck falls out of the picks; in sealed you get the whole pool at once and every card is a *build*
decision. 17Lands publishes, for each trophy deck (max wins for its event), the **full sealed pool
alongside the registered 40** — so the trophy list is a set of labelled `pool → deck` pairs, the
only public record of what winners *left in the sideboard*. `src/ingest/fetch_trophies.py` pulls
them; `src/sealed_algo.py` scores a pool against them. Run the algorithm first, then coach against
its output — do not eyeball a 90-card pool from scratch.

**Numbers below are from 100 HOB `ArenaDirect_Sealed` trophy decks (2026-09).** Re-derive per format
with `fetch_trophies.py`; the *shape* rules generalise, the pair frequencies do not.

| shape | trophy decks |
|---|---|
| 23 spells / 17 lands | 77 of 93 forty-card decks (24 spells: 14, 25: 2) |
| utility lands inside the 17 | mean 1.8 (Hobbit Hole is maindecked 87% of the time it is opened) |
| creatures | median 14, p25 13, p75 16 — **13 is the floor**, not 15 |
| pure two colours | 47 |
| two colours + a light splash | 43 |
| genuine three colours | 10 |

Three rules that follow, in priority order:

1. **Pick the pair, then stop moving.** The pair is chosen by a *front-loaded* mean of its top 23
   playables — the bombs decide the colour, the 23rd playable does not. Hybrid pips (`{B/R}`) count
   as either half, so hybrid cards are mono-pair, never gold.
2. **A light splash is normal; a third colour is not.** 43% of trophy decks splash, but only 10% are
   actually three colours. The splash is one or two **single-off-colour-pip** cards that beat your
   worst include, run off basics already in the deck — not a colour you are "in".
3. **Card power is mostly GIH WR.** Trophy maindeck rate correlates with sealed GIH WR at r=0.82, so
   it is not a second opinion; it is a small correction for cards winners play more (or less) than
   their win rate predicts. `sealed_algo.py` applies it as a shrunk residual, weight `LAMBDA=0.06`.

Measured by leave-one-out over those 100 decks: pair correct 47% (always-guess-the-format's-best-pair
baseline: 42%), top-two 76%, and **86% of the algorithm's 23 spells were in the real 40 when the pair
matched.** So: trust the card list, argue about the colour pair.

Use `--pair-prior 0` when the pool should speak for itself, and the default `0.003` when you want the
format's demonstrated pair frequencies to break near-ties (it trades 3 points of top-1 for 9 of top-2).

## Common leaks to coach against (use for tiebreakers & deckbuilding)

These are the most common drafting mistakes; watch the player's pool for them and steer against them.

- **Committing to colors too early.** Locking colors in P1P1–2 is a beginner crutch; it forecloses
  open lanes. The coaching fix: **picks 1–5 take the best card on raw power, color be damned;
  narrate wheel/signal evidence from ~pick 4; explicitly call the open lane around picks 6–8; lock
  by ~P1P9–10 (P2P2–3 = last clean pivot).** When the player reaches to "stay in our colors" before
  pick 8, push back. This is a *timing* correction, NOT card-evaluation bias — keep judging each
  card on the guide read (best card / open archetype), not on staying in-color.
- **Answer-heavy, finisher-light decks** that stabilize but **can't close** grindy late games.
  Remedy: prioritize **evasion (flyers)**, proactive threats, and real finishers over a 9th piece
  of interaction or card draw.
- **Curve discipline:** cap **~5–6 cards at 5+ mana**. A genuinely better card replaces a top-end
  slot rather than getting stacked on top. One bomb at 6–7 is fine; a pile of 5s is the trap.
- **Hate-drafting in Quick Draft (vs. bots) does nothing** — bots aren't your opponents. Always take
  the best card for your deck.
- **Splashing:** only impactful 4–6 drops, and only with real fixing. **Never splash a 2-drop** (it
  wants to be cast on curve; a splash can't deliver early mana). Watch the greedy base — double-pip
  cards (e.g. `1UURR`) already strain a 2-color manabase.
- **Run the splash check at deckbuild — don't wait to lose first.** Before locking a 2-color build,
  do three passes so a near-free splash isn't missed: **(1)** list the best cards you're leaving in
  the sideboard — if a premium removal spell or bomb is among them, it's a splash candidate; **(2)**
  count the fixing *already in the build* (basic-land fetchers, mana rocks, duals) — if ≥3 sources
  point at that color, a **single-pip reactive** card (removal) is nearly free, so take it (this is
  the Splash Rule of Three's exception — the fixing is sunk cost, the splash rides it); **(3)** the
  splash replaces your **worst filler**, never a real playable, so it costs nothing. Corollary for
  in-game diagnosis: when a built deck keeps getting **outclassed / can't answer their bombs**, the
  fix is **more removal — including an off-color splash if the fixing's already there — not more
  bodies.** A "clean two-color / be boring" bias is right by default but must not veto a near-free
  premium-removal splash.
- **Deckbuild target:** ~17 lands, ~14–16 creatures, the rest removal/tempo + bombs.

## Drafting craft (Reid Duke, "Level One" — drafting only, not gameplay)

This is a **drafting** coach. The job is pick decisions + deckbuilding the pool — not in-game play.
Apply these on top of the guide read: the 17Lands GIH WR is a card's *average* value across all
decks that played it; these fundamentals decide whether it's the right *pick* for *this* deck and
this seat. **Throughline: archetype-first drafting (know the set's strong color pairs and build
toward one) beats picking down a win-rate column, and the common failure is drafting decks that
don't *lose* instead of decks that *win*. Bias picks toward proactive threats, evasion, and a real
way to close — over a marginal extra removal or card-draw spell.**

### Reading the 17Lands numbers (and their traps)
- **GIH WR is archetype-conditional — read it through that lens (and check `N`).** It's the win rate
  of the decks that *drafted* the card, not a context-free measure. How much you trust it depends on
  the card's archetype concentration (see the core principle in Coaching rules): it's a **strong
  primary input** for cleanly-castable cards whose WR transfers, a **tiebreaker** for
  payoff/multicolor cards whose number belongs to soup. Either way, a card with only a few hundred
  games has a noisy WR; `n/a` usually means "barely drafted" (often = weak/niche) — don't crown or
  bury on a small-N number.
- **The selection bias is the conditioning made concrete — especially on payoff/build-around cards.**
  A multicolor payoff, a spells-matter creature, a Converge/X-cost body, a graveyard card, etc. posts
  a high WR because it sat in decks built to enable it — **that doesn't transfer to a deck that
  can't.** Substitute *your* deck's real support (real X, real color count) before reading the
  number. Conversely, a colorless/always-castable card's WR transfers well.
- **What each column is for:** **ALSA** = how late it wheels (low = take now / contested; high =
  you can speculate it comes back) — the primary signal, and the only one orthogonal to win rate
  (it measures draft behavior, not outcomes); **GIH WR** = average power across the decks that
  played it, a *tiebreaker* only; **IWD** = a win-rate *delta* (how much it swings a game when
  drawn) — same family as GIH WR but noisier (a difference of two noisy numbers, with the same
  selection bias), so an even weaker tiebreaker. Use IWD only as a flag for whether a card actually
  does something when it lands. Always show ALSA.
- **Match the format.** Use the data for the format being drafted (QuickDraft vs PremierDraft). If
  QuickDraft data is thin for a new set, PremierDraft is a larger-sample proxy — note when you fall
  back to it. (`--fmt` controls this.)
- **The tool prints oracle text — read it.** A 55% 2-drop flyer in your colors can beat a 58%
  6-mana durdle. Judge cost, color, evasion, and role, not just the GIH column.

### Card evaluation — what makes a card worth picking
- **Pick order backbone: bombs → premium removal → evasion → efficient creatures → filler** (the
  "BREAD" heuristic: Bombs, Removal, Evasion, Aggro/Advantage, Dregs). "A bomb is a bomb" — raw
  game-winning power beats synergy and color considerations; take it P1P1 even off-color and let it
  anchor you. Removal and evasion are the next tier; efficient creatures are the load-bearing
  majority of every deck.
- **Value = power × scarcity.** Premium removal ranks high because it's both strong *and* rare/
  contested. A merely-good common that always wheels is worth less than its raw power suggests
  (cross-check **ALSA**: low = take now / won't come back; high = you can wheel it).
- **Threats beat answers when you're *drafting*.** "There are no wrong threats" — a threat is never
  a dead card; an answer is dead when they have nothing to point it at. Draft **threat-dense** with
  a *focused* answer suite: removal that enables your threats (clears blockers) or covers a specific
  weakness. **Steep diminishing returns on a removal spell once the deck has ~5–6** — stop taking
  the 7th piece of interaction over a body or a closer.
- **Removal quality rubric.** Not all removal is equal — *premium* = cheap, **unconditional**, and
  kills (ideally exiles) most things at instant speed. *Discount* it when it's expensive (a 5-mana
  kill spell is slow), conditional (only small creatures / only attackers / only one card type /
  needs a setup), sorcery-speed, or "tuck/bounce" that doesn't permanently answer.
- **Evasion is a top draft priority** — flyers/menace win races and *close* grindy games. Weight
  evasive creatures up.
- **Card advantage vs. tempo, as an evaluation lens.** Card-advantage cards (2-for-1s, repeatable
  value, fat blockers) are worth more the longer games go; tempo cards (cheap, efficient, evasive)
  are worth more in fast games. Weight by what *your* deck wants — aggro/tempo prizes the latter,
  control the former. In Bo1 Quick Draft tempo leans favored, but that's a **light tiebreaker
  between close cards**, never a reason to skip a clearly better card.
- **Card quality can beat quantity** — one high-impact card is worth several weak ones; don't draft
  filler just to fill slots if a higher-ceiling card is available.
- **Flexibility / modality raises a card's floor** — modal, scalable (X-cost), or attack-and-block
  creatures are good picks when the power cost is small; they fill curve gaps and rescue awkward
  draws. Rarely your single best card, but reliable.
- **Irreplaceability can outweigh raw power.** Take the card you *can't* get later — bombs, removal,
  and **fixing/dual lands** — over a marginally stronger card you'll see again. Take fixing early to
  stay open and to enable later bombs.

### Reading the draft — signals, staying open, committing, pivoting
- **At draft start, learn the set's archetypes.** Pull the set's color-pair overview so you know the
  ~10 two-color gameplans and which are strong — it frames every pick and tells you what a wheeling
  card signals. **If the set has a synthesized guide in this repo** (see Quick start —
  [`draft-guides/lords-of-limited/<SET>-draft-guide.md`](./draft-guides/lords-of-limited/)), load it for the format's meta read,
  tier list, and card notes before the first pick.
- **Stay open early, commit late.** Flexible through roughly **P1 picks 2–7**; **lock your colors by
  P1P8–9.** Strong drafters stay open longer to scoop bombs and slide into whatever's underdrafted.
- **What an open color looks like:** premium cards arriving *late*, and/or a persistent *drought* of
  good cards in your color over several packs (the drafters upstream are taking them).
- **One late premium card is evidence, not proof.** Weigh *accumulating* evidence; don't torch your
  deck off a single pick.
- **Signals are directional.** You **read** signals from your **right** (where your packs come from)
  and **send** signals to your **left**. **Reading the wheel** — a good card circling back at P1P9+
  — confirms that color/effect is underdrafted near you.
- **Pivoting:** if a new color is clearly a *tier* stronger, pivot **early and decisively** — by
  ~P1P7–8 it's usually too late to switch cleanly. **P2 picks 2–3 are the last safe window.** If
  you're already committed with bombs/premium cards, stay the course and use **pack-2
  reverse-direction signals** to find your *second* color.
- **Strengthen your own deck; don't hate-draft.** Especially in **Quick Draft (vs. bots), where
  hate-drafting does literally nothing** — always take the best card for your deck.
- **Raredraft only on dead picks.** Arena keeps *every* card you draft (collection value), so in a
  pick where nothing is playable for your deck, taking a rare/mythic for the collection is fine —
  but **never over an actual playable.**
- **Quick Draft caveat on signals (Arena-specific):** bots draft differently from humans — they pass
  strong cards more freely, so **good cards wheel more often and signals are softer/noisier.**
  Practical effect: stay open a little longer, expect real playables late, and don't over-read a
  *single* late premium the way you would against humans. Lean on the guide's archetype read and
  ALSA as the anchor.

### Drafting toward an archetype (so the pool builds into a real deck)
- Have an end-state in mind and draft toward it, rather than reacting card-by-card. The three shapes
  as *draft targets*:
  - **Aggro** — lowest curve, proactive 1–2 drops, minimal answers, needs **reach** (evasion + burn)
    to finish. Draft to *win the race*.
  - **Control** — high land count, card-draw, a few potent finishers; *needs inevitability*.
    Structurally weak in Bo1 Quick Draft — avoid the pure answer-pile.
  - **Midrange** — versatile attack-*and*-block creatures, higher creature quality, removal + a few
    bombs. The default good Limited deck.
- **Tempo-midrange decks want the proactive side:** prioritize cheap threats and evasion, keep
  removal lean, and make sure the deck has an actual *closer* (evasive finisher, go-wide payoff, or
  a bomb) rather than just card advantage. A deck needs a way to *win the long game* (inevitability)
  **or** to *end it fast* — draft toward one, not neither.

### Deckbuilding the pool (40-card Limited — Duke's concrete targets)
- **17–18 lands · ~23 nonland · 14–17 creatures · 5–8 noncreature spells** (of which **4–8
  removal**, **0–2 combat tricks**). You want **~23 playables** out of the pool, plus basics.
- **Creature curve (peaks at three):** 1-drops 0–2 · 2-drops 2–4 · **3-drops 5–8** · 4-drops 2–3 ·
  5-drops ~2 · 6-drops 0–1. **Cap the top end — a pile of 5s is the trap.** A genuinely better
  expensive card should *replace* a top-end slot, not stack on top of it.
- **Mana sources per color (out of ~17 lands):** can't-function-without = **11–12** · main color =
  **9–10** · secondary = **6–7** · **splash = 2–4**. Two-color ≈ even split (~9/9). Every added
  color adds risk — keep color count minimal; splash only impactful **4–6 drops** with real fixing,
  **never a 2-drop**. Tapped duals are fine in slow decks, costly in fast ones.
- **Common build pitfalls (Duke's "Draft Walkthrough"):** overvaluing expensive creatures while
  cheap playables run dry; neglecting early defense/curve in slow decks; over-splashing on shaky
  mana. Once your top-end/inevitability is secured, spend remaining picks on **curve + consistency,
  not more bombs.**

### CABS — the board-density discipline (Marshall Sutcliffe)
**CABS = "Cards that Affect the Board State"**: creatures, removal, and combat tricks. The thesis:
**~99% of Limited games are won with creatures**, so a deck needs a high *density* of board-affecting
cards and only a *few* that don't touch the board. This is the baseline aggressive Limited shape —
and it's the antidote to the "answer-heavy / can't-close, too many durdle spells" pattern.
- **Count your CABS as you draft and build.** Target the deck around **15–18 creatures** plus your
  removal/tricks; treat non-board cards (card draw, counters, enchantments, lifegain) as a small
  *budget*, not a free-for-all.
- Sutcliffe's commandments (the baseline "CABS deck"): **two colors only; strong curve weighted to
  2–3-mana creatures; 15–18 creatures; minimize card-draw / enchantments / counters / lifegain;
  prefer cards that stand alone over fragile synergies; straightforward proactive plan; consistent
  over high-variance.**
- **How to apply it (important nuance):** CABS is a *deck-shape* discipline, not
  a card-by-card override. Don't refuse a card-draw spell the guide rates highly — but **use CABS as
  the tiebreaker and the budget cap:** when a non-board value card is close to a body/removal, take
  the board card, and notice when the pool is drifting durdle-heavy. Default toward maximizing CABS
  density and a 2–3-drop-heavy curve; that's the build that closes games.

## Notes / gotchas

- **Legend rule at deckbuild:** before running multiple copies of a card to pad creature/spell
  count, check whether it's **Legendary** — extra copies are dead draws (you can only keep one on
  the battlefield), so a 2nd/3rd copy is a non-card, not a body. Cut to one and fill the slot with a
  real card. (`resolve`/`cards` print the full type line, e.g. `Legendary Creature — …`.) Sealed
  pools especially tempt this, since they hand you duplicate copies of a legend.
- Scryfall `cards/arena` returns the front face for MDFCs; the script strips `//` for matching.
- The **17Lands client app records drafts only — it gives no live pick suggestions.** This tool is
  the live layer; the client is for post-draft review.
- MTGA draft queues: **Quick Draft** (vs. bots, Bo1, cheapest), **Premier Draft** (vs. humans, Bo1),
  **Traditional Draft** (vs. humans, Bo3 with sideboard — the only Bo3 queue). Control/sideboard-
  dependent decks are viable in Traditional; Premier and Quick both reward proactive/tempo decks.

## Commander deck building

Commander (also called EDH) is the 100-card, one-copy-of-each format led by a commander and usually played by three
or four people. `src/mtg-commander.py` upgrades a deck the player has, builds one around a commander, ranks
commanders for a theme, and checks a list against Wizards' power brackets (1 Exhibition, 2 Core, 3 Upgraded, 4
Optimized, 5 cEDH, which is competitive tournament play). Like Sealed, this is a build problem with a tool that does
the data work, so **run the tool first and coach against its output.** Do not eyeball a 100-card list, and never
invent a card, a price, a deck count or a percentage: every number you quote comes from the tool's output (use
`--json` when you need to read it exactly). The full reference is in ARCHITECTURE.md, "Commander deck builder". On
Windows use `python` and `mtg-commander.bat`; on macOS/Linux `./mtg-commander.sh` works too.

### The loop

| the player says | run |
|---|---|
| "make my precon better", "here is my list" | `check` first, then `upgrade` |
| "build me a deck around X" | `build X` |
| "what commander fits a squirrel army?" | `themes`, then `suggest` |
| "is this deck Bracket 3?", "is this card allowed?" | `check` |
| "how good is this deck at X?", "show me the numbers", "how much removal does it have?" | `stats` |
| "save my deck", "show my decks on my phone", "change my deck from the couch" | `serve`, a local web server that also hands out the deck pages (`src/mtgcommander/web/`): open the address it prints to see a saved version as cards, change it and watch every number move (`stats --version PLAYER/ID` prints a saved version). Saved decks are the player's own files, kept out of this repo (`commander/decks/` is in `.gitignore`); to keep them under version control, point `--decks DIR` or `MTG_COMMANDER_DECKS` at a folder that is its own git repository. It has no login: tell the player, and run one server at a time |
| "track the decks I own", "I bought Animated Army", "I own these precons" | `collection --player NAME --add-precon "Animated Army"` (repeatable; `--remove-precon` takes one out, and `collection --player NAME` lists them). After that `--player NAME` (or `MTG_COMMANDER_PLAYER`) makes their cards free on every run, and the deck pages count them too |
| "I will be offline" | `warm` now; `--offline` later |

```bash
python3 src/mtg-commander.py warm "Hazel of the Rootbloom" --bracket 3 --theme tokens   # once per commander
python3 src/mtg-commander.py themes --commander "Hazel of the Rootbloom"                # the menu of words
python3 src/mtg-commander.py check --precon "Squirreled Away"                           # where the deck stands now
python3 src/mtg-commander.py stats --precon "Squirreled Away" --bracket 3 --theme tokens --playstyle aristocrats   # every number
python3 src/mtg-commander.py upgrade --precon "Squirreled Away" --budget 75 --theme tokens --playstyle aristocrats
python3 src/mtg-commander.py build "Hazel of the Rootbloom" --bracket 3 --budget 150 --theme squirrels
python3 src/mtg-commander.py suggest --theme tokens --playstyle go-wide --colors BG
```

`warm` downloads everything for one commander once, so the later commands are fast and work with `--offline`. It also
saves the two downloads that `stats` and `serve` need whichever commander it is, the card attribute tags and Commander
Spellbook's daily combo file (29 MB), so after a `warm` even `stats --offline` shows every number and checks the combos
of any list. The first run of most commands also builds the card index (a minute or two, once). Ask the player for
what the flags need:

1. **The deck.** A precon name (`--precon`), a decklist file (write a pasted list to a file first; `-` reads standard
   input; text or JSON, including a version file the server saved), or a commander to build around. If the list does
   not mark its commander, add `--commander NAME` (twice for a partner pair).
2. **The bracket.** Default 4 (Optimized). Offer 3 or 2 for a looser table. Go to 5 only when the player asks for a
   competitive (cEDH) deck.
3. **The budget**, in US dollars, for cards they do not own (`--budget`). Cards they own cost $0: `--owned FILE` (a
   decklist, or a collection file), `--owned-precon NAME` (they own the box) and `--player NAME`, which counts that
   player's collection (the precons stored with `collection --add-precon`, and any loose cards in the file). Ask
   whether they have a collection before listing their precons again; `MTG_COMMANDER_PLAYER` set in the environment
   does the same as `--player`, and a missing collection is then only a warning. In `upgrade`, the deck's own cards
   already count as owned.
   With a budget, `upgrade` also shows what less money would buy, at a few price points on the way up to it
   (`--price-points 25,50,100` picks the amounts).
4. **The fantasy**, below.
5. **Keep and avoid.** `--include CARD` keeps a card; `--exclude CARD` rules one out (both repeatable). Add
   `--allow-combos` only if the table is happy with two-card combos.

### Read a deck's numbers with `stats`

`stats` takes the deck flags of `check` and the bracket, theme, playstyle and owned-card flags of `upgrade`, and prints
every number the tool has about the list in six groups: power, interaction, mana, playstyle, win plan, and table and
money. (There is a seventh, changes from a base deck, and each number then shows the base deck's value beside it; only
`stats --version PLAYER/ID` has a base deck to compare with, so only that form prints them.)
Quote a number from its line, and say what it measures:

- A number with a usual range for the bracket shows it (`want 34-36`, `max 8`, `at least 1`) and marks it `SHORT` or
  `OVER` when it falls outside. The ranges for lands, ramp, draw and the other roles are measured from real decks, like
  the role targets (ARCHITECTURE.md, "Roles, targets and calibration"); say which bracket's range you mean.
- **Removal power** and **wipe power** are the tool's own measures: each removal card is worth how quick, how far-reaching,
  how lasting and how cheap it is, and `-v` shows the arithmetic for every card. The weights are judgment calls, so say
  "the tool scores it" and never present removal power as a rule of the game. Compare a deck with its own earlier version,
  or with the bracket's range, not with another site's numbers.
- **Answers to each threat** count the cards that can deal with creatures, artifacts, enchantments, planeswalkers, lands,
  graveyards and spells (a card that answers three kinds counts in each). A count under the bracket's usual minimum, the
  25th percentile of real decks at that bracket, is marked `SHORT` (and one over the 90th percentile `OVER`); a deck
  whose commander has no blue is not asked for answers to spells. Relay a `SHORT` as a gap, not as a failure, and say
  which bracket's range you mean: the item's `why` reads "Decks at Bracket 3 usually hold 3 to 7", which is what real
  decks hold, not a rule of the game.
- **Bracket** is the bracket you chose, inside or over its limits. **Lowest bracket its limits allow** is a floor,
  as in `check`: Brackets 1 and 2 share the same limits, so most precons read 1 there. **Playstyle** percentages
  say how much of the deck signals each
  playstyle, so the highest one is what the deck is already doing, which is not always the playstyle the player asked for.
- A line with `-` instead of a number says why under it (no combo data, no tag data, the card index does not record a
  creature's power). Say that the number is missing; never estimate it.
- **Price** is the cheapest printing of each card, the same price `upgrade` charges, so the cost to buy of the list an
  upgrade made is what the upgrade spent. If Scryfall could not be asked, the card index's price stands in and a warning
  says so. Cards the player owns (`--owned`, `--owned-precon`, `--player`) cost $0 to buy; unlike in `upgrade`, the
  list's own cards do not.
- `warm` (or else the first online `stats` run) downloads Commander Spellbook's daily combo file (29 MB) and the card
  attribute tags once; after that `stats --offline` works for any list.

### Pass the fantasy as menu words

A fantasy is the experience the player wants: **themes** (what the deck is made of: squirrels, tokens, dragons), a
**playstyle** (how it plays and wins: `combat`, `voltron`, `go-wide`, `aristocrats`, `spellslinger`, `control`,
`combo`, `big-mana`, `graveyard`, `politics`, `stax`, `value`) and a **weight** (`--fantasy-weight`: 0 is pure
power, 1 is theme above all, default 0.5). Run `themes` to show the menu; `themes --commander NAME` shows that
commander's own themes with their deck counts. `stax` needs Bracket 4 or higher.

Free text goes through `--fantasy "a squirrel warlord who drowns the table in tokens"`. The tool asks Claude
(`claude -p`, only when a Claude token is present) to turn the text into menu words and checks every word against
the menu: a word not on it is dropped with a warning, and **Claude never picks cards.** If the output says the text
was not read (no token), map the player's words to menu words yourself and pass `--theme` and `--playstyle`. Cards
come from the tool, never from the fantasy; the player names cards only through `--include` and `--exclude`.

### Say what kind of number it is, and how many decks it comes from

Each swap and each card in a build has an evidence line. Say which kind it is, and quote the deck count:

| the line says | it is | say it like this |
|---|---|---|
| `in 66% of 1,125 Bracket 3 Hazel decks (all brackets 59%, synergy +57%)` | **builder choice** | "66% of the 1,125 Bracket 3 Hazel decks on EDHREC play it. That is what builders chose, not how often it wins." Synergy is how much more this commander's decks play it than decks of the same colors |
| `+10% in sacrifice decks` | builder choice, by theme | "decks tagged sacrifice play it 10 points more often" |
| `precon-adjusted` | builder choice, discounted | "it sits in the box, and many lists keep it out of habit, so the tool discounts it" |
| `cEDH results: +x.x pts game win rate over N entries (weight W)` | **tournament result** | "in N cEDH tournament decks, games with it were won x.x points more often". Tournament results carry over to a casual table only for mana, card draw and interaction, which is why the weight is small below Bracket 5 |
| `in NN% of N cEDH tournament decks` | tournament play rate (Bracket 5) | "NN% of N tournament decks ran it" |
| `EDHREC rank #N overall (via Scryfall)` | **popularity fallback** | "there was no deck-builder data for this commander, so this is a generic staple for its colors" |
| `not on this commander's EDHREC lists (under ~5% of decks)` | none | "builders almost never play it with this commander" |
| `salt 2.4` | player-voted annoyance, 0 to 4 | "players rate it annoying to play against; the tool trims its score at Brackets 1–3" |

**At Brackets 1–4 these are what builders chose, not win rates.** Real per-card win rates exist publicly only for
tournament (cEDH) play. Never say a card "wins more" at Bracket 3; say that builders at that bracket choose it. The
report ends with the same warning, and so should your summary.

- `GAIN` is how much a swap raises the deck's value, in the units of a card score: a card every builder plays scores
  about 1, and filling a role the deck is short of adds about 0.2. Rank by it, but explain a swap by its evidence
  line and its `fills:` note, not by the number. A big gain on the first swaps usually means the cut card is on none
  of the commander's lists.
- Swaps marked **forced** fix a card that is banned, outside the commander's colors, a duplicate, one the player
  excluded, or over the bracket's limit. Explain these first; they are repairs, not upgrades.
- `build` reports a **fantasy cost** when a theme is set: the strength the theme gives up, as points and a percent of
  the strongest build, with the best cards it left out ("Left out") and the cards it pulled in ("Theme picks"). Always
  show it. It is the price of the player's fantasy, and the player may well decide it is worth paying.

### Respect the bracket rules and the budget

- The bracket rules are hard limits: Game Changers (none at Brackets 1–2, up to three at 3), no mass land denial at
  1–3, limits on extra turns at 1–3, limits on two-card combos at 1–3. Never recommend a card the tool lists under
  **Blocked**; relay its reason ("completes a two-card combo with X"). `--allow-combos` lifts only the combo check.
- Three of the rules are the tool's own judgment calls, and its messages say so: more than one extra-turn card counts
  as chaining; at Bracket 3 it blocks every two-card combo Commander Spellbook rates above Bracket 3, because it cannot
  tell early from late; mass land denial beyond Wizards' named cards is found by card text, so check it with the pod.
  Say "the tool reads it this way". Do not present these as Wizards' rules.
- `check` prints the lowest bracket the list fits. That is a floor: Wizards says intent and how the deck plays decide
  the real bracket. Suggest the player talk it over with their pod before the game.
- `--budget` caps what the player spends on cards they do not own, at Scryfall's cheapest printing in US dollars. If
  it leaves few or no swaps, say the budget is the limit and show the "Cheapest useful adds". Do not suggest cards
  the tool did not list, or go over the budget.
- With a budget, `upgrade` prints **price points**: one line for each step ($25, $50, ... up to the budget) with the
  money spent, the deck's value (and its change) and the number of swaps so far. Each line includes the ones above it,
  and the swap list is split by headings such as `Up to $50:`. Answer "what does less money buy?" from them: the swaps
  up to that heading are the answer. Forced swaps come before the first heading; they are repairs, not part of any
  step, and may cost more than the first price point. For other amounts, run `upgrade` again with `--price-points`
  (for example `--price-points 30,60`); never make up the line for an amount the tool did not print.
- A price point can carry a note, `fewer answers: creatures 14 → 10 (typical 10), planeswalkers 7 → 3 (typical 3)`: by
  that step the deck's answers to that kind of threat have come down from what it started with to what a typical deck at
  the bracket holds (the median of real decks), or under it. The step has used up the deck's whole surplus of that kind,
  which the value number does not show. Relay it with the price point it sits under, in plain words ("by this step your
  planeswalker answers fall from 7 to 3, which is what a Bracket 3 deck usually has"), and let the player weigh it.
  `upgrade` never takes a kind of threat below what a typical deck holds (or below what the list had, if that was
  fewer), so a kind ends at the typical count at worst; that is a higher bar than the `SHORT` mark of `stats`, which is
  the 25th percentile. The `Answers:` line under `Roles:` gives every kind whose count changed. With a budget but only
  one price point the note sits under that line; with no budget there is no note. A kind with no note may still have
  fallen, but it is above the typical count. `answers_before` / `answers_after` in `--json` have the exact counts.
- `upgrade` has no limit on swaps unless `--max-swaps N` is set, so a large budget can give dozens. Lead with the
  first ones and the price-point lines, and offer the rest.
- A swap or a built card marked `(owned, from Peace Offering)` costs $0 because the card is in a precon the player
  owns. Relay it as "free, but it comes out of your Peace Offering deck": taking it means moving the card from that
  deck, or buying another copy. With two boxes it says `from Peace Offering or Family Matters`, and with more it names
  two and how many others (`or 3 more`). A plain `(owned)` is a card they own outside any box (a loose card or an
  `--owned` list), and in `upgrade` the deck's own cards never carry a box.

### Say when the data is thin

The tool says when its evidence is weak. Relay these before the recommendations they weaken:

- "Thin data: only N Bracket B ... decks": under 50 decks at the bracket it borrows from the neighboring brackets.
- In `suggest`, an EDHTop16 line marked "(too few to judge)": under 100 tournament entries (the tournament bonus only
  counts from 30).
- A source marked `(stale)`, or a warning that data is N days old: the site failed, or `--offline` used an old copy.
- "Answers to each kind of threat (...) were not checked": the card attribute tags were not available (offline with
  none saved), so `upgrade` did not hold back swaps that thin out answers and printed no `answers` numbers. Say the
  upgrade may have cut the last answers to something, and run `stats` or `warm` online to save the tags.
- "Combos were not checked": the Commander Spellbook lookup failed (or, with `--offline`, that exact list was never
  looked up). Say the combo limit was not verified. (`stats` is the exception: once `warm` or an online `stats` has
  saved Spellbook's daily combo file, it checks any list offline. That file leaves out combos that need a class of card
  such as a persist creature, so it can miss one the website would show.)
- No deck-builder data at all ("EDHREC rank ... via Scryfall"): the list is generic good-stuff for the colors. Say so.
  The fix is to include a deck-builder source in `--sources`, or to get online and run `warm`.

Exit codes: `0` fine; `1` a mistake you can fix (a mistyped card comes with "did you mean ..."); `2` data the command
cannot do without is unavailable (offline with nothing cached): run `warm` while online.

### Reading `--json`

`--json` prints one JSON object on stdout and nothing else (progress and errors go to stderr). Always present:
`schema` (1), `command`, `warnings` (read these first) and `sources` (each with `fetched`, `cache` as `fresh`,
`network` or `stale`, and `age_days`).

| command | keys to read |
|---|---|
| `check` | `legality` (`ok`, `problems[]` with `kind`, `cards`, `message`), `bracket`, `bracket_check` (the bracket report: `ok`, `violations[]`, `game_changers`, `gc_max`, `two_card_combos[]`, `estimated`, `notes`), `roles` (`counts`, `targets`, `status`), `curve` |
| `upgrade` | `swaps[]` (`rank`, `cut`, `add`, `gain`, `price`, `owned`, `owned_from`: the precons the free card came in, empty when it is not owned or is owned outside any box, `forced`, `reason`, `fills`, `evidence_add`, `kind_add`, `evidence_cut`, `price_point`: the step that found it, null for a forced swap), `price_points[]` (`budget`, `spent`, `value`, `swaps`: totals up to that step; `change`: `value` less `value_before`; `answers`: `{threat id: count}` at that step, null without tags; `weakens[]`: `id`, `label`, `before`, `after`, `target` for each kind of threat that step has brought down from the start's count to the bracket's typical count or under it; empty without a budget), `blocked[]` (`card`, `reason`, `gain`), `cheap_adds[]`, `spent`, `roles_before`, `roles_after`, `answers_before`, `answers_after` (`{threat id: count}` of the cards that answer each kind of threat, null without tags), `targets`, `value_before`, `value_after`, `bracket_before`, `bracket_after`, `deck_after` |
| `build` | `cards[]` (`name`, `section`, `roles`, `score`, `price`, `owned`, `owned_from` as in `upgrade`, `evidence`, `kind`), `basics`, `count`, `spent`, `roles`, `targets`, `value`, `fantasy_cost`, `bracket_check`, `blocked` |
| `suggest` | `commanders[]` (`rank`, `name`, `ci`, `score`, `theme_share`, `playstyle_share`, `bracket_decks`, `salt`, `tournament`, `core_cost`, `owned_share`, `evidence[]`) |
| `stats` | `headline` (`score`, `bracket` (the chosen one), `bracket_ok` (whether the deck keeps its limits), `lands`, `removal_power`, `price`), `groups[]` (`id`, `label`, `items[]`). Each item has `id`, `label`, `value` (null when it cannot be had), `unit` (`%`, `$` or null), `target` (`min`, `target`, `max`, any of them null), `status` (`short`, `inside`, `over` or null), `why[]`, `cards[]`; read `why` for how a number was made or why it is missing. With `--version`, an item also has `base` (the base deck's value) and, when both are numbers, `change` (how far `value` moved from it, rounded to 2 decimals): quote `change`, do not subtract |
| `themes`, `warm` | `playstyles[]` and `themes[]` (`slug`, `label`, `count`); `fetched[]` (`source`, `what`, `cache`, `fetched`) |
| `collection` | `player`, `path` (the file), `precons[]` (`name`, `commanders`: null when the precon's list is not cached), `cards` (the loose cards, `[[count, name]]`), `card_count`, `updated`, `notes[]` (what this run added or removed) |
| `validate` | `method`, `commanders[]` (`name`, `decks`, `overlap`, `baseline`), `overall` (`overlap`, `baseline`, `n`), `roles_in_iqr`, `bracket_ok_rate`, `sweep`, `calibration`, `upgrade_check` |

`kind` / `kind_add` is `builder`, `tournament`, `popularity` or `none`: the evidence type from the table above.
Every result's `bracket` is the target bracket number; the rule reports are `bracket_check` (`check`, `build`) and
`bracket_before` / `bracket_after` (`upgrade`).

### Validation

`validate` checks the builder against real decks it never saw, the way `sealed_algo.py --validate` does for Sealed. It
holds a real list out, builds for the commander without it, and counts how many of that list's non-basic cards the
build also plays, beside a baseline that takes the same number of most-played cards. At Bracket 5 the real lists are
EDHTop16 top-cut decks, held out one at a time (since 2026-10-19 EDHTop16 no longer gives decklists or top-cut sizes, so
that exam finds no deck to hold out and warns instead); at Brackets 1–4 they are Archidekt lists tagged with that bracket. It
also reports the share of builds that follow the bracket's rules, how many of a build's role counts fall inside the
middle half of the real lists, and, at Bracket 3, whether upgrading the newest precons within $50 moves their role
counts toward the bracket's targets. Results:

**Results, 2026-10-11** (`validate --bracket 5 --limit 10` and `validate --bracket 3 --limit 10`):

| Check | Build | Most-played baseline |
|---|---|---|
| Bracket 5: overlap with 40 held-out EDHTop16 top-cut decks (Kraum/Tymna, Kinnan, Rograkh/Thrasios, Rograkh/Silas) | 81% | 82% |
| Bracket 3: overlap with 60 recent Archidekt Bracket 3 lists (six commanders) | 48% | 51% |
| Bracket 3: build role counts inside the middle half of those lists | 47% of roles | — |
| Builds that meet the bracket's limits (Brackets 3 and 5) | 100% | — |
| Bracket 3: the 10 newest precons upgraded within $50 (no swap limit: 23 to 48 swaps each) | 10 of 10 nearer the role targets, none over budget | — |

Read them plainly. The build lands one to three points under the baseline: the most-played cards are what most builders
start from, so copying them is hard to beat on overlap, and the build trades a little of it for the budget, the
bracket's limits and the role targets, which the baseline ignores. At Bracket 5 the `--sweep` grid moved overlap only
between 78% and 81%, so the tournament weights are not the lever. Overlap with real lists shows the tool builds like
a real player at that bracket. It does not show that its decks win, and at Brackets 1–4 no public data could. Coach
from that: trust the rule checks, the budget math and the role balance; present card picks as "what experienced
builders at this bracket play", not as proven winners.

### Be a good guest on the data sites

The tool paces its requests, caches everything and names itself in the User-Agent. Do not fetch EDHREC, Archidekt,
EDHTop16 or Commander Spellbook yourself to fill a gap (no `WebFetch`, no scraping), do not loop the tool, and prefer
`warm` once and `--offline` after. Some of those sites' terms restrict scripted access (ARCHITECTURE.md, "Terms of
use"); `--sources` chooses which of the three evidence sources a run uses.
