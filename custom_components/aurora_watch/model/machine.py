"""Per-recipient state machine. Returns the messages to send."""

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .forecast import Window, level
from .nowcast import moderate_ok

MESSAGES = ("brief", "update", "heads_up", "go_now")
BALANCES = {
    # brief threshold, clear sky threshold, extra signs for moderate
    "fewer_alarms": (0.45, 0.65, 2),
    "balanced": (0.30, 0.50, 1),
    "fewer_misses": (0.20, 0.35, 0),
}


@dataclass(frozen=True)
class Rules:
    brief_threshold: float = 0.30
    clear_threshold: float = 0.50
    extra_signs: int = 1
    messages: frozenset = frozenset(MESSAGES)
    pause: timedelta = timedelta(minutes=90)
    wake_me: str = "offered"  # offered, never, always


@dataclass
class State:
    night: str = ""
    brief_checked: bool = False
    briefed: bool = False
    level: int = 0
    pending: int | None = None
    pending_count: int = 0
    seq: int = -1
    heads_up: bool = False
    wake_me: bool = False
    wake_reset: str = ""  # night whose morning reset has happened
    last_alert: str | None = None
    alert_night: str | None = None


@dataclass(frozen=True)
class Tick:
    now: datetime
    night: str
    awake: bool
    morning: bool  # after quiet hours, before noon
    home: bool
    off_season: bool
    brief_due: bool
    seq: int  # increases with every forecast check
    before_bed: Window | None
    whole_night: Window | None
    dark: bool  # dark enough for the live watch
    clear: float | None
    r_fresh: bool
    strength: str | None
    elevation: float | None
    streak: int
    south: bool | None
    oval: bool | None
    ahead: bool


@dataclass(frozen=True)
class Message:
    kind: str  # brief, upgrade, downgrade, heads_up, go_now, feedback
    data: dict = field(default_factory=dict)


def _value(window: Window | None) -> float | None:
    """Chance of a window, falling back to the clear-sky potential."""
    if window is None:
        return None
    return window.potential if window.chance is None else window.chance


def _forecast_data(tick: Tick, rules: Rules) -> dict:
    before, night = tick.before_bed, tick.whole_night
    later = (_value(before) or 0) < rules.brief_threshold
    window = night if later or before is None else before
    return {
        "chance": _value(window),
        "cloud_unknown": window.chance is None,
        "start": window.start.isoformat(),
        "end": window.end.isoformat(),
        "weakest": window.weakest,
        "after_bedtime": later,
        "night_chance": _value(night),
    }


def _paused(state: State, rules: Rules, now: datetime) -> bool:
    return (
        state.last_alert is not None
        and now - datetime.fromisoformat(state.last_alert) < rules.pause
    )


def step(state: State, rules: Rules, tick: Tick) -> list[Message]:
    if state.night != tick.night:
        if state.night and state.wake_reset != state.night:
            state.wake_me = False  # the morning was missed, e.g. during a restart
        state.night = tick.night
        state.brief_checked = state.briefed = state.heads_up = False
        state.level, state.pending, state.pending_count = 0, None, 0
        state.seq = -1
    out: list[Message] = []

    if tick.morning:
        if state.wake_reset != tick.night:
            state.wake_me, state.wake_reset = False, tick.night
        asked_late = state.last_alert and tick.now - datetime.fromisoformat(
            state.last_alert
        ) >= timedelta(hours=2)
        if state.alert_night and asked_late and tick.home:
            out.append(Message("feedback", {"night": state.alert_night}))
            state.alert_night = None

    if tick.off_season:
        return out

    if tick.awake and tick.home:
        _evening(state, rules, tick, out)

    _live(state, rules, tick, out)
    return out


def _evening(state: State, rules: Rules, tick: Tick, out: list) -> None:
    window = tick.whole_night
    if not state.brief_checked:
        if not tick.brief_due or window is None:
            return
        headline = _value(tick.before_bed) or 0.0
        best = max(headline, _value(window))
        state.brief_checked = True
        state.seq = tick.seq
        state.level = level(headline, rules.brief_threshold)
        if best >= rules.brief_threshold and "brief" in rules.messages:
            state.briefed = True
            out.append(Message("brief", _forecast_data(tick, rules)))
        return
    if tick.seq == state.seq or tick.before_bed is None:
        return
    state.seq = tick.seq
    if tick.before_bed.chance is None:
        return
    new = level(tick.before_bed.chance, rules.brief_threshold)
    if new == state.level:
        state.pending = None
        return
    if new == state.pending:
        state.pending_count += 1
    else:
        state.pending, state.pending_count = new, 1
    if state.pending_count < 2:
        return
    up = new > state.level
    state.level, state.pending = new, None
    if "update" in rules.messages and (up or state.briefed):
        state.briefed = state.briefed or up
        data = _forecast_data(tick, rules)
        data["chance"] = tick.before_bed.chance
        data["called_off"] = new == 0
        out.append(Message("upgrade" if up else "downgrade", data))


def _live(state: State, rules: Rules, tick: Tick, out: list) -> None:
    if not tick.home or not tick.dark or _paused(state, rules, tick.now):
        return
    wake = rules.wake_me == "always" or (rules.wake_me == "offered" and state.wake_me)
    if not (tick.awake or wake):
        return
    clear_ok = tick.clear is not None and tick.clear >= rules.clear_threshold

    alert = False
    if "go_now" in rules.messages and tick.r_fresh:
        strong = tick.strength == "strong"
        moderate = (
            tick.strength == "moderate"
            and tick.awake
            and moderate_ok(rules.extra_signs, tick.streak, tick.south, tick.oval)
        )
        # unknown cloud: only strong events, and the message says so
        alert = (strong and (clear_ok or tick.clear is None)) or (moderate and clear_ok)
    if alert:
        state.last_alert = tick.now.isoformat()
        state.alert_night = tick.night
        out.append(
            Message(
                "go_now",
                {
                    "strength": tick.strength,
                    "elevation": tick.elevation,
                    "sky_unknown": tick.clear is None,
                    "critical": not tick.awake,
                },
            )
        )
        return

    if state.heads_up or not tick.awake or "heads_up" not in rules.messages:
        return
    expected = state.briefed and tick.strength is None and tick.ahead and clear_ok
    # without magnetometers, oval and solar wind together still give a warning
    blind = not tick.r_fresh and tick.oval and (tick.south or tick.ahead) and clear_ok
    if expected or blind:
        state.heads_up = True
        out.append(Message("heads_up", {"blind": not tick.r_fresh}))


def phase(state: State, rules: Rules, tick: Tick) -> str:
    if tick.off_season:
        return "off_season"
    if _paused(state, rules, tick.now):
        return "active" if tick.strength else "cooldown"
    if state.heads_up and tick.dark:
        return "heads_up"
    if state.briefed:
        return "briefed"
    return "quiet_watch" if tick.dark else "idle"
