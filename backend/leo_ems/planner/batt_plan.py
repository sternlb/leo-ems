"""Ladeplan der Hausbatterie aus der PV-Prognose (Issue #21, REQ-022).

**Die Idee.** Die Batterie soll eine Stunde, bevor die PV-Leistung am Nachmittag
unter 1 kW fällt, voll sein — und zwar mit einer **konstanten Ladeleistung**,
nicht so schnell wie möglich am Vormittag. Was über dieser Leistung liegt, steht
Wallbox und Warmwasser zur Verfügung.

**Die Rolle in der Prioritätenliste.** Der Plan ist ein drittes Tor
(`batterie_plan`, `planner/prioritaet.py`). Es hält für alles, was unter ihm
steht, die geplante Ladeleistung zurück — mehr nicht. Ein Verbraucher über dem
Tor bekommt alles, was er braucht (Leo, 2026-10-05). Die Ladeleistung ist ein
**Minimum**: Nimmt niemand sonst den Überschuss, lädt die E3DC weiter so schnell
sie will und die Batterie ist früher voll. Eine Obergrenze schreibt das EMS
nicht.

**Kein Netzbezug für den Plan.** Die geplante Leistung muss aus der Prognose
gedeckt sein. Gerechnet wird je Zeitpunkt mit dem, was nach der Grundlast übrig
bleibt (`max(0, P_Prognose − Grundlast)`), und gesucht wird die **kleinste**
konstante Leistung, mit der die fehlende Energie bis zur Zielzeit
zusammenkommt. Wo die Sonne morgens noch nicht so viel liefert, bekommt die
Batterie dort eben alles, was da ist — `min(Rate, verfügbar)`. Reicht die
Prognose insgesamt nicht, gibt es keine Rate, die das schafft. Dann hält das
Tor **den ganzen Überschuss** zurück, wie `batterie_voll` (Leo, 2026-10-05):
Die Batterie wird so voll, wie die Sonne es hergibt, nie aus dem Netz.

**Rollierend.** Der Plan wird in jedem Tick neu gerechnet, vom aktuellen SoC
und der aktuellen Uhrzeit aus. Irrt die Prognose, korrigiert sich die Rate von
selbst: Lädt die Batterie weniger als geplant, steigt sie; bleibt sie vorn,
sinkt sie.

Reine Funktionen ohne Geräte-Zugriff.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from .prognose import SCHRITT, Punkte, leistung_w

# Ziel-SoC. Fest wie bei `batterie_voll` — eine einstellbare Zahl ohne belegten
# Bedarf kostet nur Bedienfläche (Leo, 2026-08-30, Issue #16).
ZIEL_SOC_PCT = 100
# Genauigkeit der Ratensuche. Die Schreibdrossel der Regelung arbeitet in
# 50-W-Schritten; feiner muss die Rate nicht sein.
RATE_GENAU_W = 10.0
ALLES = float("inf")


@dataclass
class BattPlan:
    """Ergebnis eines Planungslaufs.

    `vorbehalt_w` ist das, was das Tor zurückhält: 0 = nichts (Batterie voll),
    eine Zahl = geplante Ladeleistung, `ALLES` = der ganze Überschuss.
    """

    ziel: datetime | None     # Batterie voll bis; None, wenn die Prognose keinen Termin hergibt
    e_fehlt_wh: float
    vorbehalt_w: float
    grund: str

    @property
    def alles(self) -> bool:
        return self.vorbehalt_w == ALLES


def zielzeit(punkte: Punkte, now: datetime, schwelle_w: float, vorlauf: timedelta) -> datetime | None:
    """Heutiger Zeitpunkt `vorlauf` vor dem Fall der Prognose unter `schwelle_w`.

    Gesucht wird der **letzte** Zeitpunkt des Tages über der Schwelle, nicht der
    erste darunter: Eine Wolkendelle um 11 Uhr ist kein Abend. None, wenn die
    Prognose heute nie über die Schwelle kommt.
    """
    t = datetime.combine(now.date(), datetime.min.time())
    tagesende = t + timedelta(days=1)
    letzter_ueber: datetime | None = None
    while t < tagesende:
        if leistung_w(punkte, t) >= schwelle_w:
            letzter_ueber = t
        t += SCHRITT
    if letzter_ueber is None:
        return None
    return letzter_ueber + SCHRITT - vorlauf


def _rate(stufen: list[tuple[float, float]], e_fehlt_wh: float) -> float:
    """Kleinste konstante Leistung P mit Σ min(P, verfügbar) · Δt ≥ e_fehlt.

    `stufen` sind (verfügbare Leistung W, Dauer h). Die Summe wächst monoton
    mit P, also reicht eine Bisektion. Der Aufrufer stellt sicher, dass die
    Prognose insgesamt genügt — sonst gibt es kein solches P.
    """
    lo, hi = 0.0, max(a for a, _ in stufen)
    while hi - lo > RATE_GENAU_W:
        mitte = (lo + hi) / 2
        if sum(min(mitte, a) * h for a, h in stufen) >= e_fehlt_wh:
            hi = mitte
        else:
            lo = mitte
    return hi


def plane_batterieladung(punkte: Punkte, now: datetime, soc_pct: float, cfg) -> BattPlan | None:
    """Ladeplan für jetzt. None ohne Prognose — dann wirkt das Tor nicht
    (Fail-Safe E4: Betrieb unverändert)."""
    if not punkte:
        return None
    e_fehlt = max(0.0, ZIEL_SOC_PCT - soc_pct) / 100.0 * cfg.hausbatterie_kwh * 1000.0
    if e_fehlt <= 0:
        return BattPlan(None, 0.0, 0.0, "Hausbatterie voll")

    schwelle = cfg.batt_plan_pv_schwelle_w
    ziel = zielzeit(punkte, now, schwelle, timedelta(minutes=cfg.batt_plan_vorlauf_min))
    if ziel is None:
        return BattPlan(None, e_fehlt, ALLES,
                        f"Prognose erreicht heute keine {schwelle} W — Batterie bekommt alles")
    if now >= ziel:
        return BattPlan(ziel, e_fehlt, ALLES,
                        f"Zielzeit {ziel:%H:%M} vorbei, Batterie nicht voll — sie bekommt alles")

    # Verfügbare Leistung je 5-min-Schritt bis zur Zielzeit; der letzte Schritt
    # endet genau dort und ist deshalb womöglich kürzer.
    stufen: list[tuple[float, float]] = []
    t = now
    while t < ziel:
        ende = min(t + SCHRITT, ziel)
        mitte = t + (ende - t) / 2
        verfuegbar = max(0.0, leistung_w(punkte, mitte) - cfg.prognose_grundlast_w)
        stufen.append((verfuegbar, (ende - t).total_seconds() / 3600.0))
        t = ende
    moeglich = sum(a * h for a, h in stufen)
    if moeglich < e_fehlt:
        return BattPlan(ziel, e_fehlt, ALLES,
                        f"Prognose reicht nicht ({moeglich / 1000:.1f} von {e_fehlt / 1000:.1f} kWh "
                        f"bis {ziel:%H:%M}) — Batterie bekommt alles")

    rate = _rate(stufen, e_fehlt)
    return BattPlan(ziel, e_fehlt, rate,
                    f"Batterie voll bis {ziel:%H:%M}: mindestens {rate / 1000:.1f} kW "
                    f"({e_fehlt / 1000:.1f} kWh fehlen)")
