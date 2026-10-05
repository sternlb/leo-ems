"""Überschussberechnung — Spec §2 (REQ-001/040).

Vorzeichenkonvention: p_netz_w > 0 = Bezug, < 0 = Einspeisung.
p_batterie_w > 0 = Batterie lädt (E3DC-Konvention, siehe Baseline).
"""

from __future__ import annotations

import math

from ..config import RegelConfig

# Netzbezug, ab dem die Hausbatterie im Modus „PV+Batterie" als ausgeschöpft
# gilt (v0.19.0). Über dem Rauschen des Netzzählers, unter jeder Last, die man
# auf der Stromrechnung bemerken würde.
KAPPE_BEZUG_TOLERANZ_W = 200
# Um so viel darf die gelernte Batterie-Kappe je Tick wieder steigen.
KAPPE_ANSTIEG_W = 100


def berechne_ueberschuss(
    p_lade_ist_w: float,
    p_netz_w: float,
    p_batterie_w: float,
    soc_batterie_pct: float,
    cfg: RegelConfig,
    *,
    mit_batterie: bool = False,
    tor_soc_pct: int | None = None,
    batt_kappe_w: float | None = None,
    batt_vorbehalt_w: float | None = None,
) -> float:
    """Verfügbare Leistung für den Loadpoint (Spec §2).

    P_überschuss = P_lade_ist − P_netz − P_residual
    Batterie-Behandlung: Ab der Torschwelle (`tor_soc_pct`, sonst prioritySoc)
    darf der Verbraucher der Batterie die Ladeleistung "wegnehmen" — darunter
    hat die Hausbatterie Vorrang.

    `mit_batterie=True` liefert das Budget für den Modus „PV+Batterie" (Issue
    #11): PV und Hausbatterie zusammen, ohne Netz. Dazu gehört nicht nur, was
    gerade fließt, sondern auch die **Kopffreiheit** der Batterie — die Leistung,
    die sie zusätzlich abgeben könnte (`batt_kappe_w` minus laufende Entladung;
    lädt sie gerade, kommt die Ladeleistung dazu).

    Bis v0.18 fehlte dieser Term, und der Modus lud ohne PV nie (Leo,
    2026-09-13): Die E3DC hält den Netzbezug selbst auf ≈ 0, das Budget stand
    bei −100 W und kam nie über die Einschaltschwelle. Die Batterie tauchte im
    Budget erst auf, wenn das Auto schon zog — mit PV-Einspeisung klappte der
    Start, ohne nicht.

    Die Formel ist stationär selbstkonsistent: Fixpunkt ist die Batterie an
    ihrer Kappe, dort ist die Kopffreiheit null und jeder Netzbezug senkt das
    Budget. Liefert die Anlage weniger als konfiguriert, lernt die Regelschleife
    die echte Kappe (`naechste_batt_kappe`).
    """
    ueberschuss = p_lade_ist_w - p_netz_w - cfg.residual_power_w
    if mit_batterie:
        kappe = cfg.batt_schnell_max_w if batt_kappe_w is None else batt_kappe_w
        return ueberschuss + max(0.0, kappe + p_batterie_w)
    # `tor_soc_pct` ist die Schwelle, ab der die Batterie ihre Ladeleistung an
    # diesen Verbraucher abgibt. Sie kommt seit v0.18 aus der Prioritätenliste
    # (Issue #16) und kann je Verbraucher verschieden sein — steht ein zweites
    # Batterie-Tor über nur einem von beiden, gilt sie auch nur für ihn. Ohne
    # Angabe bleibt es bei `priority_soc_pct`, dem Verhalten bis v0.17.
    tor = cfg.priority_soc_pct if tor_soc_pct is None else tor_soc_pct
    if p_batterie_w > 0:
        beitrag = p_batterie_w if soc_batterie_pct >= tor else 0.0
    else:
        # Entladung ist kein Überschuss. Seit der dynamischen Entladegrenze
        # (planner/batt_limit.py) darf die Batterie beim Laden Netzbezug decken —
        # ohne diesen Abzug sähe die Wallbox genau diese Deckung als zusätzlichen
        # Überschuss und würde sich selbst aus der Batterie speisen.
        beitrag = p_batterie_w
    if batt_vorbehalt_w:
        # Plan-Tor (Issue #21): Die geplante Mindest-Ladeleistung steht dem
        # Verbraucher nicht zur Verfügung. Lädt die Batterie gerade weniger,
        # wird der Beitrag negativ — der Verbraucher gibt so lange ab, bis sie
        # ihre Rate bekommt. Kann sie gar nicht mehr aufnehmen, zeigt sich das
        # als Einspeisung, und die hebt das Budget im selben Zug wieder an.
        # `ALLES` (Prognose reicht nicht) wirkt wie `batterie_voll`: Ihre
        # Ladeleistung zählt nicht, mehr aber auch nicht.
        beitrag = min(beitrag, 0.0 if math.isinf(batt_vorbehalt_w)
                      else p_batterie_w - batt_vorbehalt_w)
    return ueberschuss + beitrag


def naechste_batt_kappe(
    kappe_w: float, p_netz_w: float, p_batterie_w: float, cfg: RegelConfig
) -> float:
    """Wie viel die Hausbatterie im Modus „PV+Batterie" wirklich abgeben kann.

    Die Kopffreiheit rechnet mit `batt_schnell_max_w` — der Grenze, die das EMS
    selbst in die E3DC schreibt. Liefert die Anlage weniger (eigene
    Leistungsgrenze, Temperatur, eine Einstellung in der E3DC), zeigt sich das
    als Netzbezug bei laufender Entladung. Dann ist die gemessene Entladung die
    Kappe; ohne Bezug wächst sie gedämpft zurück Richtung Konfiguration.

    Ohne diese Rückkopplung spränge die Kopffreiheit an einer schwächeren
    Anlage zwischen null und dem vollen Rest hin und her — und der Ladestrom mit.
    """
    obergrenze = float(cfg.batt_schnell_max_w)
    if p_netz_w > KAPPE_BEZUG_TOLERANZ_W:
        return min(obergrenze, max(0.0, -p_batterie_w))
    return min(obergrenze, kappe_w + KAPPE_ANSTIEG_W)
