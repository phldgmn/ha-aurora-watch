"""One evaluation step from JSON-serialisable feed data. Used live and in replay."""

from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime, time, timedelta, tzinfo

from . import forecast, geomag, machine, nowcast, sky
from .const import Constants

CHECK_EVERY = timedelta(minutes=29)
KP_MAX_AGE = timedelta(hours=12)
SMHI_MAX_AGE = timedelta(hours=6)
OVATION_MAX_AGE = timedelta(minutes=30)
BRIEF_BEFORE_BED = timedelta(minutes=30)
PLACE = "_place"  # virtual recipient behind the event entity and place sensors


@dataclass(frozen=True)
class Place:
    lat: float
    lon: float
    mlat: float
    horizon: float = 10.0
    darkness: float = 10.0  # sun this far below the horizon for live alerts
    moon: bool = True


@dataclass(frozen=True)
class Recipient:
    id: str
    rules: machine.Rules = field(default_factory=machine.Rules)
    bedtime: time | None = time(23)  # None: never asleep
    bedtime_weekend: time | None = None
    quiet_until: time = time(7)
    earliest: time = time(17)
    latest: time = time(20, 30)
    delay: timedelta = timedelta(minutes=30)
    home: bool = True


@dataclass
class Result:
    messages: list  # (recipient id, Message)
    night: str
    off_season: bool
    hours: list  # forecast.Hour for the whole night
    tonight: forecast.Window | None
    before_bed: dict  # recipient id -> forecast.Window | None
    phases: dict  # recipient id -> state name
    confidence: float
    clear: float | None
    magnetics: nowcast.Magnetics
    visible: bool
    watching: bool
    reports: dict  # recipient id -> why something was or was not sent
    inputs: dict  # the values behind this step


def night_of(local: datetime) -> date:
    return (local - timedelta(hours=12)).date()


def _local(day: date, clock: time, tz: tzinfo) -> datetime:
    """A clock time belonging to the night of `day`; before noon means next day."""
    if clock.hour < 12:
        day += timedelta(days=1)
    return datetime.combine(day, clock, tz)


def _hour(value: datetime) -> datetime:
    return value.replace(minute=0, second=0, microsecond=0)


def _time(value: str) -> datetime:
    return datetime.fromisoformat(value)


def _kp_at(rows: list, start: datetime) -> float | None:
    """Value of the three-hour Kp slot holding `start`; `rows` are sorted."""
    return next(
        (v for t, v in reversed(rows) if t <= start < t + timedelta(hours=3)), None
    )


class Engine:
    def __init__(
        self, place: Place, tz: tzinfo, constants: Constants = Constants()
    ) -> None:
        self.place = place
        self.tz = tz
        self.constants = constants
        self.kp50 = geomag.kp50(place.mlat, place.horizon, constants)
        self._nights: dict = {}

    def night_info(self, night: date) -> tuple:
        """(dark hour starts, off season, sunset) for the night of `night`."""
        if night not in self._nights:
            noon = datetime.combine(night, time(12), self.tz).astimezone(UTC)
            lat, lon = self.place.lat, self.place.lon
            samples = [noon + timedelta(minutes=5 * i) for i in range(289)]
            heights = [sky.sun_elevation(t, lat, lon) for t in samples]
            sunset = next(
                (t for t, h in zip(samples, heights, strict=True) if h < -0.833), None
            )
            first = _hour(noon)
            hours = [
                first + timedelta(hours=i)
                for i in range(25)
                if sky.sun_elevation(first + timedelta(hours=i, minutes=30), lat, lon)
                < -6
            ]
            self._nights = {night: (hours, min(heights) > -12, sunset)}
        return self._nights[night]

    def brief_time(self, night: date, recipient: Recipient) -> datetime:
        earliest = _local(night, recipient.earliest, self.tz)
        latest = _local(night, recipient.latest, self.tz)
        sunset = self.night_info(night)[2]
        due = earliest if sunset is None else sunset + recipient.delay
        due = min(max(due, earliest), latest)
        bed = self._bed(night, recipient)
        return due if bed is None else min(due, bed - BRIEF_BEFORE_BED)

    def _bed(self, night: date, recipient: Recipient) -> datetime | None:
        clock = recipient.bedtime
        if night.weekday() in (4, 5) and recipient.bedtime_weekend:
            clock = recipient.bedtime_weekend
        return None if clock is None else _local(night, clock, self.tz)

    def hours(self, night: date, data: dict) -> tuple[list, float]:
        """Hourly factors for the night plus the forecast confidence."""
        place, c = self.place, self.constants
        kp = sorted((_time(t), v) for t, v in data.get("kp") or [])
        smhi = {_time(t): v for t, v in (data.get("smhi") or {}).items()}
        met = {_time(t): v for t, v in (data.get("met") or {}).items()}
        spread = {_time(t): v for t, v in (data.get("ensemble") or {}).items()}
        out, penalties = [], []
        for start in self.night_info(night)[0]:
            value = _kp_at(kp, start)
            if value is None:
                continue
            mid = start + timedelta(minutes=30)
            act = forecast.activity(value, self.kp50, c) * forecast.time_of_night(
                geomag.hours_from_magnetic_midnight(
                    place.lat, place.lon, *sky.subsolar_point(mid)
                ),
                c,
            )
            moon = 1.0
            if place.moon:
                moon = forecast.moon_factor(
                    *sky.moon(mid, place.lat, place.lon), act, c
                )
            clear, disagreement = sky.clear_sky(smhi.get(start), met.get(start), c)
            penalties.append(
                (0.4 if start not in smhi else 0.0)
                + disagreement / 2
                + spread.get(start, 0.0)
            )
            out.append(
                forecast.Hour(
                    start,
                    act,
                    forecast.darkness(sky.sun_elevation(mid, place.lat, place.lon)),
                    moon,
                    clear,
                )
            )
        confidence = max(1 - sum(penalties) / len(penalties), 0.0) if penalties else 0.0
        return out, confidence

    def _fresh(self, data: dict, now: datetime) -> dict:
        """Drop feeds whose own timestamp is too old."""
        data = dict(data)
        if not data.get("kp_time") or now - _time(data["kp_time"]) > KP_MAX_AGE:
            data["kp"] = None
        if not data.get("smhi_time") or now - _time(data["smhi_time"]) > SMHI_MAX_AGE:
            data["smhi"] = None
        oval = data.get("ovation")
        if oval and now - _time(oval[0]) > OVATION_MAX_AGE:
            data["ovation"] = None
        return data

    def tick(
        self, now: datetime, data: dict, recipients: list[Recipient], state: dict
    ) -> Result:
        """Advance `state` (JSON-serialisable, updated in place) to `now`."""
        place, c = self.place, self.constants
        now = now.astimezone(UTC)  # feed keys are UTC
        data = self._fresh(data, now)
        smhi = data.get("smhi")
        if smhi:
            # a fresh SMHI file starts at the next full hour: borrow it for this one
            this, following = (
                (_hour(now) + timedelta(hours=i)).isoformat() for i in (0, 1)
            )
            if this not in smhi and following in smhi:
                data["smhi"] = {**smhi, this: smhi[following]}
        local = now.astimezone(self.tz)
        night = night_of(local)
        _, off_season, _ = self.night_info(night)
        hours, confidence = self.hours(night, data)
        current = _hour(now)
        ahead_hours = [h for h in hours if h.start >= current]
        tonight = forecast.best_window(ahead_hours)

        last = state.get("checked")
        if not last or now - _time(last) >= CHECK_EVERY:
            state["checked"] = now.isoformat()
            state["seq"] = state.get("seq", 0) + 1

        layers = (data.get("smhi") or {}).get(current.isoformat())
        total = (data.get("met") or {}).get(current.isoformat())
        clear, disagreement = sky.clear_sky(layers, total, c)
        stations = [
            nowcast.Station(s[0], s[1], s[2], s[3], s[4], _time(s[5]))
            for s in data.get("stations") or []
        ]
        mag = nowcast.magnetics(stations, place.mlat, place.horizon, now)
        # consecutive distinct readings above a limit
        if mag.strength is None:
            state["streak"], state["r_time"] = 0, None
        elif state.get("r_time") != mag.time.isoformat():
            previous = state.get("r_time")
            consecutive = previous and mag.time - _time(previous) <= nowcast.R_MAX_AGE
            state["streak"] = state.get("streak", 0) + 1 if consecutive else 1
            state["r_time"] = mag.time.isoformat()
        rows = [(_time(t), bz) for t, bz in data.get("wind") or []]
        south = nowcast.wind_south(rows, now, c)
        oval = data.get("ovation")
        in_view = None if oval is None else oval[1] >= c.ovation_in_view
        sun = sky.sun_elevation(now, place.lat, place.lon)
        dark = not off_season and sun <= -place.darkness
        visible = bool(
            dark
            and mag.strength
            and clear is not None
            and clear >= machine.BALANCES["balanced"][1]
            and (
                mag.strength == "strong"
                or nowcast.moderate_ok(1, state["streak"], south, in_view)
            )
        )

        messages, before, phases, reports = [], {}, {}, {}
        states = state.setdefault("recipients", {})
        for person in (Recipient(PLACE, bedtime=None), *recipients):
            bed = self._bed(night, person)
            awake, morning = True, False
            if bed is not None:
                # quiet from bedtime until the first `quiet_until` after it
                quiet_end = datetime.combine(bed.date(), person.quiet_until, self.tz)
                if quiet_end <= bed:
                    quiet_end += timedelta(days=1)
                awake = not bed <= local < quiet_end
                morning = local.hour < 12 and local >= quiet_end
            window = forecast.best_window(
                [h for h in ahead_hours if bed is None or h.start < bed]
            )
            before[person.id] = window
            due = self.brief_time(night, person)
            # never announce "tonight" the morning after, e.g. after a late install
            last_call = bed or due + timedelta(hours=8)
            tick = machine.Tick(
                now=now,
                night=night.isoformat(),
                awake=awake,
                morning=morning,
                home=person.home,
                off_season=off_season,
                brief_due=due <= local < last_call,
                seq=state["seq"],
                before_bed=window,
                whole_night=tonight,
                dark=dark,
                clear=clear,
                r_fresh=mag.fresh,
                strength=mag.strength,
                elevation=mag.elevation,
                streak=state.get("streak", 0),
                south=south,
                oval=in_view,
                ahead=nowcast.wind_ahead(rows, now, c),
            )
            own = machine.State(**states.get(person.id, {}))
            messages += [(person.id, m) for m in machine.step(own, person.rules, tick)]
            phases[person.id] = machine.phase(own, person.rules, tick)
            reports[person.id] = machine.report(own, person.rules, tick) | {
                "brief_at": due.isoformat(),
                "bedtime": bed and bed.isoformat(),
            }
            states[person.id] = asdict(own)

        moon_height, moon_lit = sky.moon(now, place.lat, place.lon)
        kp_rows = sorted((_time(t), v) for t, v in data.get("kp") or [])
        arrived = [bz for t, bz in rows if t <= now]
        inputs = {
            "sun_elevation": round(sun, 1),
            "dark_below": -place.darkness,
            "moon_elevation": round(moon_height, 1),
            "moon_illumination": round(moon_lit, 2),
            "kp": _kp_at(kp_rows, current),
            "kp_for_half_chance": round(self.kp50, 1),
            "cloud_low_medium_high": layers,
            "cloud_second_opinion": total,
            "cloud_disagreement": round(disagreement, 2),
            "bz": arrived[-1] if arrived else None,
            "bz_south_limit": c.bz_south,
            "ovation": None if oval is None else oval[1],
            "ovation_support_from": c.ovation_in_view,
        }

        return Result(
            messages=messages,
            night=night.isoformat(),
            off_season=off_season,
            hours=hours,
            tonight=tonight,
            before_bed=before,
            phases=phases,
            confidence=confidence,
            clear=clear,
            magnetics=mag,
            visible=visible,
            watching=dark and (clear is None or clear >= 0.2),
            reports=reports,
            inputs=inputs,
        )
