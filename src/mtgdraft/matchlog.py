"""Decks, events and match results out of Player.log, one line at a time.

The capture service feeds every new chunk of the log in here before old bytes are trimmed away, so
nothing has to be found again later. The log repeats itself (Arena lists every open event many times,
and a restarted service reads the whole file again), so the same fact can come out more than once:
results.py merges by match id and deck contents.

Opponents' names and account ids are in these lines. They are never kept."""
import datetime, json, re
from collections import Counter
from .gamelog import Game

_LIMITED = re.compile(r"Draft|Sealed", re.I)
_MARKS = ("Course", "EventSetDeck", "matchGameRoomStateChangedEvent", "greToClientEvent")
_REASONS = {"ResultReason_Game": "played out", "ResultReason_Concede": "concession",
            "ResultReason_Timeout": "timeout"}


def is_limited(event):
    """Draft and Sealed events only: ladder and Brawl matches are not this tool's business."""
    return bool(_LIMITED.search(event or ""))


def local_time(ms):
    """'YYYY-MM-DDTHH:MM:SS' on this computer's clock for a log timestamp in milliseconds, or None."""
    try:
        return datetime.datetime.fromtimestamp(int(ms) / 1000).isoformat(timespec="seconds")
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _deck_time(summary):
    """When Arena says the deck was last edited, on this computer's clock, or None."""
    raw = next((a.get("value") or "" for a in summary.get("Attributes") or []
                if a.get("name") == "LastUpdated"), "")
    m = re.match(r'"?(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.\d+)?([+-]\d\d:\d\d|Z)?', raw)
    if not m or m.group(1) < "2000":
        return None
    if not m.group(2):
        return m.group(1)
    when = datetime.datetime.fromisoformat(m.group(1) + m.group(2).replace("Z", "+00:00"))
    return when.astimezone().replace(tzinfo=None).isoformat(timespec="seconds")


def _stacks(cards):
    """{card id: copies} from Arena's [{"cardId":1,"quantity":2}] or its flat [1, 1] list."""
    out = Counter()
    for c in cards or []:
        if isinstance(c, dict):
            out[str(c["cardId"])] += c.get("quantity", 1)
        else:
            out[str(c)] += 1
    return dict(out)


class LogReader:
    """Feed it log bytes in any chunks; it yields dicts, each with a `kind`:

    course  what Arena says about one event: its pool, submitted deck, wins and losses
    deck    a deck the player submitted to an event
    match   a finished match: result for the player, how it ended, and the deck it was played with"""

    def __init__(self):
        self.tail = b""
        self.errors = []                    # lines that looked right and couldn't be read
        self.room = {}                      # the match being played: id, event, teams, start
        self.seat = None                    # the player's seat in it
        self.deck = None                    # the (main, side) it is played with
        self.games = {}                     # game number -> Game, for the match being played
        self.basics = {}                    # card id -> name of every basic land seen in play

    def feed(self, data):
        lines = (self.tail + data).split(b"\n")
        self.tail = lines.pop()             # a chunk can end mid-line: the rest comes with the next one
        for raw in lines:
            yield from self._safe(raw)

    def close(self):
        """The end of a file whose last line has no newline."""
        raw, self.tail = self.tail, b""
        yield from self._safe(raw)

    def _safe(self, raw):
        line = raw.decode("utf-8", "replace")
        if not any(m in line for m in _MARKS):
            return
        try:
            found = list(self._line(line.strip()))
        except Exception as e:              # one odd line must not cost the rest of the log
            self.errors.append(f"{type(e).__name__}: {e} in {line[:60]!r}")
            return
        yield from found

    def _line(self, line):
        if "==> EventSetDeck" in line:
            req = json.loads(json.loads(line[line.index("{"):])["request"])
            if is_limited(req.get("EventName")):
                yield {"kind": "deck", "event": req["EventName"], "when": _deck_time(req.get("Summary") or {}),
                       "main": _stacks(req["Deck"]["MainDeck"]), "side": _stacks(req["Deck"].get("Sideboard"))}
            return
        if not line.startswith("{"):
            return
        if "matchGameRoomStateChangedEvent" in line:
            yield from self._room(json.loads(line))
        elif "greToClientEvent" in line:
            d = json.loads(line)
            for m in d["greToClientEvent"].get("greToClientMessages") or []:
                yield from self._game_message(m)
        elif '"Course' in line:
            d = json.loads(line)
            for c in d.get("Courses") or [d.get("Course")]:
                if c and is_limited(c.get("InternalEventName")):
                    deck = c.get("CourseDeck") or {}
                    yield {"kind": "course", "event": c["InternalEventName"], "course": c.get("CourseId"),
                           "stage": c.get("CurrentModule") or "",
                           "pool": [str(i) for i in c.get("CardPool") or []],
                           "wins": c.get("CurrentWins") or 0, "losses": c.get("CurrentLosses") or 0,
                           "main": _stacks(deck.get("MainDeck")), "side": _stacks(deck.get("Sideboard"))}

    def _game_message(self, m):
        seats = m.get("systemSeatIds") or []
        if len(seats) == 1:                 # a message for one seat only is for the player's own
            self.seat = seats[0]
        deck = (m.get("connectResp") or {}).get("deckMessage")
        if deck:
            self.deck = (_stacks(deck.get("deckCards")), _stacks(deck.get("sideboardCards")))
        gs = m.get("gameStateMessage") or {}
        try:
            self._follow(gs, m)
        except Exception as e:              # a turn that can't be read must not cost the match result
            self.errors.append(f"{type(e).__name__}: {e} following a game")
        for o in gs.get("gameObjects") or []:
            if "SuperType_Basic" in (o.get("superTypes") or []) and o.get("subtypes"):
                self.basics[str(o["grpId"])] = o["subtypes"][0].replace("SubType_", "")
        return ()

    def _follow(self, gs, m):
        """Hand the message to the game it belongs to; see gamelog.py."""
        if not self.seat or not is_limited(self.room.get("event") or "Draft"):    # not known yet: follow it
            return
        number = (gs.get("gameInfo") or {}).get("gameNumber")
        if gs and (number or not self.games) and number not in self.games:
            self.games[number or 1] = Game(self.seat, number or 1)
        if self.games:
            game = self.games[max(self.games)]
            if gs:
                game.state(gs)
            if "actionsAvailableReq" in m:
                game.options(m["actionsAvailableReq"])

    def _room(self, d):
        info = d["matchGameRoomStateChangedEvent"]["gameRoomInfo"]
        conf = info["gameRoomConfig"]
        mid, when = conf["matchId"], local_time(d.get("timestamp"))
        if self.room.get("id") != mid:
            if self.room:                   # what is known belongs to the match before this one
                self.seat, self.deck, self.games = None, None, {}
            self.room = {"id": mid, "start": None}
        room = self.room
        for p in conf.get("reservedPlayers") or []:
            room.setdefault("teams", {})[p["systemSeatId"]] = p["teamId"]
            room["event"] = p.get("eventId") or room.get("event")
        final = info.get("finalMatchResult")
        if not final:
            if info.get("stateType", "").endswith("_Playing"):
                room["start"] = room["start"] or when
            return
        if is_limited(room.get("event")):
            mine = room.get("teams", {}).get(self.seat)
            whole = [r for r in final.get("resultList") or [] if r.get("scope") == "MatchScope_Match"]
            games = [r for r in final.get("resultList") or [] if r.get("scope") == "MatchScope_Game"]
            main, side = self.deck or ({}, {})
            yield {"kind": "match", "event": room["event"], "id": mid, "start": room["start"], "end": when,
                   **_outcome(whole[-1] if whole else {}, mine),
                   "games": [_outcome(g, mine) for g in games], "main": main, "side": side,
                   "logs": [g.summary() for g in self.games.values()],
                   "basics": {i: self.basics[i] for i in main if i in self.basics}}
        self.room, self.seat, self.deck, self.games = {}, None, None, {}


def _outcome(result, mine):
    """{result, how} for the player. None when the log doesn't say who won, or which side was theirs."""
    won = result.get("winningTeamId")
    if result.get("result") == "ResultType_Draw":
        who = "draw"
    elif not won or mine is None:
        who = None
    else:
        who = "win" if won == mine else "loss"
    reason = result.get("reason") or ""
    return {"result": who, "how": _REASONS.get(reason, reason.replace("ResultReason_", "").lower() or None)}
