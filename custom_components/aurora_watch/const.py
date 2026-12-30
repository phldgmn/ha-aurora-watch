"""Constants of the Home Assistant layer."""

DOMAIN = "aurora_watch"
PLATFORMS = ["binary_sensor", "button", "event", "sensor", "switch"]
RECIPIENT = "recipient"
EVENT_TYPES = ["brief", "upgrade", "downgrade", "heads_up", "go_now"]
ATTRIBUTION = (
    "Magnetometer data: Finnish Meteorological Institute (CC BY 4.0). "
    "Kp, solar wind, OVATION: NOAA SWPC. Cloud: SMHI, met.no, Open-Meteo."
)

ANGLE = "angle"
WEATHER = "weather_entity"
DARKNESS = "darkness"
MOON = "moon"
SOLAR_WIND = "solar_wind"
OVATION = "ovation"
LOG_PATH = "log_path"
MLAT = "magnetic_latitude"

FEEDBACK = ("seen", "nothing", "cloudy", "no_look")
