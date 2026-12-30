"""Tunable model constants. Starting values, not established figures."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Constants:
    edge_kp0: float = 66.3  # magnetic latitude of the oval edge at Kp 0
    edge_deg_per_kp: float = 2.0
    kp50_offset: float = 1.0  # the edge itself is faint
    kp_sigma: float = 1.2  # uncertainty of the Kp forecast
    visibility_width: float = 0.5
    tod_full_hours: float = 3.0  # hours from magnetic midnight with factor 1
    tod_low_hours: float = 6.0
    tod_low: float = 0.4
    moon_max: float = 0.3
    low_cloud_weight: float = 1.0
    medium_cloud_weight: float = 1.0
    high_cloud_weight: float = 0.4
    ovation_in_view: float = 15.0  # OVATION probability that counts as support
    bz_south: float = -5.0
