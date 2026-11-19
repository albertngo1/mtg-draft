# TRK — Reddit notes

## Preview season through week one on Arena (2026-10-28 → 11-18)

> Source: **r/lrcast** (primary) + **r/MagicArena** + **r/magicTCG**, posts dated 2026-10-28 → 11-18.
> 3,206 post headers were scanned (529 r/lrcast, 1,396 r/MagicArena, 1,281 r/magicTCG), filtered by
> TRK card names and Limited keywords to 114 candidates, and 60 TRK Limited threads were read in full
> (top 12 substantive comments per thread by score, ~2,200 comments pulled). Pulled 2026-11-18 via the
> arctic_shift archive API (`/api/posts/search?subreddit=…&after=2026-10-28`, paged with `before=`,
> then `/api/comments/search?link_id=…`). Raw JSON is in `data/cache/reddit_TRK/`. **Comment scores
> are the archive's snapshot**, so threads from 11-17 → 18 are under-voted.
>
> **Evidence class:** three layers. (1) Preview-season theory (10-28 → 11-06), (2) paper prerelease
> reports (11-07 → 11-10, sealed, small samples, many off-topic posts about art/UB), (3) Arena week one
> (11-11 → 11-18, draft, mostly survivorship-biased trophy posts). GIH WR below is 17Lands
> PremierDraft as of 2026-11-16 (46k games; set median ≈ 55.3%). Pair win rates as of 11-16:
> RG 58.0, BR 57.9, BG 57.6, WR 56.6, UR 55.9, UG 54.8, WG 53.5, WU 53.2, WB 53.2, UB 49.4.
> Three-colour decks 52.3% vs two-colour 55.4%.

### Format read

- **The reviewers got red wrong, and Reddit noticed fast.** "Every review I saw predicted red to be
  the worst color, now it looks like to be the best" (1xvcidv, 62). The 11-12 early-data post
  (1xu7wuo) listed 12 red cards among the top 23 commons/uncommons. "Red just starts swinging turn 1
  and never stops." **Data agrees:** BR 57.9% and RG 58.0% are the top two pairs. Red commons/uncommons:
  Munitions Enthusiast 61.5%, Transporter Malfunction 61.1%, Khan, Despot by Design 60.4%,
  Cantankerous Captain 59.4%.
- **It is a fast, on-the-play format, not the board-stall format preview season predicted.** Early
  takes said "slowest format in years" (1xtq438). One 11-11 post said every game was 20–60 min
  (1xtv7dd). By 11-12 the counter-replies win: "Current data shows it's the complete opposite of slow"
  (1xtq438). "One of the fastest formats on Arena ever… very big on the play advantage" (1xyribg).
  "Highest disparity of a full size set ever between play and draw winrate" (1xy9eqt). The 11-15
  "format is garbage" post (1xx7r8p): "Better have a turn 2, 3, and 4 creature… being on the draw
  *really* hurts." Mixed: the 11-12 board-stall thread (1xufmos, 42) does exist, and its top reply is
  "whenever there's a set that's not like this, the sub is filled with complaints about curve-out
  decks" (123).
- **Removal is thin. Take every piece.** "It's the worst removal suite of any set in recent memory"
  (1xyribg). "I've had an absolute nightmare drafting removal… ending drafts with 2-3 removal spells"
  (1xufmos). One 7-0 RW drafter: "One set phasers, one genesis wave is pretty much mandatory…
  shields up as disruption" (1xz0tj1). This is why the "if you don't remove it you lose" rares
  (Georgiou, Tribbles, Q) overperform.
- **Black-based Mardu aggro and Golgari are the trophy decks; UB dilemmas is the trap.** One
  #156-mythic drafter: "most success and trophies in mardu… Borgzhov, Rakdos, Boros" (1xvspxf).
  Golgari is "a total brick wall" for red players (1xvspxf), and "golgari is the only synergy worth
  pursuing" (1xvc9e6). UB: "I'm doing everything I can do to avoid being in UB dilemmas right now"
  (1xve0zs). "I really like the dilemma archetype but it seems to be kinda unplayable" (1xzi17s).
  **Data:** UB 49.4% is last by 4 points; BG 57.6% is third. WB Borg is the second-most-played pair
  (12.4k games) but sits at 53.2%. Untapped also had it as a "C" deck (1xp4prl).
- **Soup works only as green-based with real anti-aggro walls.** The prerelease advice was "play 3
  or 4 colours, there's a ton of fixing" (1xsc0bc, a 6-0 Esper sealed post). That is sealed advice.
  In draft: "I thought Gxxx soup would be more viable than it seems" (1xzi17s, 20). Counter, same
  thread: "trophy, trophy, 6 wins all with Gx soup… Gumming up the ground with Cloak and Phaser or
  3/3 holograms" (16). "Abzan space while everybody fights over red. Green has a lot of overstatted
  creatures that just wall off aggro" (1xx7r8p). **Data:** 3-colour decks 52.3%. Strange New Worlds
  is described as needing "some work" (1xzq7v0) and was much more conservative than SOS Converge.
- **Mono-red (or nearly) is reachable.** "Mono red is genuinely good and actually regularly
  attainable this format" (1xxpy1u). A rare-less mono-red 7-2: "after turn 4-5 you usually don't have
  really good attacks any more", so reach is Tal Shiar Analyst ×4, Reckless Impulse ×2, Transporter
  Malfunction ×2. **Data:** mono-colour decks 58.5% (3.5k games, small).

### Cards Reddit argued about

| Card | Reddit take | 17Lands GIH WR (11-16) |
|---|---|---|
| Georgiou, Terran Emperor (M) | Preview: A+ (MTGAZ) vs D+ (LLU), the widest split of the season (1xof4dm). Played: "the most removal check card we've ever gotten. If you cant get rid of her, you just lose" (1xt6d0p, 25). Play pattern: cast as the last threat once the opponent's hand is empty. "The most gambling I ever felt playing magic. 7-1 with golgari" (1xt3x4a) | **61.3%** (877 games). The removal-light format makes her good |
| U.S.S. Discovery, at Black Alert (R) | "Early contender for the strongest rare in the limited environment" (1xtjrqq) | **68.1%**, best number on the sheet |
| Q, Stacking the Deck (M) | "Floor of Q is a 4/4… ceiling is insane" (1xtjrqq) | 58.7% |
| The Destruction of Praxis (R) | "Board wipe that also drops 2 bodies in for 5… A tier" (1xtjrqq) | 63.2% |
| Mr. Spock, Science Officer (M) | Can deck you. "Run at least one Beam Me Up when running Mr. Spock" (1xt7xql, 128). Pushback: "how are you not winning games where you're drawing nearly your entire deck?" (86) | 58.6% |
| Troubling Tribbles (R) | "I'd p1p1 tribbles any day… unless you remove this immediately… you will lose in 5-6 turns" (1xvrhj9). It folds to the format's board-wide 1-damage effects | n/a (467 games) |
| The Duras Sisters (BR U) | "WILD… I just pick however many I see" (1xvc9e6). "Not seeing anything… not 2-for-1ing yourself to beat a Duras Sisters" (1xzi17s) | 61.6% |
| L'Rell, Fierce Visionary (BR U) | "Priority kill target" (1xvc9e6) | 59.5% |
| Hologram Stalker (G U) | Golgari's engine. "All the graveyard green uncommons have insane synergy" (1xvc9e6) | **62.2%**, best uncommon |
| Vash vs Seven of Nine (U signposts) | "Compare Vash to Seven of Nine. 1 mana cheaper, surveils… Data is just an awful card" (1xvc9e6) | Vash 59.7%, Seven (U) 50.2%, Data 56.0% |
| Starfleet Spanner Jockey (C) | 2-mana 3/3 at common. Blamed for aggro: "fairly unprecedented stat line" (1xzi17s) | 54.7% (at median; LR graded it D+) |
| Cloak and Phaser (U U) | Green-soup ground wall (1xzi17s) | 60.9% |
| Moopsy (G C) | The anti-aggro common: "If you play green, add moopsy" (1xy9eqt) | 57.4% |
| Support Mission / Tell Me What You See / Type-2 Phaser | 17Lands "avoid" list (1xve0zs). Replies defend each from one good run | 45.0% / 43.1% / 51.1%; the data side wins |
| Final Frontier (G C) | Worst-green-common shape; needs Beam Me Up targets or Hologram Stalker (1xw899y) | 52.6% |
| Gray and Adira (U/R hybrid U) | "A blue card": a deck with no Mountains casts it (1xsc0bc) | 52.7% |

### Rules gotchas players lost games to

- **Scotty, Miracle Worker gives Beam Me Up to every graveyard card, but Beam Me Up only casts
  instants and sorceries** (adventure halves count). One player lost by planning to recast a creature
  (1xy1z3x, 158).
- **Genesis Effect plus a self-sacrificing land:** sacrifice the targeted land in response and you
  keep the fetched land *and* the New Planet. The ramp only matters at 6+ mana (1xtjnzt).
- **Malfunctioning Holodeck** is an O-Ring; you can Holodeck their Holodeck (1xr1jak).
- **Georgiou at ≤0 life:** removal or bounce on her kills you. Facing her, hold removal until her
  trigger turns on (1xof4dm).

### Play-pattern notes

- **On the draw vs aggro:** cheap creatures that leave value behind (Moopsy; the black 2/1 that makes
  a body when it dies; the blue 2/1 flash), lifegain, and double-spelling later. Jake Sisko and
  Destruction of Praxis are named as BG's tools (1xy9eqt).
- **Spacecraft lower than you think:** "winning more when I move Spacecraft down in my pick order…
  when I tried to tap creatures to station them I kept getting run over by aggro" (1xufmos).
- **Aggro decks need 8–10 two-drops with 2+ power.** One 1-3 deck had 5 plays by turn 2, three with 1
  power (1xy1hb2).
- **16–17 lands, not 15**, even in Klingon aggro. The 15-land 7-0 post got corrected (1xva5d6).
- **Pick 2 drafts make aggro harder** to assemble (2-drop density; 1xy1hb2).
- **Saga scam:** two uncommon sagas have a downside chapter III, and the set has 1 common + 2
  uncommon ways to sac or blink your own saga. A niche play, not a priority (1xokqbt).

### Sentiment (not strategy)

The set is polarizing on art and IP (r/magicTCG and r/MagicArena are mostly UB complaints). Gameplay
reviews from people who play it run positive: "Surprised to find Star Trek draft is good" (1xt82ix,
116). "Star Trek actually has viable archetypes for aggro, midrange, and control" (18). "Every
single archetype actually 'works'" (37). Arena turnout is low: 144.9k first-week 17Lands games,
second-lowest of the 18 sets compared, above only TMNT (1xz649v).
