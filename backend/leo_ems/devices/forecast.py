"""Forecast.Solar — PV-Ertragsprognose (Spec §6, REQ-041).

Zwei Flächen: E3DC Ost 22° + Garagendach Ost/West 15°. Öffentlicher Tier,
Abruf max. 1×/h. Bei Ausfall: letzte Prognose weiterverwenden, Betrieb
unverändert (Fail-Safe E4, Leo 2026-07-12).

Azimut-Konvention Forecast.Solar: -90=Ost, 0=Süd, 90=West.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from .base import DeviceAdapter

# Standort Röthenbach a.d. Pegnitz (aus PV-Projekt)
LAT_DEFAULT = 49.48
LON_DEFAULT = 11.25
# Die zwei Anlagen, jede mit ihren Flächen (Neigung, Azimut, kWp). Getrennt
# gehalten, damit das Dashboard die Prognose je Anlage zeigen kann (Issue #20);
# die Planung rechnet mit der Summe.
ANLAGEN = {
    "haus": [(22, -90, 9.23)],                    # E3DC-Anlage, Ost 22°
    "garage": [(15, -90, 2.82), (15, 90, 2.82)],  # Sungrow, Ost/West 15°, je halbe kWp
}
FLAECHEN = [f for flaechen in ANLAGEN.values() for f in flaechen]
# Nach einem Fehlschlag erst nach dieser Pause wieder fragen. Ohne sie ginge
# jeder 10-s-Tick an Forecast.Solar — drei Anfragen je Tick gegen ein Limit
# von zwölf je Stunde. Solange gesperrt, arbeitet die Regelschleife mit der
# letzten gespeicherten Prognose (Fail-Safe E4).
FEHLER_PAUSE = timedelta(minutes=30)


def summiere(*kurven: dict[str, float]) -> dict[str, float]:
    """Wattkurven punktweise addieren (Zeitstempel als Schlüssel)."""
    summe: dict[str, float] = {}
    for kurve in kurven:
        for ts, w in kurve.items():
            summe[ts] = summe.get(ts, 0.0) + float(w)
    return dict(sorted(summe.items()))


class ForecastAdapter(DeviceAdapter):
    """Echter Adapter gegen api.forecast.solar (je Anlage summiert).

    Liefert `{"watts": Summe, "anlagen": {"haus": …, "garage": …}, "abgerufen": ISO}`.
    Die Zeitstempel sind Ortszeit am Standort.
    """

    name = "forecast"

    def __init__(self, lat: float = LAT_DEFAULT, lon: float = LON_DEFAULT, min_intervall_s: int = 3600):
        self._lat = lat
        self._lon = lon
        self._min_intervall = timedelta(seconds=min_intervall_s)
        self._cache: dict = {}
        self._last: datetime | None = None
        self._gesperrt_bis: datetime | None = None

    async def read(self) -> dict:  # pragma: no cover — externer Dienst
        import aiohttp

        jetzt = datetime.now()
        # Rate-Limit: höchstens 1×/h abrufen, sonst Cache zurückgeben (E4)
        if self._last is not None and jetzt - self._last < self._min_intervall and self._cache:
            return self._cache
        if self._gesperrt_bis is not None and jetzt < self._gesperrt_bis:
            raise ConnectionError(f"Forecast.Solar nach Fehler pausiert bis {self._gesperrt_bis:%H:%M}")

        anlagen: dict[str, dict[str, float]] = {}
        try:
            async with aiohttp.ClientSession() as s:
                for anlage, flaechen in ANLAGEN.items():
                    kurven = []
                    for neigung, azimut, kwp in flaechen:
                        url = (f"https://api.forecast.solar/estimate/"
                               f"{self._lat}/{self._lon}/{neigung}/{azimut}/{kwp}")
                        async with s.get(url) as r:
                            r.raise_for_status()
                            kurven.append((await r.json())["result"]["watts"])
                    anlagen[anlage] = summiere(*kurven)
        except BaseException:
            self._gesperrt_bis = jetzt + FEHLER_PAUSE
            raise
        self._gesperrt_bis = None
        self._cache = {
            "watts": summiere(*anlagen.values()),
            "anlagen": anlagen,
            "abgerufen": jetzt.isoformat(timespec="seconds"),
        }
        self._last = jetzt
        return self._cache

    @property
    def last_update(self) -> datetime | None:
        return self._last

    def erwartete_wh_bis(self, jetzt: datetime, bis: datetime) -> float:
        """Erwartete Energie (Wh) zwischen jetzt und `bis` (Spec §4.3)."""
        from ..planner.prognose import energie_wh

        return energie_wh(self._cache.get("watts", {}), jetzt, bis)


class ForecastSimulator(DeviceAdapter):
    """Simulator mit vorgegebener Wattkurve, wahlweise je Anlage."""

    name = "forecast"

    def __init__(self, watts: dict | None = None, anlagen: dict | None = None):
        self.anlagen = anlagen or {}
        self._watts = watts if watts is not None else summiere(*self.anlagen.values())
        self.available = True
        self._last: datetime | None = None

    async def read(self) -> dict:
        if not self.available:
            raise ConnectionError("Forecast.Solar nicht erreichbar (Simulator)")
        self._last = datetime.now()
        return {"watts": self._watts, "anlagen": self.anlagen,
                "abgerufen": self._last.isoformat(timespec="seconds")}

    @property
    def last_update(self) -> datetime | None:
        return self._last

    def erwartete_wh_bis(self, jetzt: datetime, bis: datetime) -> float:
        from ..planner.prognose import energie_wh

        return energie_wh(self._watts, jetzt, bis)
