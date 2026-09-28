"""Abnahmekriterien Spec §4.3 (REQ-003/004/070) — inkl. T3-Mehrfachregel-Szenario."""

from datetime import datetime, time

import pytest

from leo_ems.config import RegelConfig
from leo_ems.planner import ChargingRule, naechste_abfahrt, plane_garantieladung
from leo_ems.planner.rules import Zielauftrag, default_rule, entscheide_zielladung, ziel_zeitpunkt

CFG = RegelConfig()
MO_FR = frozenset(range(5))
SA = frozenset({5})

# Mittwoch, 2026-07-15
MITTWOCH_ABEND = datetime(2026, 7, 15, 22, 0)
FREITAG_ABEND = datetime(2026, 7, 17, 20, 0)


def test_akzeptanz_garantieladung_start():
    """Spec §4.3: SoC 30 %, Mo–Fr 07:30/50 % ⇒ Start spätestens 05:42 am Folgetag."""
    plan = plane_garantieladung([default_rule()], soc_ist_pct=30, now=MITTWOCH_ABEND, cfg=CFG)
    assert plan is not None
    assert plan.abfahrt == datetime(2026, 7, 16, 7, 30)
    assert plan.soc_min_pct == 50
    assert abs(plan.e_fehlt_kwh - 17.1) < 0.05                    # (50−30)% × 77 kWh / 0,9
    assert plan.t_start.strftime("%H:%M") == "05:41"              # 07:30 − 1:33 h − 15 min
    assert plan.t_start <= datetime(2026, 7, 16, 5, 42)


def test_akzeptanz_kein_bedarf():
    """Spec §4.3: SoC 55 % ⇒ keine Garantieladung nötig (t_start ≈ Abfahrt, garantie_aktiv False)."""
    plan = plane_garantieladung([default_rule()], soc_ist_pct=55, now=MITTWOCH_ABEND, cfg=CFG)
    assert plan.e_fehlt_kwh == 0
    assert not plan.garantie_aktiv(datetime(2026, 7, 16, 7, 0), soc_ist_pct=55)


def test_akzeptanz_t3_mehrere_regeln():
    """Spec §10/T3: Freitagabend, Regeln Mo–Fr 07:30/50 % + Sa 09:00/30 % ⇒ Planung auf Sa 09:00/30 %."""
    regeln = [
        ChargingRule(weekdays=MO_FR, departure=time(7, 30), soc_min_pct=50),
        ChargingRule(weekdays=SA, departure=time(9, 0), soc_min_pct=30),
    ]
    abfahrt, soc = naechste_abfahrt(regeln, FREITAG_ABEND)
    assert abfahrt == datetime(2026, 7, 18, 9, 0)   # Samstag
    assert soc == 30


def test_zeitgleiche_regeln_hoechster_soc_gewinnt():
    regeln = [
        ChargingRule(weekdays=MO_FR, departure=time(7, 30), soc_min_pct=50),
        ChargingRule(weekdays=MO_FR, departure=time(7, 30), soc_min_pct=70),
    ]
    _, soc = naechste_abfahrt(regeln, MITTWOCH_ABEND)
    assert soc == 70


def test_deaktivierte_regel_zaehlt_nicht():
    """Spec §4.3: Regel per App deaktiviert ⇒ keine Garantieplanung mehr."""
    regel = ChargingRule(weekdays=MO_FR, departure=time(7, 30), soc_min_pct=50, active=False)
    assert naechste_abfahrt([regel], MITTWOCH_ABEND) is None
    assert plane_garantieladung([regel], 30, MITTWOCH_ABEND, CFG) is None


def test_garantieladung_wird_auf_das_ladelimit_gedeckelt():
    """Issue #9: Die Garantieladung übersteuert laut Festlegung 5 alles — damit
    war sie auch der Weg, auf dem eine Regel mit hohem Mindest-SoC das Auto per
    Netzstrom über die Schutzgrenze zieht. Gedeckelt wird schon in der Planung,
    damit E_fehlt und t_start gegen den erreichbaren Wert rechnen."""
    regel = ChargingRule(weekdays=MO_FR, departure=time(7, 30), soc_min_pct=95)
    plan = plane_garantieladung([regel], soc_ist_pct=30, now=MITTWOCH_ABEND, cfg=CFG)
    assert plan.soc_min_pct == 80                                  # hard_limit_ev_max_soc
    assert abs(plan.e_fehlt_kwh - 42.8) < 0.05                     # (80−30)% × 77 kWh / 0,9
    # ... und die Ladung endet dort, statt bis 95 % weiterzulaufen
    assert not plan.garantie_aktiv(datetime(2026, 7, 16, 7, 0), soc_ist_pct=82)


def test_ladelimit_deckelt_die_garantieladung_zusaetzlich():
    """Auch ein niedrigeres, frei gesetztes `ev_limit_soc` bindet die Garantie."""
    cfg = RegelConfig(ev_limit_soc=60)
    plan = plane_garantieladung([default_rule()], soc_ist_pct=30, now=MITTWOCH_ABEND, cfg=cfg)
    assert plan.soc_min_pct == 50          # Regel liegt unter dem Limit → unverändert
    regel = ChargingRule(weekdays=MO_FR, departure=time(7, 30), soc_min_pct=75)
    assert plane_garantieladung([regel], 30, MITTWOCH_ABEND, cfg).soc_min_pct == 60


def test_garantie_uebersteuert_aus_modus():
    """Festlegung 5: garantie_aktiv ist die Bedingung, die auch Modus 'Aus' übersteuert."""
    plan = plane_garantieladung([default_rule()], soc_ist_pct=30, now=MITTWOCH_ABEND, cfg=CFG)
    assert plan.garantie_aktiv(datetime(2026, 7, 16, 6, 0), soc_ist_pct=30)      # nach t_start, unter Ziel
    assert not plan.garantie_aktiv(datetime(2026, 7, 16, 6, 0), soc_ist_pct=52)  # Ziel erreicht


# --- Modus „Zielladung": spät starten, dann voll (v0.19.0) --------------------
def auftrag_50_um_0730(**kw) -> Zielauftrag:
    return Zielauftrag(zeit=datetime(2026, 7, 16, 7, 30), soc_ziel_pct=kw.get("soc", 50))


def test_zielladung_wartet_bis_zum_spaetesten_start():
    """Leos Festlegung: bis T_start gar nicht laden, danach voll. Dieselbe Rechnung
    wie die Garantieladung — SoC 30 % → 50 % um 07:30 ⇒ Start 05:41."""
    auftrag = auftrag_50_um_0730()
    e = entscheide_zielladung(auftrag, 30, MITTWOCH_ABEND, CFG)
    assert not e.laden and not e.beendet
    assert e.t_start.strftime("%H:%M") == "05:41"
    assert "05:41" in e.grund
    assert entscheide_zielladung(auftrag, 30, datetime(2026, 7, 16, 5, 42), CFG).laden


def test_zielladung_bleibt_gestartet():
    """Lädt das Auto effizienter als geplant, rutscht T_start beim Nachrechnen
    nach hinten — die Ladung darf deshalb nicht wieder abschalten."""
    auftrag = auftrag_50_um_0730()
    assert entscheide_zielladung(auftrag, 30, datetime(2026, 7, 16, 5, 42), CFG).laden
    # 20 Minuten später schon 45 %: neu gerechnet läge der Start erst bei ~06:52
    assert entscheide_zielladung(auftrag, 45, datetime(2026, 7, 16, 6, 2), CFG).laden


def test_zielladung_endet_am_ziel_und_an_der_zielzeit():
    auftrag = auftrag_50_um_0730()
    assert entscheide_zielladung(auftrag, 50, datetime(2026, 7, 16, 6, 0), CFG).beendet
    # Zielzeit vorbei: Schluss, auch wenn das Ziel fehlt
    e = entscheide_zielladung(auftrag, 40, datetime(2026, 7, 16, 7, 30), CFG)
    assert e.beendet and not e.laden


def test_zielladung_wird_auf_das_ladelimit_gedeckelt():
    """Wie die Garantieladung (Issue #9): ein Ziel von 95 % endet an der Schutzgrenze."""
    auftrag = auftrag_50_um_0730(soc=95)
    assert entscheide_zielladung(auftrag, 80, datetime(2026, 7, 16, 6, 0), CFG).beendet


def test_zielladung_ohne_fahrzeug_soc_laedt_sofort():
    e = entscheide_zielladung(auftrag_50_um_0730(), None, MITTWOCH_ABEND, CFG)
    assert e.laden and "unbekannt" in e.grund


def test_ziel_zeitpunkt_nimmt_das_naechste_vorkommen():
    assert ziel_zeitpunkt("07:30", MITTWOCH_ABEND) == datetime(2026, 7, 16, 7, 30)   # morgen
    assert ziel_zeitpunkt("23:15", MITTWOCH_ABEND) == datetime(2026, 7, 15, 23, 15)  # heute noch
    assert ziel_zeitpunkt("2026-07-18T09:00", MITTWOCH_ABEND) == datetime(2026, 7, 18, 9, 0)
    with pytest.raises(ValueError):
        ziel_zeitpunkt("2026-07-14T09:00", MITTWOCH_ABEND)
    with pytest.raises(ValueError):
        ziel_zeitpunkt("morgen", MITTWOCH_ABEND)
