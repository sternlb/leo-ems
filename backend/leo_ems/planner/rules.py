"""Laderegeln und Zielladungs-Planung — Spec §4.3 (REQ-003/004/070).

Regel = {Wochentage, Abfahrtszeit, Mindest-SoC, aktiv}. Beliebig viele Regeln,
das EMS plant auf die nächste zukünftige Abfahrt; bei Zeitgleichheit gilt der
höchste Mindest-SoC.

Dazu der einmalige Auftrag des Modus „Zielladung" (v0.19.0): ein Ziel-SoC bis
zu einer Uhrzeit, gerechnet mit derselben Planung wie die Garantieladung.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, time, timedelta

from ..config import RegelConfig

MAX_CHARGE_POWER_W = 11_000  # go-e Gemini an 11 kW (Baseline)


@dataclass
class ChargingRule:
    """Wochentage: 0=Mo … 6=So (wie datetime.weekday())."""

    weekdays: frozenset[int]
    departure: time
    soc_min_pct: int
    active: bool = True
    rule_id: int | None = None

    def next_occurrence(self, now: datetime) -> datetime | None:
        if not self.active or not self.weekdays:
            return None
        for tage in range(8):
            kandidat = (now + timedelta(days=tage)).replace(
                hour=self.departure.hour, minute=self.departure.minute, second=0, microsecond=0
            )
            if kandidat.weekday() in self.weekdays and kandidat > now:
                return kandidat
        return None


def default_rule() -> ChargingRule:
    """Default bei Erstinstallation: Mo–Fr, 07:30, 50 % (Spec §4.3)."""
    return ChargingRule(weekdays=frozenset(range(5)), departure=time(7, 30), soc_min_pct=50)


def naechste_abfahrt(rules: list[ChargingRule], now: datetime) -> tuple[datetime, int] | None:
    """Nächste zukünftige Abfahrt über alle aktiven Regeln.

    Rückgabe (Zeitpunkt, Mindest-SoC) — bei Zeitgleichheit der höchste SoC.
    None, wenn keine aktive Regel greift (dann reines PV-Laden ohne Garantie).
    """
    kandidaten = [(occ, r.soc_min_pct) for r in rules if (occ := r.next_occurrence(now))]
    if not kandidaten:
        return None
    frueheste = min(occ for occ, _ in kandidaten)
    soc = max(soc for occ, soc in kandidaten if occ == frueheste)
    return frueheste, soc


@dataclass
class Garantieplan:
    abfahrt: datetime
    soc_min_pct: int
    e_fehlt_kwh: float
    t_start: datetime  # spätester Start der Garantieladung

    def garantie_aktiv(self, now: datetime, soc_ist_pct: float) -> bool:
        """Ab t_start wird netzunabhängig geladen, bis soc_min erreicht ist.

        Übersteuert auch den Modus "Aus" (Spec §3, Festlegung 5).
        """
        return now >= self.t_start and soc_ist_pct < self.soc_min_pct


def ev_ziel_grenze(cfg: RegelConfig) -> int:
    """Höchster SoC, auf den überhaupt geladen werden darf (Issue #9).

    `ev_limit_soc` ist der eingestellte Wert, `hard_limit_ev_max_soc` die
    Schutzgrenze darüber. Normalerweise hält die API die beiden schon in der
    richtigen Reihenfolge — hier wird trotzdem das Minimum genommen, damit eine
    von Hand editierte `/data/config.json` den Schutz nicht aushebelt.
    """
    if cfg.hard_limit_ev_max_soc is None:
        return cfg.ev_limit_soc
    return min(cfg.ev_limit_soc, cfg.hard_limit_ev_max_soc)


def plane_bis(
    zeitpunkt: datetime, soc_ziel_pct: int, soc_ist_pct: float, cfg: RegelConfig
) -> Garantieplan:
    """Planungsrechnung Spec §4.3 für ein Ziel: E_fehlt, T_dauer, T_start.

    Gemeinsam für Garantieladung und Zielladung — beide fragen dasselbe: Wann
    muss die volle Leistung spätestens anlaufen?

    Das Ziel wird hier auf das Fahrzeug-Ladelimit gedeckelt. Die Garantieladung
    übersteuert laut Spec §3 Festlegung 5 alles, auch den Modus „Aus"; ohne
    Deckel wäre sie der Weg, auf dem eine Regel mit `soc_min = 90` das Auto per
    Netzstrom über die Schutzgrenze zieht (Issue #9). Hier gedeckelt und nicht
    erst im Controller, damit schon `E_fehlt` und `T_start` gegen den
    erreichbaren Wert rechnen.
    """
    soc_ziel = min(soc_ziel_pct, ev_ziel_grenze(cfg))
    e_fehlt_kwh = max(0.0, soc_ziel - soc_ist_pct) / 100.0 * cfg.battery_capacity_kwh / cfg.charge_efficiency
    t_dauer = timedelta(hours=e_fehlt_kwh / (MAX_CHARGE_POWER_W / 1000.0))
    t_start = zeitpunkt - t_dauer - timedelta(minutes=cfg.plan_buffer_min)
    return Garantieplan(abfahrt=zeitpunkt, soc_min_pct=soc_ziel, e_fehlt_kwh=e_fehlt_kwh, t_start=t_start)


def plane_garantieladung(
    rules: list[ChargingRule], soc_ist_pct: float, now: datetime, cfg: RegelConfig
) -> Garantieplan | None:
    """Garantieladung auf die nächste Abfahrt der Regelliste (Spec §4.3)."""
    ziel = naechste_abfahrt(rules, now)
    if ziel is None:
        return None
    abfahrt, soc_min = ziel
    return plane_bis(abfahrt, soc_min, soc_ist_pct, cfg)


# --- Modus „Zielladung" (v0.19.0) --------------------------------------------
@dataclass
class Zielauftrag:
    """Einmaliger Auftrag: `soc_ziel_pct` bis `zeit`.

    Leos Festlegung (2026-09-13): **spät starten, dann voll.** Bis zum spätesten
    Start wird gar nicht geladen — auch nicht aus PV —, ab dort mit maximaler
    Leistung, sodass das Ziel zur Zielzeit erreicht ist. Das ist die
    Garantieladung ohne Wochenregel.

    `gestartet` hält die Entscheidung fest: Lädt das Auto effizienter, als die
    Planung annimmt (η = 0,9), rutscht `T_start` beim Nachrechnen nach hinten.
    Ohne Merker schaltete die Ladung dann ab und kurz darauf wieder ein.
    """

    zeit: datetime
    soc_ziel_pct: int
    gestartet: bool = field(default=False)


@dataclass
class ZielEntscheid:
    laden: bool
    beendet: bool
    grund: str
    t_start: datetime | None = None


def _uhr(zeitpunkt: datetime, now: datetime) -> str:
    """„05:41" für heute, „16.07. 05:41" für einen anderen Tag."""
    if zeitpunkt.date() == now.date():
        return f"{zeitpunkt:%H:%M}"
    return f"{zeitpunkt:%d.%m. %H:%M}"


def entscheide_zielladung(
    auftrag: Zielauftrag, soc_ist_pct: float | None, now: datetime, cfg: RegelConfig
) -> ZielEntscheid:
    """Ein Tick im Modus „Zielladung".

    Beendet ist der Auftrag, wenn das Ziel erreicht oder die Zielzeit vorbei
    ist. Nach der Zielzeit wird **nicht** weitergeladen, auch wenn das Ziel
    fehlt: die Zielzeit ist die Abfahrt, danach ist das Auto weg oder die
    Planung hinfällig. Ein Auftrag ohne Frist wäre ein Modus „Schnell", der sich
    nicht mehr abstellt.
    """
    bis = _uhr(auftrag.zeit, now)
    if now >= auftrag.zeit:
        return ZielEntscheid(False, True, f"Zielladung beendet: Zielzeit {bis} erreicht")
    if soc_ist_pct is None:
        # Ohne Fahrzeug-SoC lässt sich kein Start rechnen. Sofort laden ist die
        # Richtung, in der ein Fehler nur Netzstrom kostet — und nicht die Abfahrt.
        auftrag.gestartet = True
        return ZielEntscheid(True, False, f"Zielladung: Fahrzeug-SoC unbekannt, lädt bis {bis}")

    plan = plane_bis(auftrag.zeit, auftrag.soc_ziel_pct, soc_ist_pct, cfg)
    if soc_ist_pct >= plan.soc_min_pct:
        return ZielEntscheid(False, True, f"Zielladung beendet: {plan.soc_min_pct} % erreicht",
                             plan.t_start)
    if auftrag.gestartet or now >= plan.t_start:
        auftrag.gestartet = True
        return ZielEntscheid(True, False, f"Zielladung: {plan.soc_min_pct} % bis {bis}", plan.t_start)
    return ZielEntscheid(
        False, False,
        f"Zielladung: Start um {_uhr(plan.t_start, now)}, {plan.soc_min_pct} % bis {bis}",
        plan.t_start,
    )


def ziel_zeitpunkt(text: str, now: datetime) -> datetime:
    """Zielzeit aus der App in einen Zeitpunkt.

    „HH:MM" meint das nächste Vorkommen — heute, wenn die Uhrzeit noch kommt,
    sonst morgen. Das ist die Eingabe, die man abends für die Abfahrt am Morgen
    macht. Ein vollständiger ISO-Zeitpunkt wird übernommen (mit Zeitzone in
    Ortszeit umgerechnet). ValueError bei Unlesbarem oder Vergangenem.
    """
    try:
        uhr = time.fromisoformat(text)
    except ValueError:
        zeitpunkt = datetime.fromisoformat(text)
        if zeitpunkt.tzinfo is not None:
            zeitpunkt = zeitpunkt.astimezone().replace(tzinfo=None)
    else:
        zeitpunkt = now.replace(hour=uhr.hour, minute=uhr.minute, second=0, microsecond=0)
        if zeitpunkt <= now:
            zeitpunkt += timedelta(days=1)
    if zeitpunkt <= now:
        raise ValueError(f"Zielzeit {text} liegt in der Vergangenheit")
    return zeitpunkt
