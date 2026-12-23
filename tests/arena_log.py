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
