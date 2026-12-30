# Aurora Watch

Home Assistant integration that forecasts tonight's aurora in the early evening,
rechecks it every half hour, and sends **"go out now"** only when live
magnetometer data and a clear sky agree. The Kp forecast decides whether to watch;
it never triggers the live alert.

Most nights you will notice nothing.

| Stage | When | Condition (default) |
| --- | --- | --- |
| Evening brief | 30 min after sunset, between 17:00 and 20:30 | chance at least 30 % |
| Update | rechecked every 30 min | chance crosses a tier for two checks |
| Heads-up | 30-60 min ahead | brief sent, sky clear, solar wind favourable |
| Go out now | live | magnetometer over its limit, dark, clear |

Nothing is sent after a recipient's bedtime unless they tapped **Wake me**, and
then only for strong activity.

## Install

[![Open in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=phldgmn&repository=ha-aurora-watch&category=integration)

1. HACS > three-dot menu > **Custom repositories** > add
   `https://github.com/phldgmn/ha-aurora-watch` as type *Integration*.
2. Download **Aurora Watch** and restart Home Assistant.
3. Settings > Devices & services > Add integration > **Aurora Watch**. This creates a *place*.
4. On that entry choose **Add recipient** for each person, then press their
   *Send test message* button.

Requires Home Assistant 2026.3 or newer.

Measure your northern treeline angle first (phone level, from where you would
stand). It has the largest effect of all settings.

Notify targets: any `notify` entity. **Wake me**, the feedback buttons and critical
sound need a Home Assistant Companion app target. A notify group gets plain text.
Critical sound also needs critical notifications allowed on the phone.

## Entities

| Entity | Purpose |
| --- | --- |
| `sensor.aurora_chance_tonight` | percent; tier, best window, weakest factor, confidence, hourly values |
| `sensor.aurora_<name>_chance_before_bedtime` | the figure used in that person's brief |
| `sensor.aurora_activity_now` | activity against the limit, 1.0 = reached |
| `sensor.aurora_clear_sky` | clear-sky chance to the north now |
| `binary_sensor.aurora_visible_now` | live rule met at the balanced setting |
| `event.aurora_watch` | `brief`, `upgrade`, `downgrade`, `heads_up`, `go_now` ([example](examples/automation.yaml)) |
| `switch.aurora_<name>_wake_me_tonight` | resets each morning |
| `button.aurora_seen`, `button.aurora_not_seen` | feedback for tuning |

The names assume the place is called "Aurora". `event.aurora_watch` and the place
sensors follow default rules (balanced, no bedtime), independent of recipients.

## Why was (or wasn't) I alerted?

The **Diagnostic** section of each device shows what the decisions are made of.

| Entity | Purpose |
| --- | --- |
| `sensor.aurora_alert_status`, `sensor.aurora_<name>_alert_status` | first thing blocking "go out now"; all blockers, thresholds, brief status and brief time as attributes |
| `sensor.aurora_kp_forecast_now` | forecast Kp, and the Kp needed for a 50 % chance at your place |
| `sensor.aurora_solar_wind_bz` | southward (negative) Bz supports moderate activity |
| `sensor.aurora_ovation_in_view` | highest OVATION probability to the north |
| `sensor.aurora_forecast_confidence` | lower when cloud sources are missing or disagree |
| `sensor.aurora_failed_data_sources` | feeds whose last fetch failed |

The chance sensors list their `factors` (activity, darkness, moon, clear sky),
`sensor.aurora_activity_now` each magnetometer station and whether it counted, and
`sensor.aurora_clear_sky` the cloud layers. **Download diagnostics** on the
integration page gives all of it as one file, without position, names and targets.

## Data sources

| Source | Gives |
| --- | --- |
| [NOAA SWPC](https://www.swpc.noaa.gov/) | Kp forecast, propagated solar wind, OVATION |
| [SMHI](https://opendata.smhi.se/) SNOW1g | cloud by layer, sampled along your line of sight |
| Any weather entity (optional) | second opinion on cloud |
| [Open-Meteo](https://open-meteo.com/) ensemble (CC BY 4.0) | cloud uncertainty |
| [FMI](https://space.fmi.fi/) R-index (CC BY 4.0) | live magnetometers, the trigger |

No API keys. **Coverage:** SMHI covers the Nordic region only; elsewhere cloud
comes from your weather entity alone. Live alerts need an FMI station near your
magnetic latitude (Finland and Estonia), so this is built for northern Europe.

## Limits

- The evening value is a planning aid. The model constants are starting values, not
  established figures.
- The magnetometers can be hundreds of kilometres away, so a local burst can be missed.
- Cloud over a specific valley is uncertain, and fog forms locally.
- No alerts while the sun never gets 12° below the horizon.

## Tuning

One record per night is written in the morning to
`config/aurora_watch/nights_<entry>.jsonl` (the folder is configurable, to spare an
SD card). After about 25 nights with feedback, compare constants from
[`const.py`](custom_components/aurora_watch/model/const.py) on past nights:

```sh
scripts/replay.py nights_abc.jsonl --b kp50_offset=0.8
```

Tuning changes the constants and never your settings.

## Development

```sh
uv venv -p 3.14 && uv pip install -r requirements_test.txt
.venv/bin/pytest
```

`custom_components/aurora_watch/model/` has no Home Assistant imports.

## License

MIT. Data remains subject to its providers' terms.
