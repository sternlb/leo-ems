"""Ladeplan der Hausbatterie aus der PV-Prognose (Issue #21, REQ-022).

Drei Zusagen werden hier belegt:

1. Die Batterie ist mit einer konstanten Mindest-Ladeleistung eine Stunde vor
   dem Fall der Prognose unter 1 kW voll — und diese Leistung ist aus der
   Prognose gedeckt, nicht aus dem Netz.
2. Reicht die Prognose nicht, hält das Tor den ganzen Überschuss zurück.
3. Das Tor wirkt nur auf Verbraucher unter ihm. Auf seiner Vorgabe-Stelle ganz
   unten ändert es nichts.
"""

import asyncio
from datetime import datetime, timedelta

import pytest

from leo_ems.config import RegelConfig
from leo_ems.core.loop import ControlLoop
from leo_ems.devices.e3dc import E3dcSimulator
from leo_ems.devices.forecast import ForecastSimulator
from leo_ems.devices.goe import GoeSimulator
from leo_ems.devices.skoda import SkodaSimulator
from leo_ems.planner.batt_plan import ALLES, plane_batterieladung, zielzeit
from leo_ems.planner.prioritaet import STANDARD, normalisiere, unter_plan
from leo_ems.planner.prognose import leistung_w, punkte_aus
from leo_ems.planner.surplus import berechne_ueberschuss
from leo_ems.safety import SafetyGuard
from leo_ems.store import Store

CFG = RegelConfig()
TAG = datetime(2026, 7, 15)


def kurve(von_h: int, bis_h: int, w: float) -> dict[str, float]:
    """Rechteckige Tageskurve: Nullpunkte an den Rändern, dazwischen konstant `w`."""
    punkte = {TAG.replace(hour=von_h).isoformat(): 0.0, TAG.replace(hour=bis_h).isoformat(): 0.0}
    for h in range(von_h + 1, bis_h):
        punkte[TAG.replace(hour=h).isoformat()] = w
    return punkte


def um(h: int, m: int = 0) -> datetime:
    return TAG.replace(hour=h, minute=m)


SONNIG = punkte_aus(kurve(7, 19, 4600))   # nach 600 W Grundlast bleiben 4 kW


# --- Zielzeit -------------------------------------------------------------------


def test_zielzeit_eine_stunde_vor_dem_fall_unter_1_kw():
    """18:00 → 19:00 fällt die Kurve von 4,6 kW auf 0; unter 1 kW ab ~18:47.
    Gerechnet wird im 5-min-Raster: letzter Punkt darüber 18:45, also 18:50 − 1 h."""
    assert zielzeit(SONNIG, um(9), 1000, timedelta(hours=1)) == um(17, 50)


def test_wolkendelle_am_mittag_ist_kein_abend():
    """Gesucht wird der letzte Zeitpunkt über der Schwelle, nicht der erste darunter."""
    watts = kurve(7, 19, 4600)
    watts[um(12).isoformat()] = 500.0
    assert zielzeit(punkte_aus(watts), um(9), 1000, timedelta(hours=1)) == um(17, 50)


# --- Rate -----------------------------------------------------------------------


def test_konstante_rate_fuellt_die_batterie_bis_zur_zielzeit():
    """SoC 50 % = 6 kWh fehlen. 10:00 → 17:50 sind 7 h 50 min bei 4 kW verfügbar:
    6000 Wh / 7,83 h ≈ 766 W."""
    plan = plane_batterieladung(SONNIG, um(10), 50, CFG)
    assert plan.ziel == um(17, 50)
    assert plan.e_fehlt_wh == pytest.approx(6000)
    assert plan.vorbehalt_w == pytest.approx(766, abs=15)
    assert not plan.alles


def test_rate_ist_aus_der_prognose_gedeckt():
    """Kein Netzbezug für den Plan: Wo die Sonne morgens noch schwach ist, zählt
    nur, was sie hergibt — die Rate liegt deshalb über dem flachen Mittel, und
    Σ min(Rate, verfügbar) trifft genau die fehlende Energie."""
    # Dreieck: 06:00 nichts, 13:00 Spitze 6 kW, 20:00 wieder nichts
    punkte = punkte_aus({um(h).isoformat(): 6000.0 * (1 - abs(h - 13) / 7)
                         for h in range(6, 21)})
    jetzt = um(6)
    plan = plane_batterieladung(punkte, jetzt, 20, CFG)
    flach = plan.e_fehlt_wh / ((plan.ziel - jetzt).total_seconds() / 3600)
    assert plan.vorbehalt_w > flach

    geladen, t, schritt = 0.0, jetzt, timedelta(minutes=1)
    while t < plan.ziel:
        verfuegbar = max(0.0, leistung_w(punkte, t + schritt / 2) - CFG.prognose_grundlast_w)
        geladen += min(plan.vorbehalt_w, verfuegbar) / 60
        t += schritt
    assert geladen == pytest.approx(plan.e_fehlt_wh, rel=0.02)


def test_rate_wird_rollierend_nachgefuehrt():
    """Hängt die Batterie hinter dem Plan, steigt die Rate; ist sie voraus, sinkt sie."""
    frueh = plane_batterieladung(SONNIG, um(10), 50, CFG).vorbehalt_w
    assert plane_batterieladung(SONNIG, um(14), 50, CFG).vorbehalt_w > frueh
    assert plane_batterieladung(SONNIG, um(14), 90, CFG).vorbehalt_w < frueh


def test_prognose_reicht_nicht_alles_fuer_die_batterie():
    """1,2 kW Prognose lassen nach der Grundlast 600 W — bei 10 kWh Bedarf zu wenig."""
    plan = plane_batterieladung(punkte_aus(kurve(7, 19, 1200)), um(12), 10, CFG)
    assert plan.alles and plan.vorbehalt_w == ALLES
    assert "reicht nicht" in plan.grund


def test_prognose_ohne_1_kw_alles_fuer_die_batterie():
    plan = plane_batterieladung(punkte_aus(kurve(7, 19, 800)), um(10), 50, CFG)
    assert plan.alles and plan.ziel is None


def test_nach_der_zielzeit_alles_fuer_die_batterie():
    plan = plane_batterieladung(SONNIG, um(18), 80, CFG)
    assert plan.alles and "vorbei" in plan.grund


def test_volle_batterie_haelt_nichts_zurueck():
    plan = plane_batterieladung(SONNIG, um(10), 100, CFG)
    assert plan.vorbehalt_w == 0 and not plan.alles


def test_ohne_prognose_kein_plan():
    """Fail-Safe E4: Ohne Prognose wirkt das Tor nicht."""
    assert plane_batterieladung([], um(10), 50, CFG) is None


def test_schwelle_und_vorlauf_sind_einstellbar():
    cfg = RegelConfig(batt_plan_pv_schwelle_w=3000, batt_plan_vorlauf_min=120)
    # 3 kW unterschreitet die Kurve ab ~18:21 → letzter Rasterpunkt 18:20, Ziel 16:25
    assert plane_batterieladung(SONNIG, um(10), 50, cfg).ziel == um(16, 25)


# --- Überschussformel -----------------------------------------------------------


def _budget(p_batt, vorbehalt, p_netz=0.0, p_lade=0.0, soc=50):
    return berechne_ueberschuss(p_lade, p_netz, p_batt, soc, CFG, batt_vorbehalt_w=vorbehalt)


def test_vorbehalt_gibt_nur_den_ueberschuss_ueber_der_rate_frei():
    """Batterie lädt 3 kW, Plan sagt 800 W: 2,2 kW (− 100 W Rest) für das Auto."""
    assert _budget(3000, 800) == pytest.approx(2100)


def test_vorbehalt_holt_der_batterie_ihre_rate_zurueck():
    """Das Auto zieht 4 kW, die Batterie bekommt nur 300 W statt 1 kW. Das Budget
    sinkt um die 700 W Differenz, damit die E3DC sie wieder in die Batterie legt."""
    assert _budget(300, 1000, p_lade=4000) == pytest.approx(4000 - 100 - 700)


def test_einspeisung_hebt_den_vorbehalt_auf():
    """Kann die Batterie nicht mehr aufnehmen, fließt der Rest hinaus — und die
    Einspeisung steht im Budget. Reihenfolge, nicht Verbot."""
    assert _budget(300, 1000, p_lade=4000, p_netz=-700) == pytest.approx(4000 - 100)


def test_alles_wirkt_wie_batterie_voll():
    assert _budget(3000, ALLES) == pytest.approx(-100)
    assert _budget(3000, ALLES) == berechne_ueberschuss(0, 0, 3000, 50, CFG, tor_soc_pct=100)


def test_ohne_vorbehalt_unveraendert():
    assert _budget(3000, None) == berechne_ueberschuss(0, 0, 3000, 50, CFG)
    assert _budget(3000, 0.0) == berechne_ueberschuss(0, 0, 3000, 50, CFG)


# --- Prioritätenliste -----------------------------------------------------------


def test_plan_tor_steht_in_der_vorgabe_unten_und_wirkt_nicht():
    assert STANDARD[-1] == "batterie_plan"
    assert unter_plan(list(STANDARD)) == frozenset()


def test_plan_tor_gilt_nur_fuer_verbraucher_darunter():
    liste = ["batterie_vorrang", "wallbox", "batterie_plan", "warmwasser", "batterie_voll"]
    assert unter_plan(liste) == {"warmwasser"}


def test_alte_liste_behaelt_ihre_reihenfolge():
    """Eine Konfiguration von v0.21 kennt das Plan-Tor nicht. Leos Reihenfolge
    bleibt, das neue Tor kommt unten dazu, wo es nichts bewirkt."""
    alt = ["batterie_vorrang", "warmwasser", "wallbox", "batterie_voll"]
    assert normalisiere(alt) == alt + ["batterie_plan"]


# --- Regelschleife --------------------------------------------------------------


def _loop(tmp_path, prioritaet, watts):
    cfg = RegelConfig(read_only=False)
    cfg.prioritaet = prioritaet
    # Batterie lädt 3 kW bei 50 %, nichts fließt am Netzpunkt, Auto angesteckt
    e3dc = E3dcSimulator(p_netz_w=0, p_batterie_w=3000, soc_pct=50)
    return ControlLoop(cfg, SafetyGuard(cfg), Store(tmp_path / "plan.db"), {
        "e3dc": e3dc, "goe": GoeSimulator(connected=True, power_w=0),
        "skoda": SkodaSimulator(soc_pct=40),
        "forecast": ForecastSimulator(watts=watts),
    })


PLAN_OBEN = ["batterie_vorrang", "batterie_plan", "wallbox", "warmwasser", "batterie_voll"]


def test_loop_vorgabe_aendert_nichts(tmp_path):
    """Plan-Tor unten: Das Auto sieht die vollen 3 kW Batterieladung wie bisher."""
    loop = _loop(tmp_path, list(STANDARD), kurve(7, 19, 4600))
    asyncio.run(loop.tick(um(10)))
    st = loop.status()
    assert st["verteilbar_w"] == 2900
    assert st["batterieplan"]["gilt_fuer"] == []
    assert st["batterieplan"]["vorbehalt_w"] == pytest.approx(766, abs=15)


def test_loop_plan_oben_haelt_die_rate_zurueck(tmp_path):
    loop = _loop(tmp_path, PLAN_OBEN, kurve(7, 19, 4600))
    asyncio.run(loop.tick(um(10)))
    st = loop.status()
    assert st["verteilbar_w"] == pytest.approx(2900 - 766, abs=15)
    assert st["batterieplan"]["gilt_fuer"] == ["wallbox", "warmwasser"]
    assert st["batterieplan"]["ziel"] == "2026-07-15T17:50"


def test_loop_plan_oben_schwache_prognose_alles_fuer_die_batterie(tmp_path):
    loop = _loop(tmp_path, PLAN_OBEN, kurve(7, 19, 1200))
    asyncio.run(loop.tick(um(10)))
    st = loop.status()
    assert st["verteilbar_w"] == -100
    assert st["batterieplan"]["alles"] is True and st["batterieplan"]["vorbehalt_w"] is None


def test_loop_wallbox_ueber_dem_plan_bekommt_alles(tmp_path):
    """Wer über dem Tor steht, bekommt alles, was er braucht (Leo, 2026-10-05)."""
    liste = ["batterie_vorrang", "wallbox", "batterie_plan", "warmwasser", "batterie_voll"]
    loop = _loop(tmp_path, liste, kurve(7, 19, 4600))
    asyncio.run(loop.tick(um(10)))
    assert loop.status()["verteilbar_w"] == 2900
