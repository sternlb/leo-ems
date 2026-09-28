"""PV-Prognose auswerten — Energie aus der Wattkurve (Spec §6, REQ-041, Issue #8/#20).

Forecast.Solar liefert eine Leistungskurve: stündliche Punkte, dazu je ein
Nullpunkt bei Sonnenauf- und -untergang. Zwischen den Punkten wird linear
interpoliert; Energie ist die Fläche darunter. Außerhalb der Kurve gilt 0 W —
eine Prognose, die nichts über einen Zeitraum sagt, verspricht dort auch nichts.

Reine Funktionen ohne Geräte-Zugriff: Die Regelschleife hält die Prognose, die
Planung fragt hier nach.
"""

from __future__ import annotations

from bisect import bisect_right
from datetime import date, datetime, timedelta

# Auflösung der Integration. Fünf Minuten sind fein genug für eine Kurve mit
# Stundenpunkten und grob genug, um in jedem Tick mitgerechnet zu werden.
SCHRITT = timedelta(minutes=5)
# Zwei Punkte, die weiter auseinander liegen, gehören nicht zur selben Tageskurve
# (etwa der letzte von heute und der erste von morgen). Dazwischen wird nicht
# interpoliert — sonst schiene nachts die Sonne.
MAX_LUECKE = timedelta(hours=3)


Punkte = list[tuple[datetime, float]]


def punkte_aus(watts: dict[str, float] | Punkte) -> Punkte:
    """Wattkurve als sortierte (Zeit, W)-Liste. Einmal umwandeln, oft rechnen:
    die Planung fragt je Tick über hundertmal nach derselben Kurve."""
    if isinstance(watts, list):
        return watts
    punkte = []
    for ts, w in watts.items():
        t = datetime.fromisoformat(ts)
        if t.tzinfo is not None:
            t = t.astimezone().replace(tzinfo=None)
        punkte.append((t, float(w)))
    punkte.sort()
    return punkte


def leistung_w(punkte: Punkte, t: datetime) -> float:
    """Linear interpolierte Leistung zum Zeitpunkt `t`; außerhalb der Kurve 0."""
    if not punkte or t < punkte[0][0] or t > punkte[-1][0]:
        return 0.0
    i = bisect_right(punkte, (t, float("inf")))
    if i >= len(punkte):
        return punkte[-1][1]
    t0, w0 = punkte[i - 1]
    t1, w1 = punkte[i]
    if t1 - t0 > MAX_LUECKE:
        return 0.0
    if t1 == t0:
        return w1
    return w0 + (w1 - w0) * (t - t0) / (t1 - t0)


def energie_wh(
    watts: dict[str, float] | Punkte, von: datetime, bis: datetime,
    grundlast_w: float = 0.0, faktor: float = 1.0,
) -> float:
    """Energie (Wh) zwischen `von` und `bis`.

    Mit `grundlast_w`/`faktor` wird daraus der Teil, der für eine flexible Last
    übrig bleibt: je Zeitpunkt `max(0, P − Grundlast) × Faktor`. Die Grundlast
    wird vor dem Integrieren abgezogen, nicht danach — eine Stunde mit 300 W
    Erzeugung liefert bei 600 W Hauslast nichts fürs Auto, auch wenn der Tag in
    Summe reicht.
    """
    if bis <= von or not watts:
        return 0.0
    punkte = punkte_aus(watts)
    summe = 0.0
    t = von
    while t < bis:
        schritt_ende = min(t + SCHRITT, bis)
        mitte = t + (schritt_ende - t) / 2
        p = max(0.0, leistung_w(punkte, mitte) - grundlast_w) * faktor
        summe += p * (schritt_ende - t).total_seconds() / 3600.0
        t = schritt_ende
    return summe


def tages_kwh(watts: dict[str, float] | Punkte, tag: date) -> float:
    start = datetime.combine(tag, datetime.min.time())
    return round(energie_wh(watts, start, start + timedelta(days=1)) / 1000.0, 1)


def zusammenfassung(prognose: dict | None, now: datetime) -> dict | None:
    """Anzeige fürs Dashboard (REQ-051 „Prognose heute/morgen", Issue #20).

    Je Anlage: kWh heute, davon noch ausstehend, kWh morgen, Spitzenleistung
    heute. Dazu die Summenkurve von heute und morgen als Stundenwerte.
    """
    if not prognose or not prognose.get("watts"):
        return None
    heute, morgen = now.date(), now.date() + timedelta(days=1)
    mitternacht = datetime.combine(morgen, datetime.min.time())

    def anlage(watts: dict[str, float]) -> dict:
        punkte = punkte_aus(watts)
        spitze = max((w for t, w in punkte if t.date() == heute), default=0.0)
        return {
            "heute_kwh": tages_kwh(punkte, heute),
            "rest_heute_kwh": round(energie_wh(punkte, now, mitternacht) / 1000.0, 1),
            "morgen_kwh": tages_kwh(punkte, morgen),
            "spitze_heute_w": round(spitze),
        }

    anlagen = prognose.get("anlagen") or {}
    punkte = punkte_aus(prognose["watts"])
    kurve = [
        {"ts": t.isoformat(timespec="minutes"), "w": round(w)}
        for t, w in punkte if t.date() in (heute, morgen)
    ]
    return {
        "abgerufen": prognose.get("abgerufen"),
        "gesamt": anlage(prognose["watts"]),
        "anlagen": {name: anlage(w) for name, w in anlagen.items()},
        "kurve": kurve,
    }
