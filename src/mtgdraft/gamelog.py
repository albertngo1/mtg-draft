"""One game, boiled down to a few numbers per turn, and the review of a lost one.

Arena logs the whole game state: megabytes per match. `Game` follows it and keeps, for each turn, only what
the review needs. Everything here comes from the log. Two of Arena's own statements do the heavy lifting:
the list of cards it offers to cast with the mana to pay for them, and the source of every point of damage."""
import datetime

THREATS = {"Creature", "Planeswalker"}
_COMBAT, _CAST, _ACTIVATE = 1, 1, 2         # Arena's codes: damage type, then player action types


def _detail(annotation, key):
    for d in annotation.get("details") or []:
        if d["key"] == key:
            return next((v[0] for k, v in d.items() if k.startswith("value") and v), None)
    return None


class Game:
    """Follows one game from the messages Arena sends the player in seat `me`."""

    def __init__(self, me, number=1):
        self.me, self.number = me, number
        self.zones, self.cards, self.life = {}, {}, {}
        self.turn = self.active = 0
        self.phase = ""
        self.can = None                     # cards payable at the last main-phase decision; None: not known
        self.costs = {}                     # card in hand -> how much mana Arena says it takes
        self.sources = set()                # everything of the player's that Arena has let make mana
        self.rows, self.row = [], None
        self.seen = set()
        self.over = False
        self.whole = False                  # has Arena described the full table, not just changes to it?

    # -- reading ----------------------------------------------------------------------------------

    def state(self, gs):
        if gs.get("gameStateId") in self.seen or self.over:
            return
        self.seen.add(gs.get("gameStateId"))
        t = gs.get("turnInfo") or {}
        if t.get("turnNumber") and t["turnNumber"] != self.turn:
            self._close_turn()
            self.turn, self.active, self.can = t["turnNumber"], t.get("activePlayer"), None
            self.row = {"t": self.turn, "me": self.active == self.me, "land": False, "cast": [],
                        "dealt": 0, "dealt_other": 0, "taken": 0, "attackers": set()}
        if t:
            self.phase = t.get("phase", "")
        if gs.get("type") == "GameStateType_Full":
            self.zones, self.whole = {}, True
        for z in gs.get("zones") or []:
            self.zones[z["zoneId"]] = (z["type"].replace("ZoneType_", ""), z.get("ownerSeatId"),
                                       z.get("objectInstanceIds") or [])
        for o in gs.get("gameObjects") or []:
            self.cards[o["instanceId"]] = o
            if self.row and o.get("attackState") == "AttackState_Attacking" and self._mine(o):
                self.row["attackers"].add(o["instanceId"])
        for p in gs.get("players") or []:
            self.life[p["systemSeatNumber"]] = p.get("lifeTotal", 0)       # Arena leaves a zero out
        self._costs(x["action"] for x in gs.get("actions") or [] if x.get("seatId") == self.me and "action" in x)
        if self.row:
            for a in gs.get("annotations") or []:
                self._note(a)
        if (gs.get("gameInfo") or {}).get("stage") == "GameStage_GameOver":
            self.over = True

    def _note(self, a):
        kinds, hit = a.get("type") or [], (a.get("affectedIds") or [None])[0]
        if "AnnotationType_DamageDealt" in kinds and hit in self.life:     # a player, not a creature
            amount = _detail(a, "damage") or 0
            if hit == self.me:
                self.row["taken"] += amount
            elif self._mine(self._card(a.get("affectorId"))):
                self.row["dealt" if _detail(a, "type") == _COMBAT else "dealt_other"] += amount
        elif "AnnotationType_ZoneTransfer" in kinds and self._mine(self._card(hit)):
            if _detail(a, "category") == "PlayLand":
                self.row["land"] = True
            elif _detail(a, "category") == "CastSpell":
                self.row["cast"].append(str(self.cards[hit]["grpId"]))
        elif "AnnotationType_UserActionTaken" in kinds and a.get("affectorId") == self.me \
                and _detail(a, "actionType") in (_CAST, _ACTIVATE):
            self.can = None                 # mana was spent: the last list no longer holds

    def options(self, req):
        """Arena asks what the player wants to do, and lists what they can."""
        self._costs((req.get("actions") or []) + (req.get("inactiveActions") or []))
        if self.active != self.me or "Main" not in self.phase or self._in("Stack", None):
            return
        hand = set(self._in("Hand", self.me))
        self.can = {a["instanceId"] for a in req.get("actions") or [] if a.get("actionType") == "ActionType_Cast"
                    and a.get("instanceId") in hand and (a.get("autoTapSolution") or not a.get("manaCost"))}

    def _costs(self, actions):
        for a in actions:
            if a.get("actionType") == "ActionType_Cast":
                self.costs[a["instanceId"]] = sum(m.get("count", 0) for m in a.get("manaCost") or [])
            elif a.get("actionType") == "ActionType_Activate_Mana":
                self.sources.add(a["instanceId"])

    def _payable(self, hand, field):
        """The cards in hand that could still be cast as the turn ends, or None when that isn't known."""
        if self.can is not None:
            return self.can & set(hand)
        # Mana was spent after Arena's last list. Arena stops asking when nothing is left to do, so a missing
        # list usually means "nothing"; say so only when the untapped lands can't pay for any threat.
        ready = [i for i in field if self._mine(self._card(i)) and not self._card(i).get("isTapped")]
        if not self.whole or any(i in self.sources and "Land" not in self._types(i) for i in ready):
            return None
        mana = sum(1 for i in ready if "Land" in self._types(i))
        threats = [i for i in hand if THREATS & self._types(i)]
        return set() if all(self.costs.get(i, 0) > mana for i in threats) else None

    def _card(self, i):
        return self.cards.get(i) or {}      # a recording that starts mid-game never described some cards

    def _mine(self, o):
        return o.get("controllerSeatId") == self.me

    def _in(self, zone, seat):
        return [i for kind, owner, ids in self.zones.values() if kind == zone and seat in (None, owner) for i in ids]

    def _types(self, iid):
        return {t.replace("CardType_", "") for t in self._card(iid).get("cardTypes") or []}

    # -- writing ------------------------------------------------------------------------------------

    def _close_turn(self, finished=True):
        row, self.row = self.row, None
        if not row:
            return
        hand, field = self._in("Hand", self.me), self._in("Battlefield", None)
        def count(kind, mine):
            return sum(1 for i in field if kind in self._types(i) and self._mine(self._card(i)) == mine)
        them = next((s for s in self.life if s != self.me), None)
        row.update(attackers=len(row["attackers"]), hand=len(hand),
                   life=[self.life.get(self.me), self.life.get(them)],
                   lands=[count("Land", True), count("Land", False)],
                   creatures=[count("Creature", True), count("Creature", False)],
                   spare_lands=sum(1 for i in hand if "Land" in self._types(i)))
        if row["me"]:
            left = self._payable(hand, field) if finished else None
            row["held"] = None if left is None else sorted(str(self.cards[i]["grpId"]) for i in left if i in self.cards)
        self.rows.append(row)

    def summary(self):
        """What is saved. `held` is null when the log can't say what was castable at the end of that turn."""
        self._close_turn(finished=False)
        ids = {i for r in self.rows for i in r["cast"] + (r.get("held") or [])}
        kinds = {str(o["grpId"]): sorted(t.replace("CardType_", "") for t in o.get("cardTypes") or [])
                 for o in self.cards.values() if str(o.get("grpId")) in ids}
        return {"v": 1, "game": self.number, "whole": self.whole, "turns": self.rows, "kinds": kinds}


# -- the review -----------------------------------------------------------------------------------------

HEALTHY = 10            # life at which giving up is worth pointing out


def _plural(n, word):
    return f"{n} {word}{'' if n == 1 else 's'}"


def _listed(names):
    names = list(dict.fromkeys(names))
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " or " + names[-1]


def review(game, outcome, names, flash=()):
    """Lines of plain text about one lost game. `names` maps card ids to names; `flash` holds the ids of
    cards that can wait for the opponent's turn."""
    rows = game["turns"]
    mine = [r for r in rows if r["me"]]
    if not mine:
        return ["The log holds none of your turns in this game, so there is nothing to review."]
    first, last = rows[0], rows[-1]
    nth = {r["t"]: i for i, r in enumerate(mine, 1)}
    late = first["t"] > 1                   # the recording starts in the middle of the game
    say = lambda r: f"turn {r['t']}" if late else f"your turn {nth[r['t']]}"
    num = lambda v: "?" if v is None else v     # a life total the recording never mentions
    out = []
    if late:
        out += [f"The recording starts at turn {first['t']}: nothing before that is counted."
                + ("" if game["whole"] else " Lands and creatures already in play may be missing."), ""]

    threat = lambda i: THREATS & set(game["kinds"].get(i) or [])
    after = {a["t"]: b["cast"] for a, b in zip(rows, rows[1:]) if not b["me"]}     # cast on the opponent's turn
    held = [(r, [i for i in r["held"] if threat(i) and i not in after.get(r["t"], [])])
            for r in mine if r.get("held") is not None]
    idle = [(r, ids) for r, ids in held if ids]
    blind = sum(1 for r in mine if r.get("held") is None and r is not last)
    if idle:
        out.append(f"• Threats held: on {len(idle)} of the {_plural(len(held), 'turn')} the log can tell, you ended with a creature or "
                   "planeswalker in hand and the mana to cast it.")
        for r, ids in idle:
            cast = f", after casting {_listed([names.get(i, i) for i in r['cast']]).replace(' or ', ' and ')}" if r["cast"] else ""
            out.append(f"    {say(r)}, {_plural(r['lands'][0], 'land')}: "
                       f"{_listed([names.get(i, i) + (' (has flash)' if i in flash else '') for i in ids])}{cast}")
    elif held:
        out.append(f"• Threats held: none on the {_plural(len(held), 'turn')} the log can tell. You spent your mana or had "
                   "no creature you could pay for.")
    if blind:
        out.append(f"    The log can't tell for {_plural(blind, 'other turn')}: you used mana after its last list of castable cards.")

    dealt, other = sum(r["dealt"] for r in rows), sum(r["dealt_other"] for r in rows)
    attacks = sum(1 for r in mine if r["attackers"])
    out.append(f"• Damage: you dealt {dealt} in combat" + (f" and {other} in other ways" if other else "")
               + f", and took {sum(r['taken'] for r in rows)}. Life lost without damage isn't in this. You attacked on {attacks} of your {_plural(len(mine), 'turn')}.")

    missed = [r for r in mine if not r["land"] and r is not last]
    dry = [r for r in missed if not r["spare_lands"]]
    text = f"• Lands: {last['lands'][0]} in play at the end, the opponent {last['lands'][1]}."
    if missed:
        early = [r for r in dry if r["lands"][0] < 5]
        if early:
            text += (f" With fewer than five in play you had none to add on "
                     f"{', '.join(say(r) for r in early)}.")
        kept = [r for r in missed if r["spare_lands"]]
        if kept:
            text += f" You kept a land in hand on {', '.join(say(r) for r in kept)}."
    out.append(text)

    me, them = map(num, last["life"])
    if outcome.get("how") == "concession":
        board = f"with {_plural(last['creatures'][0], 'creature')} against {last['creatures'][1]}, {_plural(last['hand'], 'card')} in hand"
        out.append(f"• The end: you conceded on turn {last['t']} at {me} life to {them}, {board}."
                   + (f" At {HEALTHY} life or more the game wasn't lost yet by life alone; the log can't tell whether "
                      "you had a way back." if (last["life"][0] or 0) >= HEALTHY else ""))
    else:
        out.append(f"• The end: turn {last['t']}, you at {me} life, the opponent at {them}.")

    out += ["", "  turn      life     lands  creatures  dealt/taken  cast"]
    for r in rows:
        who = "you" if r["me"] else "opp"
        cast = ", ".join(names.get(i, i) for i in r["cast"])
        out.append(f"  {r['t']:>2} {who}  {num(r['life'][0]):>3}-{num(r['life'][1]):<3}  {r['lands'][0]:>2}-{r['lands'][1]:<2}  "
                   f"{r['creatures'][0]:>4}-{r['creatures'][1]:<4}  {r['dealt'] + r['dealt_other']:>4}/{r['taken']:<4}    {cast}".rstrip())
    out += ["", "  The log shows what you could cast, not why you didn't: holding a card can be right."]
    return out


def heading(res, match):
    when = match.get("start") or match.get("end")
    day = datetime.datetime.fromisoformat(when).strftime("%Y-%m-%d %H:%M") if when else "date unknown"
    return f"{res['event']}, {day}"
