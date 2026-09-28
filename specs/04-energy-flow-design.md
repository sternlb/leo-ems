# Spec 04 — Energy-Flow-Redesign (Lastverteilungs-Szene v0.3)

**Status:** Phase 1 + 2 abgenommen (2026-07-18, Review Leo: Anker-Positionen korrigiert — Netz rechts, Einfahrt links, WP weit links)
**Datum:** 2026-07-18
**Ersetzt:** 2D-Lastverteilungs-Szene v0.2.2 (Ostansicht + Produktfotos) in `backend/leo_ems/web/index.html`

## Ziel

Die Lastverteilungs-Szene im HA-Sidebar-Dashboard wird komplett neu gestaltet:
**Hybrid-Design** aus cinematischem, KI-generiertem Hintergrundbild (Higgsfield,
Haus nach Bauplan) und einer strikt im Basel-AI-Branding gehaltenen funktionalen
Ebene (Live-Energieflüsse, Werte, Interaktion). Vorgehen: Spec-Driven — dieses
Dokument durchläuft die Phasen Requirements → Design-Spec → Design-Exploration
(Higgsfield-Varianten) → Implementierung → Validierung.

## Interview-Ergebnisse (2026-07-18, Runde 1+2)

| Frage | Entscheidung |
|---|---|
| Scope | Komplett-Redesign, alte Szene wird ersetzt |
| Stil | Hybrid: Higgsfield-Hintergrund + Basel-AI-Branding für alles Funktionale |
| Medium | Statisches Hintergrundbild (kein Video-Loop) |
| Zielgeräte | Desktop (HA-Sidebar) **und** Wand-Tablet (Dauerbetrieb) **und** Handy (App, Hochformat) |
| Knoten | PV getrennt (E3DC + Sungrow), Batterie mit SoC, Wallbox + Enyaq, Wärmepumpe, restlicher Hausverbrauch |
| Infodichte | kW-Wert an jedem aktiven Fluss, inaktive Flüsse ohne Wert |
| Hausmotiv | Nach Bauplan/Foto — Leos reales Haus erkennbar |
| Interaktion | Tap/Klick auf Knoten öffnet Detail-Panel |

## Requirements (EF-Katalog)

### A — Inhalt & Knoten

| ID | Requirement | MoSCoW |
|---|---|---|
| EF-001 | Die Szene zeigt als Knoten: PV E3DC, PV Sungrow (getrennt), E3DC-Batterie mit Live-SoC, Netzanschluss (Bezug/Einspeisung), Wallbox + Enyaq, Wärmepumpe, restlicher Hausverbrauch. | Must |
| EF-002 | Jeder **aktive** Energiefluss trägt seinen Live-Wert in kW direkt an der Flusslinie. Inaktive Flüsse sind dezent sichtbar, aber ohne Wert. | Must |
| EF-003 | Flussrichtung ist über die Animationsrichtung erkennbar. Farbcode konsistent zum Bestand: Bezug rot, Einspeisung grau, Batterie gelb, PV/Laden lime. | Must |
| EF-004 | Wallbox-Knoten zeigt: Fahrzeug verbunden/getrennt, Ladezustand, 1p/3p-Status. | Must |
| EF-005 | Sungrow erscheint bis zur Inbetriebnahme (Ende 2026) als vorbereiteter Knoten (0 W / „geplant"), ohne die Szene zu stören. | Must |

### B — Interaktion

| ID | Requirement | MoSCoW |
|---|---|---|
| EF-010 | Tap/Klick auf einen Knoten öffnet ein Detail-Panel: Wallbox → Phasen-Diagnose mit Klartext-Grund (`phasen_info`), Batterie → SoC/Leistung/Reserve, PV → Werte je Anlage + Forecast, WP → Status. | Must |
| EF-011 | Detail-Panels funktionieren per Touch (Tablet/Handy) und Maus (Desktop). | Must |
| EF-012 | Schnellaktionen direkt am Knoten (z. B. Lademodus wechseln). | Won't (v0.3) — Einstellungen bleiben im Einstellungs-Tab |

### C — Stil & Assets

| ID | Requirement | MoSCoW |
|---|---|---|
| EF-020 | Hintergrund: **ein statisches, cinematisches Bild** (Higgsfield-generiert) von Leos Haus nach Bauplan — Satteldach, Giebel Süd/Nord, PV auf der Ost-Dachfläche (2×5 Module), Einfahrt mit Lademöglichkeit, WP an der Ostseite. | Must |
| EF-021 | Funktionale Ebene strikt im Basel-AI-Branding: Deep Forest + Lime, scharfe 2px-Kanten, Space Grotesk/Inter/Space Mono (vgl. `docs/app-design.md`). | Must |
| EF-022 | Asset-Budget: Hintergrundbild ≤ 500 KB (WebP), alle Assets zusammen ≤ 1 MB, lokal im Add-on gebündelt (LAN-only, keine externen Requests). | Must |
| EF-023 | Tageszeitabhängige Bildvarianten (Tag/Dämmerung/Nacht nach Sonnenstand). | Should (hochgestuft 2026-07-18) |

### D — Responsive & Dauerbetrieb

| ID | Requirement | MoSCoW |
|---|---|---|
| EF-030 | Die Szene funktioniert auf Desktop-Browser (HA-Sidebar, quer), Wand-Tablet (Dauerbetrieb) und Handy (Hochformat). Auf Handy darf das Layout umbrechen/stapeln. | Must |
| EF-031 | Dauerbetriebstauglich: ruhige Animationen, `prefers-reduced-motion` wird respektiert (Animationen aus, Zustand bleibt ablesbar). | Must |
| EF-032 | Performance: flüssig auf Pi-5-Ingress und Tablet-Browser; SVG/CSS/JS ohne WebGL-Pflicht. | Must |

### E — Technik & Fail-Safe

| ID | Requirement | MoSCoW |
|---|---|---|
| EF-040 | Live-Daten kommen aus der bestehenden API v1 (Status-Endpoint); die Flüsse sind datengetrieben in SVG/CSS/JS — kein vorgerendertes Video für die Datenvisualisierung. | Must |
| EF-041 | Fehlende/ausgefallene Geräte werden in der Szene sichtbar gemacht (Knoten gedimmt + „offline"), konsistent zur Fail-Safe-Matrix in Spec 02. | Must |
| EF-042 | Die Android-App übernimmt die Szene perspektivisch (gleiches Datenmodell); v0.3 liefert nur das Web-Dashboard. | Should |

## Spezifikation (Phase 2)

### §1 Aufbau & Layout-Zonen

Die Szene besteht aus zwei Ebenen:

1. **Hintergrund-Ebene:** statisches Higgsfield-Bild (Ostansicht des Hauses,
   §6). Es wird per `object-fit: cover` skaliert; alle Knoten-Anker sind als
   **relative Koordinaten (% des Bildes)** definiert, damit Overlay und Bild bei
   jeder Viewport-Größe deckungsgleich bleiben.
2. **Funktions-Ebene (SVG-Overlay):** Knoten-Chips, Flusslinien, Werte —
   strikt Basel-AI-Branding (EF-021).

**Knoten-Anker im Bild** (Ostansicht):

| Knoten | Position im Motiv |
|---|---|
| PV E3DC | Ost-Dachfläche des Hauses (2×5 Module) |
| PV Sungrow | Garagendach (bis Inbetriebnahme gedimmt, Badge „geplant") |
| Batterie (E3DC) | Hauswand/Keller-Bereich, Chip mit SoC-Füllbalken |
| Netz | Bildrand rechts (Anschlusspunkt/Mast) |
| Wallbox + Enyaq | Einfahrt links; Auto nur sichtbar wenn verbunden |
| Wärmepumpe | Ostseite des Hauses (Außeneinheit) relativ weit links |
| Hausverbrauch | zentral am Haus (Chip „Haus") |

**Responsive-Verhalten (EF-030):**

- **Desktop / Tablet quer (≥ 768 px):** volle Szene, Bild 16:9, Overlay wie oben.
- **Handy hoch (< 768 px):** Schema-Modus — das Bild wird schmaler Header
  (Anschnitt Hausmitte), darunter stapeln die Knoten als vertikale Liste
  mit denselben Chips, Flüssen (vertikale Linien) und Werten. Gleiche
  Datenlogik, anderes Layout.

### §2 Daten-Mapping (API v1 `/api/v1/status`)

| Statusfeld | Element | Regel |
|---|---|---|
| `p_pv_e3dc_w` | Fluss PV-E3DC → Haus | aktiv ab Schwelle, Wert am Fluss |
| `p_sungrow_w` | Fluss PV-Sungrow → Haus | bis Inbetriebnahme immer 0 → Knoten gedimmt „geplant" (EF-005) |
| `p_netz_w` | Fluss Netz ↔ Haus | > +50 W: Bezug (rot, Richtung → Haus); < −50 W: Einspeisung (grau, Richtung → Netz); dazwischen inaktiv |
| `p_batterie_w` | Fluss an der Batterie | Vorzeichen bestimmt **Verlauf und Richtung** (§2.1), gelb |
| `soc_batterie` | SoC-Füllbalken im Batterie-Chip | 0–100 %, numerisch daneben |
| `p_wallbox_w` | Fluss Haus → Wallbox | lime, Wert am Fluss |
| `laedt`, `phasen`, `strom_a` | Wallbox-Chip | Badge „1p/3p · x A" nur wenn `laedt` |
| `soc_fahrzeug` | Enyaq-Chip | SoC-Badge; `null` → Auto ausgeblendet/getrennt |
| `p_haus_w` | Hausverbrauch-Chip | enthält die WP, solange kein MyVaillant-Adapter liefert (Hinweis im Panel) |
| `phasen_info` | Detail-Panel Wallbox | Klartext-Grund, Entprellungs-Fortschritt, Sperr-Countdown |
| `grund`, `modus` | Kopfzeile der Szene | Klartext-Status wie bisher |
| `entladesperre` | Batterie-Chip | Schloss-Badge wenn aktiv |
| `garantieladung` | Wallbox-Chip | Badge „Garantie" wenn aktiv |

**Wertformat:** Flüsse ≥ 1000 W als `x,y kW` (eine Nachkommastelle), 50–999 W
als `xxx W`, darunter gilt der Fluss als inaktiv (keine Linie, kein Wert) —
50-W-Schwelle mit Hysterese gegen Flackern.

#### §2.1 Flussverlauf und Richtung (v0.6.1)

Jeder Fluss ist eine Kurve **von der Quelle zur Senke** — die Richtung steckt in
der Kurve selbst, nicht in der Animation. Perlen, Leuchtsaum und Richtungspfeil
laufen dadurch zwangsläufig richtig herum (EF-003). Quelle und Senke je nach
Vorzeichen:

| Fluss | Bedingung | Verlauf |
|---|---|---|
| PV E3DC / PV Sungrow | immer | Anlage → Haus |
| Wallbox | immer | Haus → Wallbox (die Wallbox ist reiner Verbraucher) |
| Netz | `p_netz_w` ≥ 0 (Bezug) | Netz → Haus |
| Netz | `p_netz_w` < 0 (Einspeisung) | Haus → Netz |
| Batterie | `p_batterie_w` > 0 **und** PV läuft | **PV → Batterie** (der Strom nimmt den Weg, den er real nimmt) |
| Batterie | `p_batterie_w` > 0 **ohne** PV | Haus → Batterie (z. B. Netzladung) |
| Batterie | `p_batterie_w` < 0 | Batterie → Haus (entladen) |

Der Bogen PV → Batterie weicht nach links aus, sonst liefe er quer durch den
Haus-Chip. Bei `prefers-reduced-motion` sitzt auf der Kurvenmitte ein
Richtungspfeil in der Flussfarbe (EF-031) — ohne laufende Perlen wäre die
Richtung sonst nicht ablesbar.

### §3 Knoten-Zustände

| Knoten | Zustände |
|---|---|
| PV (je Anlage) | erzeugt (Fluss + Wert) · Ruhe (gedimmt) · **geplant** (Sungrow, Badge) · offline (EF-041) |
| Batterie | lädt · entlädt · Ruhe · Entladesperre (Schloss) · offline → **Szene zeigt Warnbanner** (E3DC weg = Fail-Safe E1, Spec 02) |
| Netz | Bezug · Einspeisung · ausgeglichen |
| Wallbox | kein Fahrzeug · verbunden, wartet (mit Klartext-Grund) · lädt (1p/3p, A, kW) · Garantieladung · offline |
| Enyaq | getrennt (ausgeblendet) · verbunden (SoC, Limit) · SoC unbekannt (`soc_fahrzeug: null` bei verbundenem Kabel → „SoC —") |
| Wärmepumpe | **vorbereitet** (Stufe 2, keine Live-Daten — gedimmt, Badge „Stufe 2") · später: läuft/Ruhe |
| Haus | immer aktiv, Wert = `p_haus_w` |

Offline-Darstellung (EF-041): Knoten gedimmt + „offline"-Badge, zugehörige
Flüsse aus; konsistent zur Fail-Safe-Matrix (Škoda/Forecast weg → nur Badge,
Betrieb normal; Sungrow weg → Werte 0).

### §4 Detail-Panels (EF-010)

Tap/Klick auf Knoten öffnet ein Panel (Overlay-Karte im Branding, Schließen per
X/Tap außerhalb, ESC am Desktop):

| Knoten | Panel-Inhalt |
|---|---|
| Wallbox | Phasen-Diagnose komplett: `phasen_info` (Klartext-Grund, Entprellungs-Fortschrittsbalken 60/180 s, 10-min-Sperre mit Countdown), Modus, Strom, Garantiestatus |
| Batterie | SoC, Lade-/Entladeleistung, Reserve-Einstellung (nur Anzeige), Entladesperre mit Rest-TTL |
| PV | Werte je Anlage (E3DC / Sungrow), Forecast.Solar-Prognose heute |
| Enyaq | SoC, Fahrzeug-Limit, aktive Laderegel (nächste Abfahrt + Mindest-SoC) |
| WP | Status „Stufe 2 — Steuerung folgt nach MyVaillant-Praxistest" |
| Haus | `p_haus_w` + Hinweis, dass WP enthalten ist; Bilanzformel |
| Netz | aktueller Bezug/Einspeisung, Tageszähler (sofern Store-Daten da) |

### §5 Animation & Dauerbetrieb

- Flusslinien: gerichtete Strichanimation wie bisher (`dash`), Geschwindigkeit
  in 3 Stufen nach Leistungshöhe (< 1 kW langsam, 1–5 kW mittel, > 5 kW schnell).
- `prefers-reduced-motion`: alle Animationen aus, aktive Flüsse als
  durchgezogene Linie mit Richtungspfeil (EF-031).
- Keine Dauer-Glow/Pulse-Effekte großflächig (Einbrennschutz Wand-Tablet);
  statische dunkle Flächen dominieren.

**Ergänzung v0.5.0 (Leo, 2026-07-25): Zustandsanimationen im Hintergrund.**
Die Szene bewegt sich jetzt zusätzlich zu den Flusslinien. Alle drei Abläufe
hängen an Klassen auf `.scene`, die `updateScene()` aus dem Status setzt —
die Choreografie selbst steht im CSS, damit sie ohne JS-Timer auskommt.

| Klasse | Auslöser | Ablauf |
|---|---|---|
| `auto-da` | `fahrzeugDa(st)` (Enyaq an der Wallbox) | Torblatt fährt 0,9 s im `clipPath` nach oben, danach rollt der Enyaq 1,5 s ein Stück heraus (0,90 → 1,0 Skalierung, −13 px → 0, Ursprung Radaufstandspunkt) und bleibt stehen |
| `pv-an` | `p_pv_e3dc_w` über der 50-W-Hysterese und E3DC online | Modulfeld glimmt lime auf (6 s Atmen), Glanzband wandert alle 5,5 s darüber, 4 Modulecken funkeln versetzt |
| `wp-an` (+ `wp-boost`) | `st.wp.laeuft` (bzw. WW-/HK-Boost) | Lüfterrad dreht, 2,6 s/Umdrehung, im Boost 1,2 s |

Zum Einbrennschutz: das PV-Leuchten ist per `clipPath#clipPV` **exakt auf die
Modulflächen** begrenzt (kein Flächen-Glow über Dach oder Fassade) und in der
Deckung gekappt (max. 0,55 × `--pv-i`), damit die Module Module bleiben. Die
Intensität `--pv-i` skaliert 0,35 (50 W) → 0,95 (ab ~6 kW). Bei
`prefers-reduced-motion` sind alle drei Abläufe aus; die Zustände (Tor offen,
Auto da, Module hell) bleiben statisch ablesbar.

Das dafür nötige Statusfeld `wp.laeuft` kommt aus `HeatPumpController._laeuft()`
und wird **nur aus gelesenen Sensoren** abgeleitet (`hk_zustand`,
`ww_sonderfunktion`) — nicht aus einem gewünschten Boost, der im
Beobachtungsmodus gar nicht gesendet wird.

**Ergänzung v0.6.0 (Leo, 2026-07-25): Tiefe statt Strichzeichnung.** Vier
Effekte, die aus der flachen Ansicht einen Raum machen — bewusst *ohne*
WebGL/three.js (das Add-on liefert eine einzige HTML-Datei ohne Build-Schritt
aus) und ohne isometrische Neuzeichnung (die würde alle Anker aus §1 ungültig
machen). Die Kacheln unter der Szene bleiben auf Leos Entscheidung flach —
das Basel-AI-Branding ist bewusst scharfkantig.

1. **Plastik durch Licht und Schatten.** Fassade und Garagenfront bekommen
   einen Querverlauf (`#fassade`), unter der Traufe und am Wandfuß liegen
   Verlaufsbänder (`#traufe`, `#wandfuss`), jede Fenster- und Türöffnung eine
   dunkle Laibungskante oben und links. Auf dem Boden liegen weich gezeichnete
   Schlagschatten (`#schatten`, `feGaussianBlur`), deren Pfade `updateLicht()`
   aus dem Sonnenstand baut.
2. **Parallax-Tiefe.** Acht Ebenen im Hintergrund-SVG tragen ihre Tiefe als
   `data-d` (0,12 Netzmast … 0,85 Boden). Zeigerbewegung über der Szene bzw.
   `deviceorientation` am Tablet verschiebt sie um bis zu ±9 px — **nur
   waagerecht**, damit unten nie eine Lücke aufreißt; Boden und Horizontlinie
   sind dafür über den Bildrand hinaus gezeichnet.
3. **Flüsse als Röhren.** Statt einer Punktlinie liegen vier Pfade auf
   derselben Kurve: Schattenkern (dunkel, 7,5 px), Röhrenkörper (Flussfarbe,
   5 px), weicher Leuchtsaum (8 px, `blur(2.5px)`) und die laufenden
   Ladungsperlen (3,2 px). Alle vier teilen Zustand und Tempoklasse.
4. **Tageszeit-Licht (EF-023, jetzt umgesetzt).** `sonnenstand()` rechnet rein
   lokal — Sonnenauf-/-untergang als Jahresmittel, Azimut Nordost → Süd →
   Nordwest. Weil links im Bild Norden liegt und der Blick nach Westen auf die
   **Ost**fassade geht, folgt daraus dreierlei: die Schattenrichtung kippt über
   den Tag (morgens nach rechts, mittags nach links), die Schattenlänge wächst
   bei tiefem Stand, und die Ostfassade ist **nur vormittags** besonnt
   (`--fassade-licht`, ab Mittag null). Der Himmelsverlauf schaltet zwischen
   Nacht / Dämmerung / Tag, ein Nachtschleier kühlt die ganze Szene ab, je
   tiefer die Sonne steht. Bewusst **helle Nachtfarben** (#B4C3D3 → #9FB2C4)
   statt eines echten Nachthimmels: das Dashboard ist für die HA-Einbettung
   auf die helle Palette festgelegt, und die weißen Chips müssen lesbar bleiben.

### §6 Higgsfield-Asset-Spezifikation (Phase 3)

- **Referenz:** `docs/referenz/HausAnsichten.pdf` — Bauplan-Ansichten M 1:100
  (Ost/West/Nord/Süd). Für die Bildgenerierung wird die **Ostansicht** als
  Leitgeometrie genutzt; Nord-/Südansicht liefern die Giebelform.
- **Motiv (aus den Ansichten):** zweigeschossiges Einfamilienhaus, Satteldach
  mit Giebeln Süd/Nord (Traufseiten Ost/West), helle Putzfassade; an der
  Nordseite ein eingeschossiger Anbau mit Flachdach (Garage) — künftiger
  Sungrow-Standort; PV 2×5 Module auf der Ost-Dachfläche; Einfahrt vor der
  Garage (Wallbox/Enyaq-Anker); WP-Außeneinheit an der Ostseite.
  Kamera: Ostansicht, leicht erhöht und minimal seitlich versetzt (kein
  strenges Ortho — cinematische Tiefe, aber Fassade voll sichtbar).
- **Stimmung:** cinematisch, dunkel-ruhig (Dämmerung als Leitvariante), damit
  die Lime/Deep-Forest-Overlays kontrastieren; keine Menschen, keine Texte im Bild.
- **Varianten (EF-023 Should):** Tag / Dämmerung / Nacht, identische Kamera
  und Geometrie (gleiche Anker-Koordinaten für alle drei!), Wechsel nach
  Sonnenstand (Forecast/Uhrzeit, lokal berechnet).
- **Format:** 16:9 quer, Export als WebP ≤ 500 KB pro Variante; 3 Varianten
  gesamt ≤ 1,2 MB → **Anpassung EF-022:** Asset-Budget gesamt ≤ 1,5 MB bei
  3 Tageszeit-Varianten (Einzelbild-Grenze bleibt 500 KB).
- **Prozess:** 2–3 Kompositions-Varianten generieren → Leo wählt → Feinschliff
  → Anker-Koordinaten vermessen → in `web/assets/` einchecken.

### §7 Abnahmetests

| Test | Szenario | Erwartung |
|---|---|---|
| T-EF-1 | PV 3,2 kW, Wallbox lädt 2,4 kW 1p, Batterie lädt 0,6 kW | drei lime/gelbe Flüsse mit Werten „3,2 kW / 2,4 kW / 600 W", Wallbox-Badge „1p · 10 A" |
| T-EF-2 | Einspeisung −1,5 kW | grauer Fluss Haus → Netz „1,5 kW", kein Bezugsfluss |
| T-EF-3 | Tap auf Wallbox bei wartendem Fahrzeug | Panel mit Klartext-Grund + Entprellungs-Fortschritt sichtbar |
| T-EF-4 | `prefers-reduced-motion` aktiv | keine Animation, aktive Flüsse mit Richtungspfeil ablesbar |
| T-EF-5 | Viewport 375 px hoch | Schema-Modus: alle Knoten + Werte ohne horizontales Scrollen |
| T-EF-6 | E3DC-Adapter getrennt | Warnbanner + Batterie/PV-E3DC offline-gedimmt (Fail-Safe E1) |
| T-EF-7 | `soc_fahrzeug: null` bei verbundenem Kabel | Enyaq-Chip „SoC —", kein JS-Fehler |
| T-EF-8 | Asset-Prüfung | Hintergrund-WebP ≤ 500 KB/Bild, gesamt ≤ 1,5 MB, keine externen Requests |
| T-EF-9 | Fahrzeug steckt an (v0.5.0) | Torblatt fährt hoch (nach 0,9 s auf −104 px), danach rollt der Enyaq heraus und steht nach ~2,4 s |
| T-EF-10 | PV 4,8 kW vs. 600 W vs. 0 W (v0.5.0) | `--pv-i` ≈ 0,83 / 0,41 / 0 — Leuchten und Schimmer nur auf den Modulflächen |
| T-EF-11 | `wp.laeuft` true/false (v0.5.0) | Lüfterrad dreht bzw. steht; im Boost 1,2 s statt 2,6 s pro Umdrehung |
| T-EF-12 | Zeiger an den linken/rechten Rand der Szene (v0.6.0) | Ebenen verschieben sich gestaffelt (Boden ±6,9 px, Netzmast ±1,0 px), an keinem Bildrand entsteht eine Lücke; `pointerleave` stellt alles zurück |
| T-EF-13 | Uhrzeit 6:30 / 9:00 / 15:00 / 23:00 (v0.6.0) | Schatten lang nach rechts / kurz / nach links / keine; Ostfassade nur vormittags besonnt; Himmel Dämmerung → Tag → Tag → Nacht |
| T-EF-14 | `prefers-reduced-motion` mit den v0.5/0.6-Effekten | kein Parallax, kein Torablauf, kein Schimmer, kein Lüfter — Tor-, Auto- und PV-Zustand bleiben statisch ablesbar |
| T-EF-15 | Batterie lädt 600 W bei PV 3,2 kW (v0.6.1) | gelber Fluss **PV → Batterie** (nicht durch den Haus-Chip), Perlen laufen zur Batterie |
| T-EF-16 | Batterie entlädt −1,8 kW, Netzbezug 400 W (v0.6.1) | gelber Fluss **Batterie → Haus**, roter Fluss **Netz → Haus**, beide Perlenrichtungen zum Haus |
| T-EF-17 | Batterie lädt 1,5 kW ohne PV (v0.6.1) | gelber Fluss **Haus → Batterie** (Netzladung) |

## Offene Punkte

- [x] ~~Referenzmaterial Hausmotiv~~ → ✅ `docs/referenz/HausAnsichten.pdf` (Bauplan-Ansichten alle 4 Seiten, 2026-07-18). Hinweis: PDF enthält persönliche Daten (Adresse/Kontakt) — bleibt im privaten Repo, geht **nicht** als Datei an Higgsfield; die Generierung nutzt die Geometrie-Beschreibung in §6 (ggf. zugeschnittener Bildausschnitt ohne Schriftfeld).
- [ ] **Higgsfield-MCP autorisieren** — von Leo erledigt (2026-07-18), Verbindung kam in der laufenden Session aber nicht mehr hoch → Phase 3 in einer **neuen Session** starten und Status prüfen.
- [ ] Kostenrahmen für Higgsfield-Generierungen klären (der Skill sieht Kostenschätzung + Freigabe vor).
- [ ] Netz-Panel-Tageszähler: prüfen, ob der Store die Tagessummen schon hergibt (sonst Could).

## Phasenplan dieses Inkrements

| Phase | Ergebnis | Status |
|---|---|---|
| 1. Design-Requirements | EF-Katalog (dieses Dokument), MoSCoW abgenommen | ✅ abgeschlossen (2026-07-18, EF-023 → Should) |
| 2. Design-Spec | §1–§7: Layout-Zonen, Daten-Mapping, Zustände, Panels, Animation, Asset-Spec, Abnahmetests | ✅ abgenommen (2026-07-18) |
| 3a. Funktions-Ebene-Mockup | Klickbarer HTML-Mockup (Chips, Flüsse, Panels, Schema-Modus) mit Platzhalter-Hintergrund, Dummy-Daten | ✅ abgeschlossen (2026-07-19, mehrere Review-Runden: helles Theme, Garage freistehend mit Tor-Logik, Enyaq frontal, Terrassenüberdachung) |
| 3b. Higgsfield-Exploration | 2–3 Bild-Varianten, Leo wählt | ⏸ zurückgestellt (2026-07-19, Kosten) — der detaillierte SVG-Hintergrund aus 3a ist der Design-Kandidat |
| 4. Implementierung | Neue Szene in `index.html`, Live-Verdrahtung, Tests | ✅ umgesetzt (2026-07-19, v0.3.0): helles Theme fürs ganze Dashboard, Szene mit Live-Mapping §2 inkl. Hysterese, Panels mit `phasen_info`, Schema-Modus; verifiziert am Preview-Server (T-EF-3/5/6/7) |
| 5. Validierung | Real auf Pi/Tablet/Handy, T-EF-1/2 mit echten Flüssen, Release v0.3.0 | 🔵 nächster Schritt: Add-on-Update auf dem Pi |
| 6. Zustandsanimationen | v0.5.0: Torablauf + Enyaq, PV-Leuchten/Schimmer, WP-Lüfter, neue Vaillant-Skizze (+30 %) | ✅ umgesetzt (2026-07-25), T-EF-9/10/11 am Vorschau-Server verifiziert (Desktop 1280×800 + Handy 375×812), 71/71 Tests grün |
| 7. Tiefe / „3D" | v0.6.0: Licht & Schatten, Parallax, Röhren-Flüsse, Tageszeit-Licht (Auswahl Leo, Kacheln bleiben flach) | ✅ umgesetzt (2026-07-25), T-EF-12/13/14 am Vorschau-Server verifiziert |
| 8. Flussrichtung | v0.6.1: Verlauf Quelle → Senke statt fester Kurve zum Haus (§2.1), PV → Batterie beim Laden, Richtungspfeil bei reduzierter Bewegung | ✅ umgesetzt (2026-07-26), T-EF-15/16/17 am Vorschau-Server verifiziert |
| 9. 3D-Exploration | Echtes 3D-Modell (three.js) von Haus + Garage nach Bauplan und den Maßen aus §1: PV-Felder glimmen nach Leistung, Tor öffnet und Enyaq setzt ein, wenn angesteckt, Lime-Schein beim Laden, Tag/Dämmerung/Nacht, PNG-Export. Mockup: `docs/mockups/energy-flow-3d.html`. Enyaq iV 80 als eigenes, detailliertes Modul `docs/mockups/enyaq.js` (Loft nach Herstellermaßen, Crystal Face, Ladeklappe mit Lime-LED) mit Studio-Ansicht `enyaq-3d.html`. **App-Ansicht festgelegt (Leo, 2026-09-28):** statische Kamera von vorn links, leicht erhöht (Garage + Enyaq vorn, Nordgiebel + Ostfassade dahinter); Abstand wird je Seitenverhältnis eingepasst, im Hochformat nur die Gebäude. Freies Drehen nur per Schalter. **WebP-Satz gerendert:** `backend/leo_ems/web/assets/szene3d/` — je Tageszeit Grundbild + transparente Ebenen `enyaq`, `laden`, `pv-haus`, `pv-garage` (1920×1080, 15 Dateien, 266 KB gesamt → EF-022 erfüllt), Manifest `szene3d.json` mit Stapelreihenfolge, Deckkraft-Regeln und Anker-Koordinaten in %. Stapel-Probe gegen Direktrender: max. 5/255 Abweichung. **In `index.html` verdrahtet (2026-09-28):** SVG-Ostansicht ersetzt, Chips neu positioniert, Tageszeit wählt den Bildsatz. Damit entfallen Torablauf, Parallax und SVG-Schatten (T-EF-9, T-EF-12, T-EF-13 gelten nicht mehr; T-EF-10 jetzt als Deckkraft `--pv-d`). Details: `docs/ha-dashboard.md` | 🟡 Entwurf zur Durchsicht (2026-09-28). Offen: Richtung wählen — live-3D (WebGL, widerspricht EF-032, three.js lokal bündeln wegen EF-022) oder 3D nur als Renderquelle für statische WebP-Hintergründe je Zustand |
