"""Vessel table + proximity list. Port of the Vessel struct/vessels[] array,
updateOrAddVessel/setVesselName/pruneStale/distanceKm/bearingTo/
printVesselsByProximity from ais_nearby_vessels_7.ino.

ORISANT / Grou

Simplification: the original preallocated a fixed MAX_VESSELS=50 array and
had to hand-roll "find a free slot, else evict the oldest" logic purely
because C has no dynamic dict. A plain dict keyed by MMSI does the same
job without that bookkeeping - still pruned on the same STALE_TIMEOUT.

New: implements the CarpeDiem sketch's TODO ("AIS details: limiteren tot
alles binnen 1km, tenzij sneller varend dan 10km en dan max 2km >> en in
bold tonen") as `nearby(...)`'s range filtering + a `close` flag per
result, which a renderer can use to bold/highlight it.
"""
from __future__ import annotations

import json
import math
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional
from carpediem.logging_setup import log

STALE_TIMEOUT_SECONDS = 600  # drop a vessel if not heard from in 10 min, matches original
MAX_CACHED_NAMES = 5000  # AISstream's ~100 km box sees plenty of ships; cap the file
NAME_CACHE_FLUSH_SECONDS = 60

# TODO-derived defaults (see module docstring) - tune to taste.
DEFAULT_RANGE_KM = 1.0
FAST_RANGE_KM = 2.0
FAST_SPEED_KMH_THRESHOLD = 10.0


@dataclass
class Vessel:
    mmsi: int
    lat: Optional[float] = None
    lon: Optional[float] = None
    sog_knots: Optional[float] = None
    cog_deg: Optional[float] = None
    name: Optional[str] = None
    last_seen: float = field(default_factory=time.monotonic)

    @property
    def has_position(self) -> bool:
        return self.lat is not None and self.lon is not None


@dataclass
class VesselProximity:
    vessel: Vessel
    distance_km: float
    bearing_deg: float
    relative_bearing_deg: Optional[float]  # None if own COG unknown; +right/-left of own heading
    close: bool  # True if within the TODO's "show in bold" range


def distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r_km = 6371.0
    d_lat = math.radians(lat2 - lat1)
    d_lon = math.radians(lon2 - lon1)
    a = (math.sin(d_lat / 2) ** 2
         + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(d_lon / 2) ** 2)
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return r_km * c


def bearing_to(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    d_lon = math.radians(lon2 - lon1)
    y = math.sin(d_lon) * math.cos(math.radians(lat2))
    x = (math.cos(math.radians(lat1)) * math.sin(math.radians(lat2))
         - math.sin(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.cos(d_lon))
    return math.degrees(math.atan2(y, x)) % 360.0


class VesselTracker:
    def __init__(self, name_cache_file: Optional[Path] = None) -> None:
        self._vessels: Dict[int, Vessel] = {}
        # MMSI -> name, outlives pruning and (when a file is given) restarts.
        self._names: Dict[int, str] = {}
        self._name_cache_file = name_cache_file
        self._names_dirty = False
        self._last_flush = time.monotonic()
        self._load_names()

    # ---- persistent name cache ----

    def _load_names(self) -> None:
        if self._name_cache_file is None:
            return
        try:
            raw = json.loads(self._name_cache_file.read_text(encoding="utf-8"))
            self._names = {int(k): str(v) for k, v in raw.items() if v}
            log(9, f"Vessel name cache: loaded {len(self._names)} names")
        except FileNotFoundError:
            pass
        except Exception as exc:  # corrupt file etc. - start empty, it will be rewritten
            log(9, f"Vessel name cache: could not load {self._name_cache_file}: {exc}")

    def _remember_name(self, mmsi: int, name: str) -> None:
        if self._names.get(mmsi) == name:
            return
        self._names.pop(mmsi, None)  # re-insert so the most recently updated is last
        self._names[mmsi] = name
        while len(self._names) > MAX_CACHED_NAMES:
            del self._names[next(iter(self._names))]  # drop oldest
        self._names_dirty = True

    def flush_names(self, force: bool = False) -> None:
        """Write the cache if changed. Throttled so a burst of name
        broadcasts doesn't hammer the Pi's SD card."""
        if self._name_cache_file is None or not self._names_dirty:
            return
        now = time.monotonic()
        if not force and now - self._last_flush < NAME_CACHE_FLUSH_SECONDS:
            return
        self._last_flush = now
        try:
            tmp = self._name_cache_file.with_suffix(".tmp")
            tmp.write_text(json.dumps({str(k): v for k, v in self._names.items()}), encoding="utf-8")
            os.replace(tmp, self._name_cache_file)  # atomic: no half-written file on power loss
            self._names_dirty = False
        except Exception as exc:
            log(9, f"Vessel name cache: could not save: {exc}")

    def update_position(self, mmsi: int, lat: float, lon: float, sog_knots: float, cog_deg: float) -> None:
        v = self._vessels.get(mmsi)
        if v is None:
            v = Vessel(mmsi=mmsi, name=self._names.get(mmsi))
            self._vessels[mmsi] = v
        v.lat, v.lon, v.sog_knots, v.cog_deg = lat, lon, sog_knots, cog_deg
        v.last_seen = time.monotonic()

    def set_name(self, mmsi: int, name: str) -> None:
        if not name:
            return  # nothing decoded, don't overwrite with blank
        v = self._vessels.get(mmsi)
        if v is None:
            v = Vessel(mmsi=mmsi)
            self._vessels[mmsi] = v

        if v.name is None:
            log(10, f"Matched MMSI {mmsi} to vessel name '{name}'")

        v.name = name
        v.last_seen = time.monotonic()
        self._remember_name(mmsi, name)

    def set_name_from_aisstream(self, mmsi: int, name: str) -> None:
        """Like set_name, but for names coming from AISstream.io rather
        than the em-trak receiver. AISstream subscribes to a ~1-degree
        bounding box (100km+ across), far wider than em-trak's actual VHF
        range, so it reports ShipStaticData for plenty of vessels that
        were never physically nearby (e.g. Rotterdam traffic while
        sitting in Leiden). Only attach the name to a vessel em-trak has
        already recorded locally, and don't touch last_seen - a
        recurring name broadcast shouldn't keep an otherwise-stale vessel
        from being pruned. The name itself is always cached though, so
        when that vessel does turn up nearby it is named immediately."""
        if not name:
            return
        self._remember_name(mmsi, name)
        v = self._vessels.get(mmsi)
        if v is None:
            return  # not something em-trak has actually seen nearby

        if v.name is None:
            log(10, f"Matched MMSI {mmsi} to vessel name '{name}' via AISstream.io")

        v.name = name

    def prune_stale(self) -> None:
        now = time.monotonic()
        stale = [mmsi for mmsi, v in self._vessels.items() if now - v.last_seen > STALE_TIMEOUT_SECONDS]
        for mmsi in stale:
            del self._vessels[mmsi]
        self.flush_names()

    def nearby(
        self,
        own_lat: float,
        own_lon: float,
        own_cog: Optional[float] = None,
        own_speed_kmh: float = 0.0,
        apply_range_filter: bool = False,
        max_range_km: Optional[float] = None,
    ) -> List[VesselProximity]:
        """Sorted-by-distance proximity list, mirroring
        printVesselsByProximity()'s sort. Only vessels with a known
        position are included (name-only entries are skipped, same as the
        original).

        If apply_range_filter is True, applies the CarpeDiem TODO rule:
        only include vessels within DEFAULT_RANGE_KM, or FAST_RANGE_KM if
        own_speed_kmh exceeds FAST_SPEED_KMH_THRESHOLD. `close` is always
        set on each result regardless of the filter, so a renderer can
        choose to bold nearby vessels even when the filter itself is off.

        max_range_km is a separate, simpler cutoff (config.ais.max_range_km)
        for "how far out do I want to see vessels at all" - independent of
        the speed-based TODO logic above. Vessels farther than this are
        excluded whenever it's given, regardless of apply_range_filter.
        """
        max_range = FAST_RANGE_KM if own_speed_kmh > FAST_SPEED_KMH_THRESHOLD else DEFAULT_RANGE_KM

        results: List[VesselProximity] = []
        for v in self._vessels.values():
            if not v.has_position:
                continue
            d = distance_km(own_lat, own_lon, v.lat, v.lon)
            if apply_range_filter and d > max_range:
                continue
            if max_range_km is not None and d > max_range_km:
                continue
            brg = bearing_to(own_lat, own_lon, v.lat, v.lon)
            rel = None
            if own_cog is not None:
                rel = ((brg - own_cog + 540.0) % 360.0) - 180.0  # normalize to -180..180
            results.append(VesselProximity(
                vessel=v, distance_km=d, bearing_deg=brg,
                relative_bearing_deg=rel, close=d <= DEFAULT_RANGE_KM,
            ))

        results.sort(key=lambda r: r.distance_km)
        return results

    def __len__(self) -> int:
        return len(self._vessels)
