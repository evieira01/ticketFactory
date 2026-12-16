"""Issue-type lists / ids (copied from main.pyw) and helpers. No Qt imports."""

from __future__ import annotations

from typing import Optional

#ISSUE IDS------------------------------------------------------
# Backend issue IDs are independent of the order shown in the menu.
GAME_ISSUE_IDS = {
    "Sensor malfunction TOP": 0,
    "Sensor malfunction BOTTOM": 1,
    "Sensor malfunction BOTH": 7,
    "Puck stuck": 2,
    "Puck fell": 3,
    "Puck not delivered to GH": 4,
    "Elevator stopped working": 5,
    "Puck landed at an angle": 6,
    "Dice on edge": 8,
    "Dice recognition": 9,
    "Dice jumped out of shaker": 10,
    "Balls not floating": 11,
    "No ball at the top": 12,
    "Ball fell back into the bulb": 13,
}

#ISSUE NAMES------------------------------------------------------
# Crazy Pachinko
GAME_ISSUE_TYPES = [
    "Sensor malfunction TOP",
    "Sensor malfunction BOTTOM",
    "Sensor malfunction BOTH",
    "Puck stuck",
    "Puck fell",
    "Puck not delivered to GH",
    "Elevator stopped working",
    "Puck landed at an angle",
]
# Bacbo
BACBO_ISSUE_TYPES = [
    "Dice on edge",
    "Dice recognition",
    "Dice jumped out of shaker",
    "Shaker issue",
]
# Balloon Race / Mega Ball
BALL_GAME_ISSUE_TYPES = [
    "Ball fell back into the bulb",
    "Balls not floating",
    "No ball at the top",
    "Ball stuck in valve",
]

INTEGRITY_SIGNAL_ISSUE = "Integrity signal - False/ No issue found"

BLACKJACK_ISSUE_TYPES = [
    "Card change/Shuffle issues (Cards Blue)",
    INTEGRITY_SIGNAL_ISSUE,
]

SCALABLE_BLACKJACK_ISSUE_TYPES = [
    "Trap door issue",
    "Disposal box issue",
    INTEGRITY_SIGNAL_ISSUE,
]

STANDARD_ROULETTE_ISSUE_TYPES = [
    "Wheel does not respond",
    "Winning number not captured",
    "Wrong winning number captured",
    INTEGRITY_SIGNAL_ISSUE,
]

# Lightning Roulette
ROULETTE_ISSUE_TYPES = [
    "Ball launch fail",
    "Sensor broken",
    "Winning number not captured",
    "Wrong winning number captured",
    INTEGRITY_SIGNAL_ISSUE,
]

SENSOR_ISSUES = ("Sensor malfunction TOP", "Sensor malfunction BOTTOM", "Sensor malfunction BOTH")

# Available on every game type (Signals + Game).
COMMON_ISSUE_TYPES = [
    "Monitor stopped receiving video signal",
    "Browser Crash",
    "DM Closed",
]

_PLACEHOLDER_GAME_TYPES = ("", "—", "-", "(notintables.csv)", "(notableonsignal)", "(notableonsignal)")


def _norm(game_type: Optional[str]) -> str:
    return (game_type or "").strip().casefold().replace(" ", "")


def is_bacbo(game_type: str) -> bool:
    return "bacbo" in _norm(game_type)


def is_ball_game(game_type: str) -> bool:
    gt = _norm(game_type)
    return "balloonrace" in gt or "megaball" in gt


def is_roulette(game_type: str) -> bool:
    return "roulette" in _norm(game_type)


def is_lightning_roulette(game_type: str) -> bool:
    return is_roulette(game_type) and "lightning" in _norm(game_type)


def is_pachinko(game_type: str) -> bool:
    gt = _norm(game_type)
    return "pachinko" in gt or "crazy" in gt


def is_scalable_blackjack(game_type: str) -> bool:
    return "scalableblackjack" in _norm(game_type)


def is_blackjack(game_type: str) -> bool:
    """Classic blackjack tables — excludes Scalable Blackjack."""
    gt = _norm(game_type)
    return "blackjack" in gt and "scalableblackjack" not in gt


def history_bucket(game_type: Optional[str]) -> str:
    """Stable key for per-game-type description history (Game / Signals)."""
    if not game_type:
        return "other"
    raw = str(game_type).strip()
    gt = _norm(raw)
    if not gt or gt in _PLACEHOLDER_GAME_TYPES or (gt.startswith("(") and gt.endswith(")")):
        return "other"
    if is_scalable_blackjack(raw):
        return "scalable_blackjack"
    if is_blackjack(raw):
        return "blackjack"
    if is_pachinko(raw):
        return "pachinko"
    if is_bacbo(raw):
        return "bacbo"
    if is_ball_game(raw):
        return "ball_game"
    if is_lightning_roulette(raw):
        return "lightning_roulette"
    if is_roulette(raw):
        return "roulette"
    return "other"


def _with_common(values: list[str]) -> list[str]:
    out = list(values)
    for label in COMMON_ISSUE_TYPES:
        if label not in out:
            out.append(label)
    return out


def choices(game_type: str, roulette_variant: Optional[str] = None) -> list[str]:
    """Issue-type dropdown values for a tables.csv Game Type.

    roulette_variant: "Roulette" (standard) or "Lightning Roulette".
    """
    gt = _norm(game_type)
    if gt in _PLACEHOLDER_GAME_TYPES or gt in ("(nottablesonsignal)", "(notableonsignal)", "(notintables.csv)"):
        return _with_common([])
    if gt.startswith("(") and gt.endswith(")"):
        return _with_common([])
    if "bacbo" in gt:
        return _with_common(BACBO_ISSUE_TYPES)
    if is_scalable_blackjack(game_type):
        return _with_common(SCALABLE_BLACKJACK_ISSUE_TYPES)
    if is_blackjack(game_type):
        return _with_common(BLACKJACK_ISSUE_TYPES)
    if "balloonrace" in gt or "megaball" in gt:
        return _with_common(BALL_GAME_ISSUE_TYPES)
    if "roulette" in gt:
        if roulette_variant == "Lightning Roulette":
            return _with_common(ROULETTE_ISSUE_TYPES)
        return _with_common(STANDARD_ROULETTE_ISSUE_TYPES)
    if "pachinko" in gt or "crazy" in gt:
        return _with_common(GAME_ISSUE_TYPES)
    return list(COMMON_ISSUE_TYPES)


def sensor_description(issue: str, top: int, bottom: int) -> Optional[str]:
    """Description for sensor issues; "" for other issues; None if zones are missing."""
    if issue not in SENSOR_ISSUES:
        return ""
    if not bottom or (issue != "Sensor malfunction BOTTOM" and not top):
        return None
    if issue == "Sensor malfunction BOTTOM":
        return f"Land zone {bottom} was not triggered and had to be entered manually."
    first = (f"Drop zone {top} was not triggered." if issue == "Sensor malfunction TOP" else
             f"Drop zone {top} and land zone {bottom} were not triggered.")
    return f"{first}\n{top}-{bottom} were entered manually."


def jira_issue_type(game_type: str, label: str, *, undo_balls: bool = True):
    """Map (game type, label) to the backend ``issue_type`` value, or None if not supported."""
    if label == "Monitor stopped receiving video signal":
        return "table_equipment_monitor_video"
    if label == "Browser Crash":
        return "dealer_module_browser_crash"
    if label == "DM Closed":
        return "dealer_module_dm_closed"
    if label == INTEGRITY_SIGNAL_ISSUE:
        return "integrity_signal_false"
    if is_scalable_blackjack(game_type):
        if label == "Trap door issue":
            return "sbj_trap_door"
        if label == "Disposal box issue":
            return "sbj_disposal_box"
        return None
    if is_blackjack(game_type):
        return "blackjack_card_change_blue" if label == "Card change/Shuffle issues (Cards Blue)" else None
    if is_pachinko(game_type):
        return GAME_ISSUE_IDS.get(label)
    if is_bacbo(game_type):
        if label == "Shaker issue":
            return "shaker_issue"
        return GAME_ISSUE_IDS.get(label)  # Dice on edge / recognition / jumped → 8–10
    if is_ball_game(game_type):
        if label == "Ball fell back into the bulb":
            return "ball_fell_into_bulb"
        if label == "Balls not floating":
            return "balls_not_floating_undo" if undo_balls else "balls_not_floating"
        if label == "No ball at the top":
            return GAME_ISSUE_IDS.get(label)  # 12
        if label == "Ball stuck in valve":
            return "ball_stuck_valve"
        return None
    if is_roulette(game_type):
        if label == "Ball launch fail":
            return "roulette_launch"
        if label == "Sensor broken":
            return "roulette_sensor"
        if label == "Wheel does not respond":
            return "roulette_wheel"
        if label == "Wrong winning number captured":
            return "roulette_wrong_number"
        if label == "Winning number not captured":
            return "roulette_winning_not_captured"
    return None
