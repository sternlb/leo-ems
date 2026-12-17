"""Adapter-Simulatoren + Factory (Fail-Safe-Verhalten, Sungrow-Stub)."""

import asyncio
from datetime import datetime, timedelta

import pytest

from leo_ems.devices.factory import build_adapters
from leo_ems.devices.forecast import ForecastSimulator
from leo_ems.devices.skoda import SOC_ENTITY, SkodaAdapter, SkodaSimulator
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


# --- Škoda über die HA-Integration (v0.23.0, docs/skoda-umstellung.md) ---------
# Die alte myskoda-Anbindung ist seit Dezember 2026 tot. Das EMS liest jetzt die
# Entity der HA-Integration „Škoda" — die Tests halten fest, dass ein Ausfall nie
# als Messwert durchgeht (E3) und dass das EMS HA nicht bei jedem Tick fragt.


class _SkodaHA(SkodaAdapter):
    """Škoda-Adapter, dessen HA-Abfrage aus einer Liste von Antworten kommt."""

    def __init__(self, *antworten, **kw):
        super().__init__(base_url="http://ha:8123/api", token="tok", **kw)
        self._antworten = list(antworten)
        self.abfragen = 0

    async def _entity(self, entity_id: str):
        assert entity_id == self.soc_entity
        self.abfragen += 1
        antwort = self._antworten.pop(0) if len(self._antworten) > 1 else self._antworten[0]
        if isinstance(antwort, Exception):
            raise antwort
        return antwort


def _soc_entity(state="75", last_updated="2026-12-17T21:56:10.406494+01:00"):
    return {"entity_id": SOC_ENTITY, "state": state, "last_updated": last_updated}


def test_skoda_liest_soc_aus_der_ha_entity():
    adapter = _SkodaHA(_soc_entity("75"))
    daten = asyncio.run(adapter.read())
    assert daten["soc_pct"] == 75.0
    assert adapter.letzter_fehler is None


def test_skoda_stand_ist_der_zeitpunkt_der_daten_nicht_der_abfrage():
    """Ein parkendes Auto meldet stundenlang denselben Wert. `last_update` muss
    sagen, wie alt er ist — sonst sieht ein alter Cloud-Wert frisch aus (§4.4)."""
    adapter = _SkodaHA(_soc_entity("75", "2026-12-17T08:00:00+00:00"))
    asyncio.run(adapter.read())
    erwartet = datetime.fromisoformat("2026-12-17T08:00:00+00:00").astimezone().replace(tzinfo=None)
    assert adapter.last_update == erwartet
    assert datetime.now() - adapter.last_update > timedelta(minutes=1)


@pytest.mark.parametrize("state", ["unavailable", "unknown", "Unavailable"])
def test_skoda_ausgefallene_integration_ist_kein_messwert(state):
    """API-Key abgelaufen, Ratenlimit, Auto offline: nie als 0 % weiterreichen —
    die Garantieladung würde mit leerem Akku rechnen und aus dem Netz laden."""
    with pytest.raises(ConnectionError) as fehler:
        asyncio.run(_SkodaHA(_soc_entity(state)).read())
    assert "keinen SoC" in str(fehler.value)


@pytest.mark.parametrize("state", ["abc", "-5", "120"])
def test_skoda_unplausibler_soc_ist_ein_ausfall(state):
    with pytest.raises(ConnectionError) as fehler:
        asyncio.run(_SkodaHA(_soc_entity(state)).read())
    assert "unplausibel" in str(fehler.value)


def test_skoda_unbekannte_entity_nennt_die_option():
    """404 = Integration entfernt oder Entity umbenannt. Der Klartext muss sagen,
    wo man das korrigiert."""
    with pytest.raises(ConnectionError) as fehler:
        asyncio.run(_SkodaHA(None).read())
    assert SOC_ENTITY in str(fehler.value) and "skoda_soc_entity" in str(fehler.value)


def test_skoda_fragt_ha_hoechstens_einmal_pro_takt():
    """Die Regelschleife tickt alle 10 s; HA bekommt den Wert nur alle 5 min aus
    der Cloud. Zwischen zwei Abfragen liefert der Cache."""
    adapter = _SkodaHA(_soc_entity("75"), poll_s=60)
    asyncio.run(adapter.read())
    asyncio.run(adapter.read())
    assert adapter.abfragen == 1

    adapter._gelesen -= timedelta(seconds=61)
    asyncio.run(adapter.read())
    assert adapter.abfragen == 2


def test_skoda_nach_ausfall_wird_beim_naechsten_tick_neu_gefragt():
    """Ein Fehler darf nicht im Cache hängen bleiben."""
    adapter = _SkodaHA(_soc_entity("unavailable"), _soc_entity("68"))
    with pytest.raises(ConnectionError):
        asyncio.run(adapter.read())
    assert asyncio.run(adapter.read())["soc_pct"] == 68.0


def test_factory_skoda_aus_der_soc_entity():
    adapters = build_adapters({"skoda_soc_entity": "sensor.auto_soc", "ha_token": "tok"})
    assert isinstance(adapters["skoda"], SkodaAdapter)
    assert adapters["skoda"].soc_entity == "sensor.auto_soc"


def test_factory_alte_myskoda_optionen_bauen_keinen_adapter():
    """Nach dem Update stehen skoda_user/skoda_password noch in den Optionen.
    Sie dürfen nichts mehr bewirken — vor allem keinen Login-Versuch."""
    adapters = build_adapters({"skoda_user": "leo", "skoda_password": "geheim"})
    assert "skoda" not in adapters
