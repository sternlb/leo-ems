"""Škoda Enyaq — Fahrzeug-SoC über die Škoda-Cloud (Spec §1/§4.4, E3).

Cloud-Adapter: SoC kann während der Ruhephase veralten; die Regelschleife
bewertet die Frische und schätzt bei Bedarf (Spec §4.4). Bei Ausfall bleibt
der Betrieb unverändert (Fail-Safe E3, Leo 2026-07-12).
"""

from __future__ import annotations

from datetime import datetime

from .base import DeviceAdapter


class SkodaAdapter(DeviceAdapter):
    """Echter Adapter via myskoda (async Cloud-API)."""

    name = "skoda"

    def __init__(self, user: str, password: str, vin: str | None = None, verbinde=None):
        self._user = user
        self._password = password
        self._vin = vin
        self._client = None
        self._session = None
        self._last: datetime | None = None
        # Baut Client + HTTP-Session. Austauschbar, damit die Wiederanlauf-Logik
        # in `_ensure()` ohne echte Cloud testbar ist (Issue #18).
        self._verbinde = verbinde or self._myskoda_client

    @staticmethod
    async def _myskoda_client():  # pragma: no cover — echte Cloud
        from myskoda import MySkoda  # type: ignore
        import aiohttp

        session = aiohttp.ClientSession()
        return MySkoda(session), session

    async def _ensure(self):
        """Baut die Verbindung auf — und übernimmt sie erst, wenn sie vollständig steht.

        Bis v0.19.0 war `self._client` gesetzt, bevor `connect()` und die
        VIN-Abfrage liefen. Schlug eine davon fehl, galt der Adapter beim
        nächsten Tick als fertig, `self._vin` blieb `None`, und jeder weitere
        Tick fragte `charging/None` ab (400 Bad Request) — bis zum Neustart des
        Add-ons (Issue #18, Ausfall vom 30.08.2026). Jetzt wird alles lokal
        aufgebaut; bei einem Fehler, auch bei Abbruch durch die Zeitgrenze der
        Regelschleife, wird die Session geschlossen und der nächste Tick
        versucht es von vorn.
        """
        if self._client is not None:
            return
        client, session = await self._verbinde()
        try:
            await client.connect(self._user, self._password)
            vin = self._vin
            if vin is None:
                vins = await client.list_vehicle_vins()
                if not vins:
                    raise ConnectionError("Škoda-Konto ohne Fahrzeug — keine VIN gefunden")
                vin = vins[0]
        except BaseException:
            await self._schliessen(session)
            raise
        self._client, self._session, self._vin = client, session, vin

    @staticmethod
    async def _schliessen(session) -> None:
        if session is None:
            return
        try:
            await session.close()
        except Exception:
            pass  # Aufräumen darf den eigentlichen Fehler nicht überdecken

    # myskoda hat den Tippfehler im Feldnamen irgendwann korrigiert. Erst gefunden,
    # als die Lesefehler sichtbar wurden (v0.6.2): der Adapter lief seit dem
    # Go-live in eine AttributeError, deshalb war `soc_fahrzeug` immer null.
    SOC_FELDER = ("state_of_charge_in_percent", "state_of_charged_in_percent")

    @classmethod
    def _soc(cls, batterie) -> float:
        for feld in cls.SOC_FELDER:
            wert = getattr(batterie, feld, None)
            if wert is not None:
                return float(wert)
        raise ConnectionError(
            f"myskoda liefert keinen SoC — keines der Felder {cls.SOC_FELDER} vorhanden"
        )

    async def read(self) -> dict:  # pragma: no cover — echte Cloud
        await self._ensure()
        info = await self._client.get_charging(self._vin)
        status = getattr(info, "status", None)
        if status is None or getattr(status, "battery", None) is None:
            # Fahrzeug schläft → kein Batteriestatus. E3: Betrieb unverändert.
            raise ConnectionError("Škoda-Cloud ohne Batteriestatus (Fahrzeug schläft)")
        soc = self._soc(status.battery)
        self._last = datetime.now()
        return {"soc_pct": float(soc)}

    @property
    def last_update(self) -> datetime | None:
        return self._last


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
