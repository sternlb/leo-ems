"""Škoda Enyaq — Fahrzeug-SoC über die Škoda-Integration in Home Assistant (Spec §1/§4.4, E3).

Bis v0.22 sprach der Adapter selbst mit der Škoda-Cloud (Bibliothek `myskoda`,
inoffizielle App-API). Škoda hat im November 2026 eine offizielle, öffentliche
API veröffentlicht und die alte für Drittprogramme gesperrt; `myskoda` ist End
of Life, seit Anfang Dezember 2026 scheiterte jeder Login mit
`AuthorizationFailedError` (docs/skoda-umstellung.md).

Die offizielle API hat ein Ratenlimit von **20 Anfragen pro Stunde je VIN**. Die
HA-Core-Integration `skoda` pollt bereits alle 5 min (12/h). Ein eigener Client im
EMS würde sich das Kontingent mit HA teilen — der alte Adapter hat bei jedem
10-s-Tick gefragt. Deshalb liest das EMS die Entity der HA-Integration, wie bei
der Wärmepumpe (Zugang: `ha_api.py`). Das kostet keine einzige Cloud-Anfrage und
keinen API-Key im Add-on.

Bei Ausfall bleibt der Betrieb unverändert (Fail-Safe E3, Leo 2026-07-12).
"""

from __future__ import annotations

from datetime import datetime, timedelta

from .base import DeviceAdapter
from .ha_api import AUSGEFALLEN, HAApiAdapter, _zahl

# Entity der HA-Integration „Škoda" an Leos Instanz (eingerichtet 2026-12-17).
SOC_ENTITY = "sensor.garage_enyaq_battery_state_of_charge"


def _zeitpunkt(text: str | None) -> datetime | None:
    """ISO-Zeitstempel aus HA → naive Ortszeit (wie `datetime.now()` im EMS)."""
    if not text:
        return None
    try:
        zeit = datetime.fromisoformat(text)
    except ValueError:
        return None
    return zeit.astimezone().replace(tzinfo=None) if zeit.tzinfo else zeit


class SkodaAdapter(HAApiAdapter):
    """Liest den Fahrzeug-SoC aus der HA-Integration „Škoda"."""

    name = "skoda"
    anzeige_name = "Škoda"

    def __init__(
        self,
        soc_entity: str = SOC_ENTITY,
        base_url: str | None = None,
        token: str | None = None,
        poll_s: float = 60.0,
        timeout_s: float = 10.0,
    ):
        super().__init__(base_url=base_url, token=token, timeout_s=timeout_s)
        self.soc_entity = soc_entity
        # HA holt den Wert ohnehin nur alle 5 min aus der Cloud — öfter als
        # minütlich nachzufragen bringt nichts, auch wenn es lokal billig ist.
        self._poll_s = poll_s
        self._gelesen: datetime | None = None
        self._cache: dict | None = None
        self._stand: datetime | None = None

    async def read(self) -> dict:
        if self._cache is not None and self._gelesen is not None:
            if datetime.now() - self._gelesen < timedelta(seconds=self._poll_s):
                return self._cache

        entity = await self._entity(self.soc_entity)
        if entity is None:
            # HA kennt die Entity nicht: Integration entfernt oder umbenannt.
            raise ConnectionError(
                f"Entity {self.soc_entity} gibt es in Home Assistant nicht "
                "(Škoda-Integration entfernt oder umbenannt? Option skoda_soc_entity)"
            )
        roh = str(entity.get("state", "")).strip()
        if roh.lower() in AUSGEFALLEN:
            # Typisch: Integration lädt nicht (API-Key abgelaufen → Re-Auth in HA),
            # Ratenlimit erreicht oder Fahrzeug ohne Verbindung. E3: Betrieb
            # unverändert. Keine 0 melden — die Garantieladung würde sonst
            # mit einem leeren Akku rechnen und aus dem Netz laden.
            raise ConnectionError(f"Škoda-Integration liefert keinen SoC ({self.soc_entity}: {roh})")
        soc = _zahl(roh)
        if soc is None or not 0 <= soc <= 100:
            raise ConnectionError(f"Škoda-SoC unplausibel ({self.soc_entity}: {roh!r})")

        # Stand der Daten ist der Zeitpunkt, zu dem HA den Wert bekommen hat, nicht
        # der Moment, in dem das EMS fragt. `last_updated` bleibt stehen, solange
        # sich der Wert nicht ändert — für ein parkendes Auto richtig alt.
        self._stand = _zeitpunkt(entity.get("last_updated"))
        self._gelesen = datetime.now()
        self.letzter_fehler = None
        self._cache = {
            "soc_pct": soc,
            "stand": self._stand.isoformat(timespec="seconds") if self._stand else None,
        }
        return self._cache

    @property
    def last_update(self) -> datetime | None:
        return self._stand


class SkodaSimulator(DeviceAdapter):
    """Simulator: fester/steuerbarer SoC; available=False erzwingt Ausfall (E3)."""

    name = "skoda"

    def __init__(self, soc_pct: float = 60.0):
        self.soc_pct = soc_pct
        self.available = True
        self._last: datetime | None = None

    async def read(self) -> dict:
        if not self.available:
            raise ConnectionError("Škoda-Cloud nicht erreichbar (Simulator)")
        self._last = datetime.now()
        return {"soc_pct": self.soc_pct}

    @property
    def last_update(self) -> datetime | None:
        return self._last
