"""Adapter-Simulatoren + Factory (Fail-Safe-Verhalten, Sungrow-Stub)."""

import asyncio
from datetime import datetime, timedelta

import pytest

from leo_ems.devices.factory import build_adapters
from leo_ems.devices.forecast import ForecastSimulator
from leo_ems.devices.skoda import SkodaAdapter, SkodaSimulator
from leo_ems.devices.sungrow import SungrowStub
from leo_ems.devices.vaillant import HA_KANDIDATEN, SENSOREN, VaillantAdapter


def test_skoda_simulator_liest_soc():
    sim = SkodaSimulator(soc_pct=72)
    assert asyncio.run(sim.read())["soc_pct"] == 72


def test_skoda_simulator_ausfall_wirft():
    """E3: Ausfall wird als Exception signalisiert → Loop hält Betrieb unverändert."""
    sim = SkodaSimulator()
    sim.available = False
    with pytest.raises(ConnectionError):
        asyncio.run(sim.read())


def test_sungrow_stub_liefert_null():
    """Spec §6: bis zur Installation konstant 0 W."""
    stub = SungrowStub()
    data = asyncio.run(stub.read())
    assert data["power_w"] == 0.0 and data["installiert"] is False


def test_forecast_erwartete_wh_zwischen():
    watts = {
        "2026-07-16T08:00:00": 1000,
        "2026-07-16T09:00:00": 2000,
        "2026-07-16T10:00:00": 3000,
    }
    sim = ForecastSimulator(watts)
    von = datetime(2026, 7, 16, 8, 30)
    bis = datetime(2026, 7, 16, 10, 0)
    # Fläche unter der linear interpolierten Kurve: 08:30–09:00 im Mittel
    # 1750 W (875 Wh), 09:00–10:00 im Mittel 2500 W. Bis v0.19 wurden die
    # Stundenpunkte einfach addiert (5000 Wh) — ein halber Stundenrand zu viel.
    assert sim.erwartete_wh_bis(von, bis) == pytest.approx(3375)


def test_factory_leere_config_nur_sungrow_stub():
    """Ohne Verbindungsdaten werden keine echten Adapter gebaut — nur der Sungrow-Stub."""
    adapters = build_adapters({})
    assert set(adapters) == {"sungrow"}
    assert isinstance(adapters["sungrow"], SungrowStub)


def test_factory_goe_wird_gebaut():
    adapters = build_adapters({"goe_host": "192.168.178.50"})
    assert "goe" in adapters and adapters["goe"].host == "192.168.178.50"


# --- Vaillant: Zugangssuche zur HA-API (v0.6.2) --------------------------------
# Welcher Weg zu Home Assistant führt, hängt vom Netzmodus des Add-ons ab
# (host_network hat keine Docker-DNS). Deshalb wird gesucht statt geraten.


def _adapter_mit_antworten(antworten: dict):
    """Vaillant-Adapter, dessen Erreichbarkeitsprobe aus einer Tabelle antwortet.

    Wert = HTTP-Status; eine Exception-Klasse steht für „Adresse gibt es hier nicht".
    """
    adapter = VaillantAdapter(token="tok")
    async def erreichbar(basis: str) -> int:
        antwort = antworten.get(basis, OSError)
        if isinstance(antwort, type) and issubclass(antwort, Exception):
            raise antwort("nicht erreichbar")
        return antwort
    adapter._erreichbar = erreichbar
    return adapter


def test_vaillant_nimmt_den_ersten_weg_der_antwortet():
    # Supervisor-DNS scheitert (host_network), der Proxy per IP antwortet
    adapter = _adapter_mit_antworten({HA_KANDIDATEN[1]: 200})
    assert asyncio.run(adapter._basis()) == HA_KANDIDATEN[1]
    assert adapter.letzter_fehler is None


def test_vaillant_ueberspringt_abgelehnte_wege():
    """401 heißt „Weg richtig, Token abgelehnt" — dann zählt der nächste Kandidat."""
    adapter = _adapter_mit_antworten({HA_KANDIDATEN[1]: 401, HA_KANDIDATEN[2]: 200})
    assert asyncio.run(adapter._basis()) == HA_KANDIDATEN[2]


def test_vaillant_meldet_alle_versuchten_wege_im_klartext():
    """Kein Weg da → der Fehler nennt jeden Versuch, sonst ist er nicht suchbar."""
    adapter = _adapter_mit_antworten({HA_KANDIDATEN[1]: 401})
    with pytest.raises(ConnectionError) as fehler:
        asyncio.run(adapter._basis())
    text = str(fehler.value)
    assert "HTTP 401" in text
    assert all(k in text for k in HA_KANDIDATEN)
    # Backoff: der nächste Tick sucht nicht erneut, sondern meldet denselben Grund
    assert adapter._suche_bis is not None
    with pytest.raises(ConnectionError):
        asyncio.run(adapter._basis())


def test_vaillant_explizite_basis_url_wird_nicht_gesucht():
    """Mit gesetzter ha_base_url (Entwicklung am PC) wird nichts durchprobiert."""
    adapter = VaillantAdapter(base_url="http://192.168.178.150:8123/api/", token="tok")
    assert asyncio.run(adapter._basis()) == "http://192.168.178.150:8123/api"


def test_vaillant_token_herkunft_nennt_quelle_ohne_geheimnis(monkeypatch):
    """Die Diagnose muss sagen, WOHER der Token kommt — aber nie, wie er lautet."""
    monkeypatch.delenv("SUPERVISOR_TOKEN", raising=False)
    monkeypatch.setenv("HASSIO_TOKEN", "alter-name-123")
    adapter = VaillantAdapter()
    assert adapter.token == "alter-name-123"          # alter Name wird noch akzeptiert
    herkunft = adapter.token_herkunft()
    assert "HASSIO_TOKEN" in herkunft and "alter-name-123" not in herkunft

    monkeypatch.delenv("HASSIO_TOKEN")
    leer = VaillantAdapter()
    assert leer.token == "" and "kein Token" in leer.token_herkunft()


# --- Škoda: myskoda hat das SoC-Feld umbenannt (v0.6.2) -------------------------


class _Batterie:
    def __init__(self, **felder):
        for name, wert in felder.items():
            setattr(self, name, wert)


def test_skoda_liest_soc_unter_beiden_feldnamen():
    """Neuer und alter (vertippter) myskoda-Feldname — beide müssen gehen."""
    assert SkodaAdapter._soc(_Batterie(state_of_charge_in_percent=63)) == 63.0
    assert SkodaAdapter._soc(_Batterie(state_of_charged_in_percent=41)) == 41.0


def test_skoda_unbekanntes_soc_feld_wird_als_ausfall_gemeldet():
    """Kein bekanntes Feld → E3 (Betrieb unverändert), aber mit Klartext-Grund.

    Bis v0.6.1 flog hier eine AttributeError, die die Regelschleife stumm
    geschluckt hat — deshalb war `soc_fahrzeug` seit dem Go-live immer null.
    """
    with pytest.raises(ConnectionError) as fehler:
        SkodaAdapter._soc(_Batterie(irgendwas=1))
    assert "keinen SoC" in str(fehler.value)


# --- Vaillant: ausgefallene Sensoren sind keine gültigen Werte (Issue #15) -----
class _LeseAdapter(VaillantAdapter):
    """Adapter, dessen Entity-Abfrage aus einer Tabelle antwortet."""

    def __init__(self, werte: dict):
        super().__init__(base_url="http://ha:8123/api", token="tok")
        self._werte = werte

    async def _basis(self) -> str:
        return "http://ha:8123/api"

    async def _state(self, entity_id: str):
        wert = self._werte[entity_id]
        if isinstance(wert, Exception):
            raise wert
        return wert


def _alle_gut() -> dict:
    """Ein vollständiges Messbild: Zahlen für numerische, Text für den Rest."""
    return {eid: ("42.0" if numerisch else "Auto") for eid, numerisch in SENSOREN.values()}


def test_vaillant_meldet_unavailable_als_ausgefallen():
    """`unavailable` wurde bis v0.16 still zu None — der Status blieb „in Ordnung"."""
    werte = _alle_gut()
    werte["sensor.home_domestic_hot_water_0_setpoint"] = "unavailable"
    adapter = _LeseAdapter(werte)
    daten = asyncio.run(adapter.read())
    assert daten["ww_soll_c"] is None
    assert "1 von" in adapter.letzter_fehler
    assert "domestic_hot_water_0_setpoint" in adapter.letzter_fehler


def test_vaillant_meldet_verschwundene_entity_als_ausgefallen():
    """404 → `_state` liefert None. Auch das ist ein Ausfall, kein Messwert."""
    werte = _alle_gut()
    werte["sensor.home_domestic_hot_water_0_setpoint"] = None
    adapter = _LeseAdapter(werte)
    daten = asyncio.run(adapter.read())
    assert daten["ww_soll_c"] is None
    assert "1 von" in adapter.letzter_fehler


def test_vaillant_leere_sonderfunktion_bleibt_ein_gueltiger_wert():
    """`none` ist bei der Warmwasser-Sonderfunktion der Normalbetrieb."""
    werte = _alle_gut()
    werte["sensor.home_domestic_hot_water_0_current_special_function"] = "none"
    adapter = _LeseAdapter(werte)
    daten = asyncio.run(adapter.read())
    assert daten["ww_sonderfunktion"] is None
    assert adapter.letzter_fehler is None


def test_vaillant_faellt_ins_failsafe_wenn_nichts_lesbar_ist():
    """Integration komplett weg → E7 in der Regelschleife, keine Regelung auf None."""
    adapter = _LeseAdapter({eid: "unavailable" for eid, _ in SENSOREN.values()})
    try:
        asyncio.run(adapter.read())
    except ConnectionError as exc:
        assert "nicht lesbar" in str(exc)
    else:
        raise AssertionError("read() haette ConnectionError werfen muessen")


# --- Škoda: gescheiterter Verbindungsaufbau muss neu versucht werden (Issue #18) --


class _Session:
    def __init__(self):
        self.geschlossen = False

    async def close(self):
        self.geschlossen = True


class _Client:
    """myskoda-Ersatz: die ersten `vin_fehler` VIN-Abfragen scheitern."""

    def __init__(self, vins, vin_fehler=0):
        self.vins = vins
        self.vin_fehler = vin_fehler

    async def connect(self, user, password):
        pass

    async def list_vehicle_vins(self):
        if self.vin_fehler:
            self.vin_fehler -= 1
            raise ConnectionError("Cloud-Störung")
        return self.vins


def _skoda_mit(client):
    aufbauten = []

    async def verbinde():
        session = _Session()
        aufbauten.append(session)
        return client, session

    return SkodaAdapter("u", "p", verbinde=verbinde), aufbauten


def test_skoda_vin_fehler_wird_beim_naechsten_tick_neu_versucht():
    """Bis v0.19.0 galt der Adapter nach einer gescheiterten VIN-Abfrage als
    fertig, fragte fortan `charging/None` ab und kam erst mit einem Neustart
    zurück (Ausfall vom 30.08.2026)."""
    adapter, aufbauten = _skoda_mit(_Client(["TMBVIN1"], vin_fehler=1))

    with pytest.raises(ConnectionError):
        asyncio.run(adapter._ensure())
    assert adapter._client is None and adapter._vin is None
    assert aufbauten[0].geschlossen

    asyncio.run(adapter._ensure())  # nächster Tick: vollständiger Neuaufbau
    assert len(aufbauten) == 2
    assert adapter._client is not None and adapter._vin == "TMBVIN1"
    assert not aufbauten[1].geschlossen


def test_skoda_konto_ohne_fahrzeug_klartext():
    adapter, aufbauten = _skoda_mit(_Client([]))
    with pytest.raises(ConnectionError) as fehler:
        asyncio.run(adapter._ensure())
    assert "keine VIN" in str(fehler.value)
    assert adapter._client is None and aufbauten[0].geschlossen


def test_skoda_abbruch_durch_zeitgrenze_raeumt_auf():
    """Die Regelschleife bricht hängende Zugriffe per Zeitgrenze ab (v0.18.1).
    Auch dann darf kein halb aufgebauter Client stehen bleiben."""

    class _Haengt(_Client):
        async def connect(self, user, password):
            await asyncio.sleep(10)

    adapter, aufbauten = _skoda_mit(_Haengt(["TMBVIN1"]))

    async def mit_zeitgrenze():
        await asyncio.wait_for(adapter._ensure(), timeout=0.01)

    with pytest.raises(asyncio.TimeoutError):
        asyncio.run(mit_zeitgrenze())
    assert adapter._client is None and aufbauten[0].geschlossen


def test_skoda_fester_vin_ohne_abfrage():
    adapter, _ = _skoda_mit(_Client([], vin_fehler=5))
    adapter._vin = "TMBFEST"
    asyncio.run(adapter._ensure())
    assert adapter._vin == "TMBFEST" and adapter._client is not None
