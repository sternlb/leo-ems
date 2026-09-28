"""Ladesteuerungs-Zustandsmaschine — Spec §3, §4.1, §4.2 (REQ-002/005/064).

Reine Logik, testbar ohne Geräte: bekommt je Tick (now, Überschuss, Modus,
Garantie-Flag, Fahrzeug-SoC) und liefert einen ChargeCommand + Klartext-Grund
(REQ-050). Hysterese und Phasenumschaltung werden über festgehaltene
Bedingungszeiten realisiert; die Zeit kommt von außen (Tests simulieren sie).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import Enum

from ..config import RegelConfig

VOLT = 230


def _mmss(sekunden: int) -> str:
    return f"{sekunden // 60}:{sekunden % 60:02d} min"


class ChargeState(str, Enum):
    FREI = "frei"            # kein Fahrzeug
    VERBUNDEN = "verbunden"  # verbunden, wartet auf Freigabe
    LADEN_1P = "laden_1p"
    LADEN_3P = "laden_3p"
    PAUSIERT = "pausiert"    # Hysterese / kein Überschuss
    BEENDET = "beendet"      # Ziel/Limit erreicht


@dataclass
class ChargeCommand:
    charging: bool
    current_a: int
    phases: int
    state: ChargeState
    reason: str
    # Ist der Netzbezug dieser Entscheidung *gewollt*? Wahr in „Schnell", bei der
    # Garantieladung und für das Minimum in „PV+Min" — dort soll die Hausbatterie
    # nicht einspringen (sie würde sonst ins Auto entladen). Die dynamische
    # Entladegrenze liest genau dieses Flag, statt Modus-Strings zu raten:
    # warum geladen wird, weiß nur der Controller selbst (planner/batt_limit.py).
    netz_gewollt: bool = False
    # Darf die Hausbatterie das Auto aktiv speisen (Issue #11)? Bewusst ein
    # ZWEITES Flag und keine Erweiterung von `netz_gewollt`: die beiden Fragen
    # sind unabhängig. „Schnell mit Batterie" will beides (Netz *und* Batterie),
    # „PV+Batterie" will die Batterie, aber gerade kein Netz.
    batt_freigabe: bool = False


class ChargeController:
    def __init__(self, cfg: RegelConfig):
        self.cfg = cfg
        self.state = ChargeState.FREI
        self.phases = 1
        self._since: dict[str, datetime] = {}
        self._last_phase_switch: datetime | None = None

    # --- Hilfen ------------------------------------------------------------
    def _held(self, key: str, condition: bool, now: datetime) -> timedelta:
        """Wie lange ist `condition` ununterbrochen wahr (über die Ticks)?"""
        if condition:
            self._since.setdefault(key, now)
            return now - self._since[key]
        self._since.pop(key, None)
        return timedelta(0)

    def _min_leistung_w(self, phases: int) -> float:
        """Kleinste Leistung, die die Wallbox mit `phases` überhaupt abnimmt.

        6 A ist die Untergrenze der Ladenorm: darunter lässt sich nicht mehr
        regeln, nur noch abschalten. 1p ≈ 1,4 kW, **3p ≈ 4,1 kW**. Diese Zahl
        ist der Kern von Issue #7 — steht die Wallbox auf 3p und trägt der
        Überschuss die 4,1 kW nicht, fließt die Differenz aus dem Netz.
        """
        return self.cfg.min_current_a * VOLT * phases

    def _enable_w(self) -> float:
        return self._min_leistung_w(1)  # gestartet wird immer 1p (Spec §4.1)

    def _phase_down_w(self) -> float:
        """Rückfall-Schwelle 3p→1p — nie unterhalb des 3p-Minimums (Issue #7).

        Läge sie darunter, gäbe es ein Band, in dem der Rückfall noch nicht
        greift, die Leistung aber schon nicht mehr reicht: 3p bleibt stehen und
        holt sich den Rest aus dem Netz.
        """
        return max(self.cfg.phase_down_w, self._min_leistung_w(3))

    def _current_for(self, surplus_w: float, phases: int) -> int:
        raw = int(surplus_w // (VOLT * phases))
        return max(self.cfg.min_current_a, min(self.cfg.max_current_a, raw))

    def _decide_phases(self, surplus_w: float, now: datetime) -> int:
        """1↔3-Phasen-Umschaltung mit Hysterese (Spec §4.2).

        **Bewusst asymmetrisch** (Leo, Issue #7): Hochschalten ist eine
        Optimierung — es darf auf die Entprellung *und* den 10-min-Mindestabstand
        warten, niemand verliert etwas durchs Warten. Der Rückfall auf 1p ist
        dagegen Schadensbegrenzung: solange 3p unter dem eigenen Minimum steht,
        kostet jede Sekunde Netzstrom. Er wird deshalb nur kurz entprellt
        (`phase_down_delay_s`) und vom Mindestabstand **nicht** blockiert.
        """
        gap_ok = self._last_phase_switch is None or (
            now - self._last_phase_switch >= timedelta(seconds=self.cfg.phase_min_gap_s)
        )
        up = self._held("phase_up", surplus_w >= self.cfg.phase_up_w, now) >= timedelta(
            seconds=self.cfg.enable_delay_s
        )
        down = self._held("phase_down", surplus_w < self._phase_down_w(), now) >= timedelta(
            seconds=self.cfg.phase_down_delay_s
        )
        if self.phases == 1 and up and gap_ok:
            self.phases = 3
            self._last_phase_switch = now
        elif self.phases == 3 and down:
            self.phases = 1
            self._last_phase_switch = now
        return self.phases

    def phase_diagnose(self, now: datetime, surplus_w: float) -> dict:
        """Transparenz-Sicht auf die Phasenumschaltung (REQ-050): Warum (noch) 1p/3p?

        Beantwortet Leos Kernfrage "Überschuss ist da, warum lädt er nur 1p?":
        Entprellung (Bedingung muss 60/180 s stabil anliegen) und die
        10-min-Umschaltsperre werden mit Restzeiten ausgewiesen.
        Reine Lesesicht auf die Timer aus _decide_phases — verändert nichts.
        """
        gap_rest_s = 0
        if self._last_phase_switch is not None:
            gap_rest_s = max(0, int(self.cfg.phase_min_gap_s
                                    - (now - self._last_phase_switch).total_seconds()))
        if self.phases == 1:
            ziel, key, noetig_s = 3, "phase_up", self.cfg.enable_delay_s
            schwelle = float(self.cfg.phase_up_w)
            bedingung = surplus_w >= schwelle
            lage = (f"Überschuss {surplus_w / 1000:.1f} kW "
                    f"{'≥' if bedingung else '<'} 3p-Schwelle {schwelle / 1000:.1f} kW")
        else:
            ziel, key, noetig_s = 1, "phase_down", self.cfg.phase_down_delay_s
            schwelle = self._phase_down_w()
            bedingung = surplus_w < schwelle
            lage = (f"Überschuss {surplus_w / 1000:.1f} kW "
                    f"{'<' if bedingung else '≥'} 1p-Schwelle {schwelle / 1000:.1f} kW")

        seit_s = 0
        if bedingung and key in self._since:
            seit_s = int((now - self._since[key]).total_seconds())
        entprellung = bedingung and seit_s < noetig_s
        # Der Mindestabstand bremst nur den Weg nach oben (Issue #7) — der
        # Rückfall auf 1p darf nie darauf warten.
        sperre_blockt = bedingung and gap_rest_s > 0 and self.phases == 1

        if not bedingung:
            grund = f"bleibt {self.phases}p: {lage}"
        elif entprellung and sperre_blockt:
            grund = (f"{lage} — Entprellung läuft ({seit_s}/{noetig_s} s), "
                     f"zusätzlich Umschaltsperre (noch {_mmss(gap_rest_s)})")
        elif entprellung:
            grund = f"{lage} — Entprellung läuft ({seit_s}/{noetig_s} s bis {ziel}p)"
        elif sperre_blockt:
            grund = f"{lage} — {ziel}p wartet auf Umschaltsperre (noch {_mmss(gap_rest_s)})"
        else:
            grund = f"{lage} — Umschaltung auf {ziel}p steht an"

        return {
            "phasen": self.phases,
            "wechsel_ziel": ziel if bedingung else None,
            "bedingung_erfuellt": bedingung,
            "entprellung_aktiv": entprellung,
            "entprellung_seit_s": seit_s,
            "entprellung_noetig_s": noetig_s,
            # „aktiv" heißt: hält die anstehende Umschaltung wirklich auf.
            "umschaltsperre_aktiv": sperre_blockt,
            "umschaltsperre_rest_s": gap_rest_s,
            "grund": grund,
        }

    def _charge(self, current_a: int, phases: int, reason: str,
                netz_gewollt: bool = False, batt_freigabe: bool = False) -> ChargeCommand:
        self.state = ChargeState.LADEN_3P if phases == 3 else ChargeState.LADEN_1P
        return ChargeCommand(True, current_a, phases, self.state, reason,
                             netz_gewollt, batt_freigabe)

    def _volle_leistung(self, grund: str, batt_verfuegbar: bool) -> ChargeCommand:
        """Maximale Leistung mit gewolltem Netzbezug — Schnell und Zielladung.

        Ob die Hausbatterie zusätzlich mitspeisen darf, ist eine davon
        unabhängige Einstellung (Issue #11) — deshalb zwei Flags statt eines.
        """
        self.phases = 3
        freigabe = self.cfg.schnell_batt_nutzen and batt_verfuegbar
        quelle = "PV + Batterie + Netz" if freigabe else "Herkunft egal"
        return self._charge(self.cfg.max_current_a, 3, f"{grund} (max. Leistung, {quelle})",
                            netz_gewollt=True, batt_freigabe=freigabe)

    # --- Hauptentscheidung -------------------------------------------------
    def update(
        self,
        now: datetime,
        *,
        surplus_w: float,
        connected: bool,
        mode: str,
        guarantee_active: bool,
        vehicle_limit_soc: float,
        soc_fahrzeug: float | None = None,
        batt_verfuegbar: bool = True,
        ziel_laden: bool = False,
        ziel_grund: str = "",
    ) -> ChargeCommand:
        """Ein Regeltakt.

        `vehicle_limit_soc` ist bewusst ein **Pflicht-Argument ohne Default**
        (Issue #9): der frühere Default von 100 hätte jeden Aufrufweg, der ihn
        vergisst, stumm bis 100 % laden lassen — ein vergessenes Argument soll
        ein TypeError sein, kein aufgeladener Fahrzeugakku.

        `batt_verfuegbar=False` heißt: die Hausbatterie ist an ihrer Reserve, eine
        Freigabe ans Auto ist gerade nicht zulässig (Issue #11).

        `ziel_laden`/`ziel_grund` gelten nur im Modus „Zielladung": *wann* voll
        geladen wird, entscheidet die Regelschleife aus Zielzeit und Fahrzeug-SoC
        (planner/rules.py). Der Default `False` heißt „nicht laden" — ein
        vergessenes Argument lässt das Auto stehen, statt Netzstrom zu ziehen.
        """
        if not connected:
            self.state = ChargeState.FREI
            self._since.clear()
            return ChargeCommand(False, 0, self.phases, self.state, "kein Fahrzeug verbunden")

        # Fahrzeug am Limit → beenden (Spec §4.3 Punkt 3)
        if soc_fahrzeug is not None and soc_fahrzeug >= vehicle_limit_soc:
            self.state = ChargeState.BEENDET
            return ChargeCommand(False, 0, self.phases, self.state,
                                 f"Fahrzeug-Ladelimit {vehicle_limit_soc:.0f}% erreicht")

        # Garantieladung übersteuert ALLES inkl. Modus "Aus" (Spec §3/§4.3, Festlegung 5)
        if guarantee_active:
            self.phases = 3
            return self._charge(self.cfg.max_current_a, 3,
                                "Garantieladung: Zielzeit/Mindest-SoC gefährdet", netz_gewollt=True)

        if mode == "Aus":
            self.state = ChargeState.VERBUNDEN
            return ChargeCommand(False, 0, self.phases, self.state, "Modus Aus")

        if mode == "Schnell":
            return self._volle_leistung("Modus Schnell", batt_verfuegbar)

        if mode == "Zielladung":
            # Spät starten, dann voll (Leo, 2026-09-13). Vor dem Start bleibt die
            # Wallbox aus — auch bei Überschuss: der Modus ist eine Zusage auf
            # eine Uhrzeit, keine Überschussverwertung.
            if ziel_laden:
                return self._volle_leistung(ziel_grund or "Zielladung", batt_verfuegbar)
            self.state = ChargeState.VERBUNDEN
            return ChargeCommand(False, 0, self.phases, self.state,
                                 ziel_grund or "Zielladung: kein Auftrag")

        if mode == "PV+Min":
            phases = self._decide_phases(surplus_w, now)
            current = self._current_for(surplus_w, phases)
            reicht_pv = surplus_w >= self.cfg.min_current_a * VOLT * phases
            zusatz = "" if reicht_pv else " (Minimum aus Netz)"
            # Trägt die PV das Minimum nicht, kommt es bewusst aus dem Netz —
            # nicht aus der Hausbatterie, die sonst ins Auto entladen würde.
            return self._charge(current, phases, f"PV+Min: {current} A {phases}p{zusatz}",
                                netz_gewollt=not reicht_pv)

        # Nur-PV (Default) und PV+Batterie teilen sich die Zustandsmaschine mit
        # Ein-/Ausschalt-Hysterese (Spec §4.1). Der einzige Unterschied ist das
        # Budget, das die Regelschleife hereingibt: in PV+Batterie steckt die
        # Entladeleistung der Hausbatterie mit drin. Genau daher kommt die
        # Zusage „ohne Netzbezug" — geregelt wird gegen das, was der Standort
        # ohne Netz liefern kann, und die bekannte Abschalthysterese greift
        # unverändert, sobald auch das nicht mehr reicht.
        batt_freigabe = mode == "PV+Batterie" and batt_verfuegbar
        if mode != "PV+Batterie":
            label = "Nur-PV"
        elif batt_verfuegbar:
            label = "PV+Batterie"
        else:
            label = "PV+Batterie (Batterie-Reserve erreicht, nur PV)"

        was_charging = self.state in (ChargeState.LADEN_1P, ChargeState.LADEN_3P)
        if was_charging:
            # Reihenfolge ist entscheidend (Issue #7): erst die Phasenzahl
            # nachführen, dann gegen deren Minimum prüfen. Andersherum wurde
            # gegen das 1p-Minimum (1,4 kW) getestet, obwohl 3p-Ladung 4,1 kW
            # braucht — die Ladung lief also weiter und holte sich bis zu
            # 2,7 kW aus dem Netz, ohne dass die Abschaltbedingung je wahr wurde.
            phases = self._decide_phases(surplus_w, now)
            minimum = self._min_leistung_w(phases)
            if self._held("disable", surplus_w < minimum, now) >= timedelta(
                seconds=self.cfg.disable_delay_s
            ):
                self.state = ChargeState.PAUSIERT
                self._since.pop("enable", None)
                return ChargeCommand(False, 0, phases, self.state,
                                     f"{label}: kein Überschuss mehr (pausiert)")
            current = self._current_for(surplus_w, phases)
            fehlt = minimum - surplus_w
            zusatz = "" if fehlt <= 0 else f" (noch {fehlt / 1000:.1f} kW aus dem Netz, Rückfall läuft)"
            return self._charge(current, phases, f"{label}: {current} A {phases}p{zusatz}",
                                batt_freigabe=batt_freigabe)

        # nicht ladend → Einschalt-Hysterese prüfen
        if self._held("enable", surplus_w >= self._enable_w(), now) >= timedelta(
            seconds=self.cfg.enable_delay_s
        ):
            phases = self._decide_phases(surplus_w, now)
            current = self._current_for(surplus_w, phases)
            return self._charge(current, phases, f"{label}: {current} A {phases}p (Start)",
                                batt_freigabe=batt_freigabe)
        self.state = ChargeState.VERBUNDEN
        return ChargeCommand(False, 0, self.phases, self.state,
                             f"{label}: warte auf ausreichenden Überschuss")
