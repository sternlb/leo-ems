"""Abnahmekriterien Spec §2 (REQ-001)."""

from leo_ems.config import RegelConfig
from leo_ems.planner import berechne_ueberschuss
from leo_ems.planner.surplus import naechste_batt_kappe

CFG = RegelConfig()  # Baseline-Defaults: residual 100 W, prioritySoc 25 %, batt_schnell_max_w 5000 W


def test_akzeptanz_spec_2():
    """Spec §2: P_netz=−3000 (Einspeisung), P_lade=0, SoC≥25 % ⇒ 2900 W."""
    assert berechne_ueberschuss(0, -3000, 0, 61, CFG) == 2900


def test_batterie_vorrang_unter_priority_soc():
    """Unter prioritySoc zählt Batterie-Ladeleistung NICHT als Überschuss."""
    mit_vorrang = berechne_ueberschuss(0, -1000, 2000, 20, CFG)
    ohne_vorrang = berechne_ueberschuss(0, -1000, 2000, 30, CFG)
    assert mit_vorrang == 900          # Batterie lädt weiter, EV bekommt nur Einspeisung
    assert ohne_vorrang == 2900        # EV darf der Batterie die 2 kW wegnehmen


def test_laufende_ladung_zaehlt_zum_ueberschuss():
    """P_lade_ist gehört zum verfügbaren Budget (sonst würde Laden sich selbst abwürgen)."""
    assert berechne_ueberschuss(4000, -100, 0, 50, CFG) == 4000


def test_bezug_ergibt_negativen_ueberschuss():
    assert berechne_ueberschuss(0, 500, 0, 50, CFG) == -600


def test_batterieentladung_ist_kein_ueberschuss():
    """Sonst speist sich die Ladung selbst aus der Hausbatterie (Spec §5.1).

    Deckt die Batterie beim Laden den Netzbezug (dynamische Entladegrenze), steht
    das Netz auf 0 — ohne diesen Abzug sähe die Wallbox die Deckung als PV und
    hielte die Ladung am Laufen, bis die Batterie leer ins Auto gelaufen wäre.
    """
    # 1380 W Wallbox, Netz auf 0, weil die Batterie 800 W beisteuert
    assert berechne_ueberschuss(1380, 0, -800, 60, CFG) == 480
    # ohne Deckung stünden dieselben 800 W im Netzbezug — gleiches Ergebnis
    assert berechne_ueberschuss(1380, 800, 0, 60, CFG) == 480


# --- Budget für den Modus PV+Batterie (Issue #11, korrigiert v0.19.0) ---------
def test_mit_batterie_startet_ohne_pv():
    """Leos Fehlerbild (2026-09-13): PV+Batterie lud nicht, solange keine PV lief.

    Ohne Sonne hält die E3DC den Netzbezug selbst auf ≈ 0 und deckt das Haus aus
    der Batterie. Ein Budget nur aus dem Netzpunkt stand damit bei −100 W, die
    Einschaltschwelle (1,4 kW) wurde nie erreicht.
    """
    # Nacht: Haus zieht 500 W aus der Batterie, Netz ausgeglichen, Auto steht
    budget = berechne_ueberschuss(0, 0, -500, 60, CFG, mit_batterie=True)
    assert budget == 4400                     # 5000 Kappe − 500 Hauslast − 100 residual
    assert budget >= CFG.min_current_a * 230  # über der Einschaltschwelle


def test_mit_batterie_zaehlt_die_kopffreiheit_in_beiden_vorzeichen():
    """Genau umgekehrt zum Entladungs-Test oben: hier IST die Batterie Budget."""
    # Entladung: 1380 W Wallbox, davon 800 W aus der Batterie → 4200 W Luft
    assert berechne_ueberschuss(1380, 0, -800, 60, CFG, mit_batterie=True) == 5480
    # Ladung: 2000 W wandern in die Batterie — die kann das Auto ebenfalls haben
    assert berechne_ueberschuss(0, -3000, 2000, 61, CFG, mit_batterie=True) == 9900


def test_mit_batterie_ist_stationaer_selbstkonsistent():
    """Das Budget darf sich weder selbst wegregeln (v0.9.0) noch über die Kappe wachsen.

    Fixpunkt ist die Batterie an ihrer Kappe: Auto 6,9 kW, davon 2 kW PV und
    4,9 kW Batterie. Rechnet man das Ergebnis zurück in denselben Zustand, muss
    dasselbe Budget herauskommen.
    """
    assert berechne_ueberschuss(6900, 0, -4900, 60, CFG, mit_batterie=True) == 6900


def test_mit_batterie_faellt_wenn_die_batterie_am_deckel_ist():
    """Selbstbegrenzung: an der Kappe gibt es keine Kopffreiheit mehr, jeder
    Netzbezug senkt das Budget — ohne Sonderfall im Code."""
    assert berechne_ueberschuss(7000, 1200, -5000, 60, CFG, mit_batterie=True) == 5700
    # Liefert die Anlage weniger als konfiguriert, rechnet das Budget mit der gelernten Kappe
    assert berechne_ueberschuss(5000, 1200, -3000, 60, CFG, mit_batterie=True,
                                batt_kappe_w=3000) == 3700


def test_batt_kappe_lernt_aus_netzbezug():
    """Sättigt die Anlage unter `batt_schnell_max_w`, zeigt sich das als Netzbezug
    bei laufender Entladung — genau diese Entladung ist dann die Kappe."""
    assert naechste_batt_kappe(5000, 1200, -3000, CFG) == 3000
    # ohne Bezug wächst sie gedämpft zurück, nie über die Konfiguration
    assert naechste_batt_kappe(3000, 0, -3000, CFG) == 3100
    assert naechste_batt_kappe(4950, 0, -3000, CFG) == 5000
    # Bezug im Rauschen des Zählers zählt nicht
    assert naechste_batt_kappe(5000, 150, -3000, CFG) == 5000
