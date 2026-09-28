"""PV-Prognose in Planung und Dashboard (REQ-041, Issue #8/#20, Fail-Safe E4)."""

import asyncio
from datetime import datetime, time, timedelta

import pytest

from leo_ems.config import RegelConfig
from leo_ems.core.loop import ControlLoop
from leo_ems.devices.e3dc import E3dcSimulator
from leo_ems.devices.forecast import ForecastSimulator
from leo_ems.devices.goe import GoeSimulator
from leo_ems.devices.skoda import SkodaSimulator
from leo_ems.planner.prognose import energie_wh, zusammenfassung
from leo_ems.planner.rules import ChargingRule, plane_bis
from leo_ems.safety import SafetyGuard
from leo_ems.store import Store

CFG = RegelConfig()
MITTWOCH = datetime(2026, 7, 15)


def kurve(tag: datetime, von_h: int, bis_h: int, w: float) -> dict[str, float]:
    """Rechteckige Tageskurve: Nullpunkte an den Rändern, dazwischen konstant `w`."""
    punkte = {tag.replace(hour=von_h).isoformat(): 0.0, tag.replace(hour=bis_h).isoformat(): 0.0}
    for h in range(von_h + 1, bis_h):
        punkte[tag.replace(hour=h).isoformat()] = w
    return punkte


# --- Energie aus der Wattkurve ------------------------------------------------


def test_energie_konstante_leistung():
    watts = kurve(MITTWOCH, 7, 19, 4000)
    assert energie_wh(watts, MITTWOCH.replace(hour=10), MITTWOCH.replace(hour=12)) == pytest.approx(8000)


def test_energie_ausserhalb_der_kurve_ist_null():
    watts = kurve(MITTWOCH, 7, 19, 4000)
    assert energie_wh(watts, MITTWOCH.replace(hour=20), MITTWOCH.replace(hour=23)) == 0
    assert energie_wh({}, MITTWOCH, MITTWOCH.replace(hour=12)) == 0


def test_grundlast_wird_je_zeitpunkt_abgezogen():
    """300 W Erzeugung bei 600 W Grundlast liefern nichts — nicht „−300 W"."""
    watts = kurve(MITTWOCH, 7, 19, 300)
    assert energie_wh(watts, MITTWOCH.replace(hour=9), MITTWOCH.replace(hour=11), grundlast_w=600) == 0
    watts = kurve(MITTWOCH, 7, 19, 4600)
    assert energie_wh(watts, MITTWOCH.replace(hour=9), MITTWOCH.replace(hour=11),
                      grundlast_w=600, faktor=0.5) == pytest.approx(4000)


# --- Garantieladung mit Prognose (Spec §4.3 Punkt 1) ----------------------------


def pv(watts, cfg=CFG):
    return lambda von, bis: energie_wh(watts, von, bis, cfg.prognose_grundlast_w, cfg.prognose_faktor)


def test_ohne_prognose_bleibt_die_rechnung_von_v019():
    abfahrt = MITTWOCH.replace(hour=14)
    ohne = plane_bis(abfahrt, 50, 30, CFG)
    mit_leerer = plane_bis(abfahrt, 50, 30, CFG, now=MITTWOCH.replace(hour=6), pv_wh=pv({}))
    assert ohne.t_start == mit_leerer.t_start
    assert mit_leerer.pv_kwh == 0


def test_sonne_vor_der_abfahrt_schiebt_den_netzstart():
    """Abfahrt 14:00, 30 → 50 % (17,1 kWh). Ohne Prognose Start 12:11.

    Mit 4,6 kW Prognose ab 08:00 bleiben nach Grundlast (600 W) und Faktor 0,5
    rund 2 kW fürs Auto (plus die Morgenrampe). Bis 13:10 sind das gut 11 kWh,
    den Rest schafft die Wallbox mit 11 kW bis 13:45 (Abfahrt − 15 min Puffer).
    """
    now = MITTWOCH.replace(hour=6)
    abfahrt = MITTWOCH.replace(hour=14)
    watts = kurve(MITTWOCH, 7, 20, 4600)

    ohne = plane_bis(abfahrt, 50, 30, CFG)
    mit = plane_bis(abfahrt, 50, 30, CFG, now=now, pv_wh=pv(watts))

    assert ohne.t_start.strftime("%H:%M") == "12:11"
    assert mit.t_start > ohne.t_start
    assert mit.t_start.strftime("%H:%M") == "13:10"
    assert mit.pv_kwh == pytest.approx(11.2, abs=0.2)
    # Die Zusage bleibt erreichbar: PV bis zum Start + Volllast bis zum Puffer
    netz_kwh = (abfahrt - timedelta(minutes=15) - mit.t_start).total_seconds() / 3600 * 11
    assert mit.pv_kwh + netz_kwh >= mit.e_fehlt_kwh


def test_nachts_hilft_die_prognose_nicht():
    """Abfahrt 07:30 am Morgen: davor kommt keine nennenswerte Sonne — Start unverändert."""
    now = MITTWOCH.replace(hour=22)
    abfahrt = (MITTWOCH + timedelta(days=1)).replace(hour=7, minute=30)
    watts = kurve(MITTWOCH + timedelta(days=1), 7, 20, 4600)
    ohne = plane_bis(abfahrt, 50, 30, CFG)
    mit = plane_bis(abfahrt, 50, 30, CFG, now=now, pv_wh=pv(watts))
    assert mit.t_start == ohne.t_start


def test_ueberfaelliger_start_wird_nicht_geschoben():
    """Läuft die Garantie schon, zählt nur noch das Ziel — nicht die Sonne."""
    abfahrt = MITTWOCH.replace(hour=14)
    now = MITTWOCH.replace(hour=13)
    watts = kurve(MITTWOCH, 7, 20, 9000)
    ohne = plane_bis(abfahrt, 50, 30, CFG)
    mit = plane_bis(abfahrt, 50, 30, CFG, now=now, pv_wh=pv(watts))
    assert mit.t_start == ohne.t_start <= now


# --- Regelschleife -------------------------------------------------------------


def build(tmp_path, forecast, store=None, **cfg_kw):
    cfg = RegelConfig(read_only=False, **cfg_kw)
    store = store or Store(tmp_path / "test.db")
    e3dc = E3dcSimulator(p_netz_w=0, p_batterie_w=0, soc_pct=60)
    adapters = {"e3dc": e3dc, "goe": GoeSimulator(connected=True, power_w=0),
                "skoda": SkodaSimulator(soc_pct=30)}
    if forecast is not None:
        adapters["forecast"] = forecast
    loop = ControlLoop(cfg, SafetyGuard(cfg), store, adapters)
    # Mittwoch 14:00, 50 % — eine Abfahrt, vor der die Sonne etwas bringt
    store.add_rule(ChargingRule(weekdays=frozenset({2}), departure=time(14, 0), soc_min_pct=50))
    return loop, store


def prognose_sim():
    return ForecastSimulator(anlagen={
        "haus": kurve(MITTWOCH, 7, 20, 3000),
        "garage": kurve(MITTWOCH, 7, 20, 1600),
    })


def test_loop_plant_mit_prognose(tmp_path):
    loop, _ = build(tmp_path, prognose_sim())
    asyncio.run(loop.tick(MITTWOCH.replace(hour=6)))
    plan = loop.status()["ladeplan"]
    assert plan["start"] == "2026-07-15T13:10"
    assert plan["pv_kwh"] > 0


def test_loop_ohne_pv_modus_schiebt_nicht(tmp_path):
    """Im Modus „Aus" lädt das Auto keine Sonne — die Garantie muss ohne sie planen."""
    loop, _ = build(tmp_path, prognose_sim())
    loop.mode = "Aus"
    asyncio.run(loop.tick(MITTWOCH.replace(hour=6)))
    assert loop.status()["ladeplan"]["start"] == "2026-07-15T12:11"


def test_loop_prognose_abschaltbar(tmp_path):
    loop, _ = build(tmp_path, prognose_sim(), prognose_aktiv=False)
    asyncio.run(loop.tick(MITTWOCH.replace(hour=6)))
    assert loop.status()["ladeplan"]["start"] == "2026-07-15T12:11"


def test_loop_e4_letzte_prognose_ueberlebt_neustart_und_ausfall(tmp_path):
    """Spec §6/§7 E4: Forecast.Solar weg → mit der gespeicherten Prognose weiter."""
    loop, store = build(tmp_path, prognose_sim())
    asyncio.run(loop.tick(MITTWOCH.replace(hour=6)))

    ausgefallen = prognose_sim()
    ausgefallen.available = False
    neu = ControlLoop(loop.cfg, SafetyGuard(loop.cfg), store,
                      {**loop.adapters, "forecast": ausgefallen})
    asyncio.run(neu.tick(MITTWOCH.replace(hour=6, minute=1)))

    status = neu.status()
    assert status["ladeplan"]["start"] == "2026-07-15T13:10"
    assert status["prognose"]["gesamt"]["heute_kwh"] > 0
    assert not status["geraete"]["forecast"]["ok"]


def test_dashboard_prognose_je_anlage(tmp_path):
    """Issue #20: Prognose getrennt für Haus- und Garagenanlage."""
    loop, _ = build(tmp_path, prognose_sim())
    asyncio.run(loop.tick(MITTWOCH.replace(hour=12)))
    p = loop.status()["prognose"]
    # 08–19 Uhr volle Leistung (11 h) + zwei Rampen à einer halben Stunde = 12 h
    assert p["anlagen"]["haus"]["heute_kwh"] == pytest.approx(36.0)
    assert p["anlagen"]["garage"]["heute_kwh"] == pytest.approx(19.2)
    assert p["gesamt"]["heute_kwh"] == pytest.approx(55.2)
    assert p["anlagen"]["haus"]["rest_heute_kwh"] == pytest.approx(22.5)
    assert p["anlagen"]["garage"]["spitze_heute_w"] == 1600
    assert p["anlagen"]["haus"]["morgen_kwh"] == 0


def test_zusammenfassung_ohne_prognose():
    assert zusammenfassung(None, MITTWOCH) is None
    assert zusammenfassung({"watts": {}}, MITTWOCH) is None


def test_keine_interpolation_ueber_die_nacht():
    """Letzter Punkt heute ≠ 0, erster morgen ≠ 0 — dazwischen ist trotzdem Nacht."""
    watts = {MITTWOCH.replace(hour=19).isoformat(): 500.0,
             (MITTWOCH + timedelta(days=1)).replace(hour=7).isoformat(): 500.0}
    assert energie_wh(watts, MITTWOCH.replace(hour=21), MITTWOCH.replace(hour=23)) == 0
