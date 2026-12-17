# Škoda-Umstellung: von `myskoda` auf die offizielle Škoda-API

Stand: 2026-12-17 · Status: **umgesetzt in v0.23.0** (Weg B), am Pi noch nicht nachgewiesen

## Auslöser

Seit Anfang Dezember 2026 liest der Škoda-Adapter nicht mehr. Im Add-on-Log steht
bei jedem Tick:

```
skoda: liest nicht — JSONDecodeError: unexpected character, expected a JSON value: line 1 column 1 (char 0)
skoda: liest nicht — AuthorizationFailedError
```

Die MySkoda-Integration in Home Assistant (HACS, `homeassistant-myskoda`) steht
gleichzeitig auf `setup_error` / „could not authenticate". Beide hängen an
derselben Bibliothek `myskoda`.

**Ursache:** Škoda hat eine offizielle, öffentliche API veröffentlicht
(<https://public.api.connect.skoda-auto.cz/docs>) und sperrt die bisherige,
inoffizielle App-API für Drittprogramme. Die Maintainer von `myskoda` und
`homeassistant-myskoda` haben das Projektende angekündigt (letzte Versionen
2.17.3 / 1.36.3 vom 08.11.2026, „End of Life Announcement"). Der Fehlerbericht
dazu ist [myskoda#688](https://github.com/skodaconnect/myskoda/issues/688); die
Antwort der Maintainer dort: auf die Core-Integration umsteigen. Neu einloggen
oder Version pinnen hilft nicht.

**Folge im EMS:** Fail-Safe E3 greift wie spezifiziert — Betrieb unverändert,
aber `soc_fahrzeug` fehlt bzw. fällt auf die Wallbox zurück. Damit rechnen
Garantieladung (§4.3) und Zielladung (§3) ohne echten Fahrzeug-SoC.

## Was es neu gibt

| | Offizielle Škoda-API | HA-Core-Integration `skoda` |
|---|---|---|
| Zugang | `X-API-Key`, Key in der MyŠkoda-App (Profil → Smart Home), **je Fahrzeug**, läuft ab | derselbe API-Key + VIN, seit HA 2026.11 (Leo: 2026.12.2 ✅) |
| Ratenlimit | **20 Anfragen/Stunde je VIN** (laut Doku „nicht final"), 429 + `Retry-After` | pollt alle 5 min = 12/h |
| SoC | `GET /api/v1/vehicles/{vin}` → `charging` | Sensor „Battery state of charge" (%) |
| Weitere Werte | Ladestatus, Stecker, Ladeleistung, Reichweite | Charging state, Charge type, Charging cable, Ladeleistung, Reichweite |
| Steuern | Laden start/stop, Ladelimit, Lademodus, Ladestrom, Ladeprofile | Switch „Charging", Number „Charge limit" (50–100 %, 10er-Schritte) |
| Nutzung | „Personal use only" — privates Heim-EMS ist abgedeckt | — |
| Python | [`skoda-public-api`](https://pypi.org/project/skoda-public-api/) (MIT, v1.6.0, aktiv) | — |

## Entscheidung: SoC über Home Assistant lesen, nicht direkt aus der Cloud

**Empfehlung: Weg B.** Gleiches Muster wie bei der Wärmepumpe (`devices/vaillant.py`):
Die Cloud hängt bereits in Home Assistant, das EMS liest die Entity über die
HA-REST-API mit dem `SUPERVISOR_TOKEN`.

| | A: eigener Client mit `skoda-public-api` | **B: Entity aus HA lesen** |
|---|---|---|
| Ratenlimit | teilt sich die 20/h je VIN mit der HA-Integration (12/h) → für das EMS bleiben **8/h**, ein Fehlerfall frisst das Budget beider | **keine zusätzliche Cloud-Anfrage** |
| Zugangsdaten im Add-on | API-Key + VIN in den Add-on-Optionen | keine (Supervisor-Token ist schon da) |
| Neue Abhängigkeit | `skoda-public-api`, `pydantic` | keine — `myskoda` fällt ersatzlos weg |
| Key-Ablauf | zweimal pflegen (HA + EMS) | einmal, in HA (Re-Auth-Dialog) |
| Frische | wie HA, max. alle 7–8 min | 5 min (HA-Poll), Spec §1 fordert ≤ 5 min ✅ |
| Abhängigkeit von HA | nein | ja — aber E3 sagt ohnehin „Betrieb unverändert" |

Das Argument, das entscheidet, ist das Ratenlimit: Der bisherige Adapter hat
**bei jedem 10-s-Tick** gefragt (360/h). Mit 20/h je Fahrzeug ist ein eigener
Client neben der HA-Integration nur mit hartem Drosseln machbar, und beide
würden sich gegenseitig das Kontingent wegnehmen. Weg A bleibt die Rückfallebene,
falls HA einmal nicht mehr Teil der Architektur sein soll (ADR-004).

## Umsetzung (Weg B)

### Leo (einmalig, in App und HA)

1. **MyŠkoda-App → Profil → Smart Home:** API-Key für den Enyaq erzeugen. Der Key
   wird **nur einmal** angezeigt.
2. **HA → Einstellungen → Geräte & Dienste → Integration hinzufügen → „Škoda":**
   API-Key + VIN eintragen.
3. Danach die **alte MySkoda-Integration (HACS) entfernen** — sie kommt nicht
   wieder, und ihr Fehlerzustand erzeugt nur Log-Rauschen. Optional auch das
   HACS-Repository `homeassistant-myskoda` deinstallieren.
4. Entity-ID des SoC-Sensors notieren. ✅ Erledigt 2026-12-17: Integration „Škoda Enyaq“ geladen, alte MySkoda-Integration entfernt, SoC-Entity `sensor.garage_enyaq_battery_state_of_charge` (75 %).

### Code (leo-ems, ein Release — umgesetzt als v0.23.0)

Abweichung vom Plan: `skoda_kabel_entity` entfällt, den Steckerstatus kennt die Wallbox selbst. `skoda_user`/`skoda_password` bleiben für ein Release im Schema (ignoriert), damit die gespeicherten Optionen beim Update gültig bleiben.

1. **`devices/skoda.py` neu:** `SkodaHAAdapter` liest die SoC-Entity über die
   HA-API. Den HA-Zugang (Kandidaten-Suche, Token, Backoff) aus `vaillant.py`
   in ein gemeinsames Modul `devices/ha_api.py` herausziehen statt zu kopieren.
   - Eigener Poll-Takt **60 s** (wie Vaillant), dazwischen den letzten Wert liefern.
   - `unavailable` / `unknown` ⇒ `ConnectionError` (E3), keine 0 melden.
   - `last_update` = `last_reported` bzw. `last_updated` der Entity, **nicht** die
     Lesezeit — sonst sieht ein 3 h alter Cloud-Wert frisch aus und die
     Schätzung aus §4.4 greift nie.
2. **Optionen (`config.yaml`, `factory.py`):** `skoda_user` / `skoda_password`
   raus, neu `skoda_soc_entity` (leer = kein Adapter). Optional
   `skoda_kabel_entity` für den Steckerstatus.
3. **`myskoda` aus `backend/pyproject.toml` entfernen**; `requires-python` kann
   bei 3.13 bleiben (Add-on-Image).
4. **Tests:** SkodaHAAdapter gegen einen HA-Fake (Wert, `unavailable`, veralteter
   Zeitstempel, HA nicht erreichbar); `test_addon_paket.py` prüft, dass kein
   `myskoda` mehr im Paket hängt.
5. **Spec nachziehen:** 02 §1 (Quelle „Škoda-Cloud" → „Škoda-Cloud über HA"),
   §4.4 (Frische aus dem Entity-Zeitstempel), Fail-Safe E3 (auch „HA weg"),
   ADR-004 um die zweite Ausnahme neben Vaillant ergänzen; `05-umsetzungsstand.md`
   REQ-006; CHANGELOG.
6. **Nachweis am Pi:** `/api/v1/diag/devices` zeigt `skoda: ok`, `soc_fahrzeug`
   stimmt mit der MyŠkoda-App überein.

### Bewusst nicht in diesem Schritt

- **Ladelimit am Fahrzeug setzen** über `number.<…>_charge_limit`: wäre möglich
  und würde `hard_limit_ev_max_soc` (80 %) zusätzlich am Auto absichern. Eigenes
  Issue, weil es ein Schreibweg in eine ratenlimitierte Cloud ist.
- **Zielladung/Abfahrtstimer** aus dem Fahrzeug: die HA-Integration bietet dafür
  keine Entität, die Regelliste im EMS bleibt die Quelle.
