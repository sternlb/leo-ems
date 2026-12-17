"""Gemeinsamer Zugang zur Home-Assistant-REST-API für Adapter, die Geräte über HA lesen.

Zwei Geräte hängen nicht direkt am EMS, sondern über ihre HA-Integration:

- die **Wärmepumpe** (MyVaillant-Cloud, `vaillant.py`, seit v0.4.0) und
- das **Fahrzeug** (offizielle Škoda-API, `skoda.py`, seit v0.23.0).

Grund ist beide Male derselbe: Die Cloud ist bereits in Home Assistant
angebunden, ein zweiter Client bräuchte einen zweiten Login und teilte sich mit
HA das Anfrage-Budget des Herstellers (ADR-004, Ausnahmen).

Zugang: als Add-on mit dem `SUPERVISOR_TOKEN` — dafür braucht das Add-on
`homeassistant_api: true` (config.yaml). Welcher *Weg* zu Home Assistant führt,
hängt vom Netzmodus ab, deshalb probiert der Adapter beim ersten Lesen die
bekannten Wege durch (`HA_KANDIDATEN`) und merkt sich den, der antwortet — im
`host_network`-Modus gibt es keine Docker-DNS, im Bridge-Netz keinen Host-Port.
Basis-URL und Token sind über die Add-on-Optionen überschreibbar (Entwicklung am
PC, Zugriff über einen Long-Lived Token); dann wird nichts durchprobiert.

Bis v0.22 stand all das in `vaillant.py`. Herausgelöst mit dem Škoda-Umbau, damit
der zweite Adapter es nicht kopiert.
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta

from .base import DeviceAdapter

try:  # aiohttp nur im echten Betrieb nötig, nicht für Tests/Simulator
    import aiohttp
except ImportError:  # pragma: no cover
    aiohttp = None

# Wege zur HA-Core-API, in der Reihenfolge, in der sie probiert werden. Alle vier
# akzeptieren den `SUPERVISOR_TOKEN` — was sie unterscheidet, ist die Erreichbarkeit:
#
#   1. Supervisor-Proxy über Docker-DNS — der dokumentierte Weg, aber der Name
#      „supervisor“ löst nur im Bridge-Netz auf.
#   2. derselbe Proxy per IP — für `host_network: true` (kein Docker-DNS).
#   3. Core direkt auf dem Host: im Host-Netz liegt der veröffentlichte Port 8123
#      auf dem Loopback. Unabhängig vom Supervisor.
#   4. Core über Docker-DNS — Rückfall fürs Bridge-Netz.
#
# Kein Weg ist überall verfügbar, deshalb wird gesucht statt geraten (v0.6.2).
HA_KANDIDATEN = (
    "http://supervisor/core/api",
    "http://172.30.32.2/core/api",
    "http://127.0.0.1:8123/api",
    "http://homeassistant:8123/api",
)

# Rückwärtskompatibel: bisher fest verdrahtete Adresse
SUPERVISOR_CORE_URL = HA_KANDIDATEN[1]

# Nach einem gescheiterten Zugangs-Versuch so lange nicht erneut suchen. Sonst
# würde jeder 10-s-Tick vier Kandidaten durchprobieren und die Schleife bremsen.
ZUGANG_BACKOFF_S = 60.0
PROBE_TIMEOUT_S = 3.0

# Der Supervisor legt seinen Add-on-Token in die Umgebung. `SUPERVISOR_TOKEN` ist
# der aktuelle Name, `HASSIO_TOKEN` der alte — beide werden gesetzt, aber nicht in
# jeder HAOS-Generation beide. Reihenfolge = Vorrang.
TOKEN_ENV = ("SUPERVISOR_TOKEN", "HASSIO_TOKEN")

# HA liefert für nicht gelieferte Werte diese Zustände statt einer Zahl
LEER = ("unknown", "unavailable", "none", "None", "")

# Davon bedeutet nur diese Teilmenge „der Wert ist gerade nicht zu haben".
# `none`/`""` sind bei Textsensoren echte Werte — die Warmwasser-Sonderfunktion
# meldet im Normalbetrieb genau das. Ein `unavailable` dagegen heißt: die
# Integration liefert nicht, und dann darf das nicht still zu None werden.
AUSGEFALLEN = ("unavailable", "unknown")


def _token_aus_umgebung() -> str:
    for name in TOKEN_ENV:
        wert = os.environ.get(name)
        if wert:
            return wert
    return ""


def _zahl(state: str | None) -> float | None:
    if state is None or state in LEER:
        return None
    try:
        return float(state)
    except (TypeError, ValueError):
        return None


class HAApiAdapter(DeviceAdapter):
    """Basisklasse: HA-Zugang suchen, Entities lesen, Services aufrufen."""

    # Für Log-Zeilen („[leo-ems] Wärmepumpe: HA-API über …")
    anzeige_name = "Home Assistant"

    def __init__(self, base_url: str | None = None, token: str | None = None,
                 timeout_s: float = 10.0):
        # Explizit konfiguriert (Entwicklung am PC) → genau diese Adresse, sonst suchen
        self._kandidaten = (base_url.rstrip("/"),) if base_url else HA_KANDIDATEN
        self.base_url: str | None = self._kandidaten[0] if base_url else None
        self.token = token or _token_aus_umgebung()
        self.schreibzugriffe = 0          # Zähler fürs Protokoll (REQ-014)
        self.letzter_fehler: str | None = None   # Klartext für Status/Diagnose
        self._timeout_s = timeout_s
        self._session = None
        self._suche_bis: datetime | None = None  # Backoff nach fehlgeschlagener Suche

    def token_herkunft(self) -> str:
        """Woher der Token kommt — für Fehlermeldung und Diagnose, nie der Token selbst."""
        if not self.token:
            vorhanden = [n for n in TOKEN_ENV if os.environ.get(n)]
            return f"kein Token (Umgebung: {vorhanden or 'keine der ' + str(TOKEN_ENV)})"
        quelle = next((n for n in TOKEN_ENV if os.environ.get(n) == self.token), "Option ha_token")
        return f"Token aus {quelle}, {len(self.token)} Zeichen"

    async def _session_holen(self):
        if aiohttp is None:  # pragma: no cover
            raise RuntimeError("aiohttp nicht installiert")
        if self._session is None:
            self._session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=self._timeout_s),
                headers={"Authorization": f"Bearer {self.token}"},
            )
        return self._session

    async def _erreichbar(self, basis: str) -> int:
        """HTTP-Status der API-Wurzel (`{"message": "API running."}`) — 200 = Zugang steht.

        Trennt die beiden Fehlerbilder, die sonst gleich aussehen: 401 heißt „Weg
        richtig, Token abgelehnt", ein Verbindungsfehler heißt „Weg gibt es hier nicht".
        """
        sess = await self._session_holen()
        async with sess.get(f"{basis}/", timeout=aiohttp.ClientTimeout(total=PROBE_TIMEOUT_S)) as resp:
            return resp.status

    async def _basis(self) -> str:
        """Adresse der HA-API — beim ersten Mal gesucht, danach gemerkt."""
        if self.base_url is not None:
            return self.base_url
        if self._suche_bis is not None and datetime.now() < self._suche_bis:
            raise ConnectionError(self.letzter_fehler or "kein Zugang zu Home Assistant")

        wege = []
        for kandidat in self._kandidaten:
            try:
                status = await self._erreichbar(kandidat)
            except Exception as exc:
                wege.append(f"{kandidat} → {type(exc).__name__}")
                continue
            if status == 200:
                self.base_url = kandidat
                self.letzter_fehler = None
                self._suche_bis = None
                print(f"[leo-ems] {self.anzeige_name}: HA-API über {kandidat}", flush=True)
                return kandidat
            wege.append(f"{kandidat} → HTTP {status}")

        # Ohne Token sieht jeder Weg wie „401" aus — das ist die häufigere Ursache
        # als eine falsche Adresse, deshalb steht sie zuerst im Klartext. Welche
        # Token-Quellen es überhaupt gab, gehört dazu: sonst ist nicht zu
        # unterscheiden, ob der Supervisor keinen Token liefert oder ob er
        # abgelehnt wird.
        self.letzter_fehler = (
            f"kein Zugang zu Home Assistant ({self.token_herkunft()}): " + ", ".join(wege)
        )
        self._suche_bis = datetime.now() + timedelta(seconds=ZUGANG_BACKOFF_S)
        print(f"[leo-ems] {self.anzeige_name}: {self.letzter_fehler}", flush=True)
        raise ConnectionError(self.letzter_fehler)

    async def _entity(self, entity_id: str) -> dict | None:
        """Vollständiger Zustand einer Entity (state, attributes, Zeitstempel);
        None, wenn HA sie nicht (mehr) kennt."""
        sess = await self._session_holen()
        basis = await self._basis()
        async with sess.get(f"{basis}/states/{entity_id}") as resp:
            if resp.status == 404:
                return None
            resp.raise_for_status()
            return await resp.json()

    async def _state(self, entity_id: str) -> str | None:
        """Rohzustand einer Entity; None, wenn HA sie nicht (mehr) kennt."""
        daten = await self._entity(entity_id)
        return None if daten is None else daten.get("state")

    async def _service(self, domain: str, service: str, daten: dict) -> None:
        sess = await self._session_holen()
        basis = await self._basis()
        async with sess.post(f"{basis}/services/{domain}/{service}", json=daten) as resp:
            resp.raise_for_status()
        self.schreibzugriffe += 1

    async def close(self) -> None:  # pragma: no cover
        if self._session is not None:
            await self._session.close()
