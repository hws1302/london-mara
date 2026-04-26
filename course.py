"""Generic race-course representation.

A `Course` is a polyline of (lat, lon, cum_dist_km) points that supports
interpolated position lookup at any distance along the course. It also exposes
Web-Mercator (EPSG:3857) coordinates for plotting on contextily tile basemaps.

Usage:
    course = Course.from_gpx("data/course.gpx", total_km=42.195)
    x, y = course.position_at(21.0975)   # Web-Mercator coords at half-marathon
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

import gpxpy
import gpxpy.gpx
import numpy as np
from pyproj import Transformer

_TO_MERCATOR = Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True)
_EARTH_RADIUS_KM = 6371.0


def _haversine_km(lat0, lon0, lat1, lon1):
    p0 = np.radians(lat0)
    p1 = np.radians(lat1)
    dp = p1 - p0
    dl = np.radians(lon1 - lon0)
    a = np.sin(dp / 2) ** 2 + np.cos(p0) * np.cos(p1) * np.sin(dl / 2) ** 2
    return 2 * _EARTH_RADIUS_KM * np.arcsin(np.sqrt(a))


class Course:
    def __init__(self, lats, lons, cum_km):
        self.lats = np.asarray(lats, dtype=float)
        self.lons = np.asarray(lons, dtype=float)
        self.cum_km = np.asarray(cum_km, dtype=float)
        if not (len(self.lats) == len(self.lons) == len(self.cum_km)):
            raise ValueError("lats, lons, cum_km must all be the same length")
        if len(self.lats) < 2:
            raise ValueError("course needs at least 2 points")
        self.total_km = float(self.cum_km[-1])
        xs, ys = _TO_MERCATOR.transform(self.lons, self.lats)
        self.xs = np.asarray(xs)
        self.ys = np.asarray(ys)

    @classmethod
    def from_gpx(cls, path: str | Path, total_km: Optional[float] = None) -> "Course":
        """Load a course from a GPX file.

        If `total_km` is given, cumulative distances are linearly rescaled so the
        course ends at exactly that value — useful when GPX track length differs
        from the official course length (GPS noise, route-choice drift).
        """
        with open(path) as f:
            gpx = gpxpy.parse(f)
        pts = [p for trk in gpx.tracks for seg in trk.segments for p in seg.points]
        if not pts:
            raise ValueError(f"no track points found in {path}")
        lats = np.array([p.latitude for p in pts])
        lons = np.array([p.longitude for p in pts])
        seg_km = _haversine_km(lats[:-1], lons[:-1], lats[1:], lons[1:])
        cum_km = np.concatenate([[0.0], np.cumsum(seg_km)])
        if total_km is not None and cum_km[-1] > 0:
            cum_km = cum_km * (total_km / cum_km[-1])
        return cls(lats, lons, cum_km)

    def position_at(self, d_km: float) -> tuple[float, float]:
        """Web-Mercator (x, y) at distance d_km along the course."""
        d = float(np.clip(d_km, 0.0, self.total_km))
        i = int(np.searchsorted(self.cum_km, d))
        if i == 0:
            return float(self.xs[0]), float(self.ys[0])
        i = min(i, len(self.cum_km) - 1)
        d0, d1 = self.cum_km[i - 1], self.cum_km[i]
        if d1 == d0:
            return float(self.xs[i]), float(self.ys[i])
        f = (d - d0) / (d1 - d0)
        x = self.xs[i - 1] + f * (self.xs[i] - self.xs[i - 1])
        y = self.ys[i - 1] + f * (self.ys[i] - self.ys[i - 1])
        return float(x), float(y)
