"""Hand-made Player.log lines for decks and matches, in the shape Arena writes them (checked against a
real recording). Names, account ids and match ids are invented."""
import json
from collections import Counter

ME, THEM = 2, 1                 # the player's seat isn't always 1


def stacks(cards):
    return [{"cardId": int(i), "quantity": n} for i, n in Counter(cards).items()]


def line(obj):
    return json.dumps(obj) + "\n"


def course(event, pool=(), main=(), side=(), wins=None, losses=None, stage="CreateMatch", cid="course-1"):
    c = {"CourseId": cid, "InternalEventName": event, "CurrentModule": stage, "CardPool": [int(i) for i in pool]}
    if main:
        c["CourseDeck"] = {"MainDeck": stacks(main), "Sideboard": stacks(side)}
    if wins:                    # Arena leaves a zero out
        c["CurrentWins"] = wins
    if losses:
        c["CurrentLosses"] = losses
    ladder = {"CourseId": "ladder", "InternalEventName": "Ladder", "CurrentModule": "Complete", "CardPool": [],
              "CourseDeck": {"MainDeck": stacks(["1"] * 60)}, "CurrentWins": 5}
    return line({"Courses": [ladder, c]})


def submit(event, main, side=(), when="2026-11-12T19:30:05.12345-05:00"):
    req = {"EventName": event, "Summary": {"Attributes": [{"name": "LastUpdated", "value": f'"{when}"'}]},
           "Deck": {"MainDeck": stacks(main), "Sideboard": stacks(side)}}
    return "[UnityCrossThreadLogger]==> EventSetDeckV3 " + line({"id": "x", "request": json.dumps(req)})


def gre(*messages):
    return line({"transactionId": "t", "greToClientEvent": {"greToClientMessages": list(messages)}})


def connect(main, side=()):
    return gre({"type": "GREMessageType_ConnectResp", "systemSeatIds": [ME], "connectResp": {
        "deckMessage": {"deckCards": [int(i) for i in main], "sideboardCards": [int(i) for i in side]}}})


def room(mid, event, at, final=None):
    info = {"gameRoomConfig": {"matchId": mid, "reservedPlayers": [
        {"userId": f"U{s}", "playerName": f"Secret Name {s}", "systemSeatId": s, "teamId": s, "eventId": event}
        for s in (1, 2)]}, "stateType": "MatchGameRoomStateType_" + ("MatchCompleted" if final else "Playing")}
    if final:
        info["finalMatchResult"] = {"matchId": mid, "resultList": final}
    return line({"timestamp": str(at), "matchGameRoomStateChangedEvent": {"gameRoomInfo": info}})


def result(winner, reason="Game", scope="Match"):
    return {"scope": f"MatchScope_{scope}", "result": "ResultType_WinLoss", "winningTeamId": winner,
            "reason": f"ResultReason_{reason}"}


def match(mid, event, main, side=(), won=True, reason="Game", at=1794530000000, middle="", games=None):
    winner = ME if won else THEM
    return (room(mid, event, at) + connect(main, side) + middle
            + room(mid, event, at + 600_000, [*(games or [result(winner, reason, "Game")]), result(winner, reason)]))


class Play:
    """One game, written the way Arena reports it: only what changed, in numbered states.
    Zones: 1/2 hands, 3 battlefield, 4 stack. Cards are (id, kind) and get their own number each."""

    def __init__(self, number=1):
        self.gs, self.next, self.out = 0, 100, []
        self.hands, self.field, self.cards = {1: [], 2: []}, [], {}
        self._state(kind="Full", gameInfo={"gameNumber": number, "stage": "GameStage_Start"},
                    players=[{"systemSeatNumber": s, "lifeTotal": 20} for s in (1, 2)])

    def _state(self, kind="Diff", **what):
        self.gs += 1
        self.out.append({"type": "GREMessageType_GameStateMessage", "systemSeatIds": [ME],
                         "gameStateMessage": {"type": f"GameStateType_{kind}", "gameStateId": self.gs, **what}})

    def _zones(self):
        return [{"zoneId": s, "type": "ZoneType_Hand", "ownerSeatId": s, "objectInstanceIds": self.hands[s]}
                for s in (1, 2)] + [{"zoneId": 3, "type": "ZoneType_Battlefield", "objectInstanceIds": self.field},
                                    {"zoneId": 4, "type": "ZoneType_Stack"}]

    def draw(self, cid, kind, seat=ME):
        self.next += 1
        self.cards[self.next] = {"instanceId": self.next, "grpId": int(cid), "ownerSeatId": seat,
                                 "controllerSeatId": seat, "cardTypes": [f"CardType_{kind}"]}
        self.hands[seat] = self.hands[seat] + [self.next]
        self._state(zones=self._zones(), gameObjects=[self.cards[self.next]])
        return self.next

    def turn(self, n, seat, phase="Main1"):
        self._state(turnInfo={"turnNumber": n, "activePlayer": seat, "phase": f"Phase_{phase}"})

    def play(self, iid, how="CastSpell", tap=()):
        seat = self.cards[iid]["controllerSeatId"]
        self.hands[seat] = [i for i in self.hands[seat] if i != iid]
        self.field = self.field + [iid]
        for i in tap:
            self.cards[i] = {**self.cards[i], "isTapped": True}
        self._state(zones=self._zones(), gameObjects=[self.cards[i] for i in (iid, *tap)], annotations=[
            {"type": ["AnnotationType_ZoneTransfer"], "affectedIds": [iid],
             "details": [{"key": "category", "valueString": [how]}]},
            {"type": ["AnnotationType_UserActionTaken"], "affectorId": seat, "affectedIds": [iid],
             "details": [{"key": "actionType", "valueInt32": [1 if how == "CastSpell" else 3]}]}])

    def options(self, payable=(), others=()):
        self.out.append({"type": "GREMessageType_ActionsAvailableReq", "systemSeatIds": [ME], "actionsAvailableReq": {
            "actions": [{"actionType": "ActionType_Cast", "instanceId": i,
                         "manaCost": [{"color": ["ManaColor_Green"], "count": 3}],
                         **({"autoTapSolution": {"autoTapActions": []}} if i in payable else {})}
                        for i in (*payable, *others)]}})

    def hit(self, source, seat, amount, life, kind=1):
        self._state(gameObjects=[{**self.cards[source], "attackState": "AttackState_Attacking"}],
                    players=[{"systemSeatNumber": seat, **({"lifeTotal": life} if life else {})}],
                    annotations=[{"type": ["AnnotationType_DamageDealt"], "affectorId": source, "affectedIds": [seat],
                                  "details": [{"key": "damage", "valueInt32": [amount]},
                                              {"key": "type", "valueInt32": [kind]}]}])

    def lines(self):
        return "".join(gre(m) for m in self.out)
