"""Die 3D-Hausansicht besteht aus vorgerenderten Bildebenen (Spec 04, Phase 9).

Geprüft wird, was man im Browser erst merkt, wenn die Szene leer oder falsch
gestapelt ist: fehlende Dateien, Ebenen, die nicht ins Add-on-Paket kommen, eine
Stapelreihenfolge im HTML, die nicht zum Manifest passt, und das Asset-Budget
aus EF-022.
"""

import json
import re
import tomllib
from fnmatch import fnmatch
from pathlib import Path

PAKET = Path(__file__).resolve().parents[1] / "leo_ems"
SZENE3D = PAKET / "web" / "assets" / "szene3d"
MANIFEST = json.loads((SZENE3D / "szene3d.json").read_text(encoding="utf-8"))
INDEX = (PAKET / "web" / "index.html").read_text(encoding="utf-8")


def _ebenen_dateien() -> list[Path]:
    return [SZENE3D / MANIFEST["datei"].format(ebene=e, tageszeit=z)
            for z in MANIFEST["tageszeiten"] for e in MANIFEST["reihenfolge"]]


def test_alle_ebenen_liegen_vor():
    fehlend = [p.name for p in _ebenen_dateien() if not p.is_file()]
    assert not fehlend, f"fehlende Bildebenen: {fehlend}"


def test_ebenen_sind_webp():
    for p in _ebenen_dateien():
        kopf = p.read_bytes()[:12]
        assert kopf[:4] == b"RIFF" and kopf[8:12] == b"WEBP", f"{p.name} ist kein WebP"


def test_asset_budget_ef022():
    """≤ 500 KB je Bild, ≤ 1,5 MB für alle drei Tageszeit-Sätze zusammen."""
    groessen = {p.name: p.stat().st_size for p in _ebenen_dateien()}
    zu_gross = {n: g for n, g in groessen.items() if g > 500 * 1024}
    assert not zu_gross, f"über 500 KB: {zu_gross}"
    assert sum(groessen.values()) <= 1.5 * 1024 * 1024


def test_ebenen_kommen_ins_addon_paket():
    """`pip install .` kopiert nur, was package-data nennt — sonst fehlen die
    Ebenen im Image, und die Szene bliebe im Add-on leer, lokal aber nicht."""
    pyproject = tomllib.loads((PAKET.parent / "pyproject.toml").read_text(encoding="utf-8"))
    muster = pyproject["tool"]["setuptools"]["package-data"]["leo_ems"]
    for p in [*_ebenen_dateien(), SZENE3D / "szene3d.json"]:
        rel = p.relative_to(PAKET).as_posix()
        assert any(fnmatch(rel, m) for m in muster), f"{rel} fehlt in package-data"


def test_html_stapelt_in_manifest_reihenfolge():
    """Die Ebenen sind nur korrekt, wenn sie in der gerenderten Reihenfolge liegen
    (PV zuletzt, siehe Manifest). Das HTML muss dieselbe Reihenfolge haben."""
    im_html = re.findall(r'<img class="eb" data-eb="([a-z0-9-]+)"', INDEX)
    assert im_html == MANIFEST["reihenfolge"]


def test_bildpfad_ist_relativ():
    """Unter HA-Ingress liegt das Dashboard unter einem Token-Pfad — ein
    absolutes /assets/… liefe am Add-on vorbei."""
    assert 'const SZENE3D = "assets/szene3d/";' in INDEX
    assert '"/assets/szene3d' not in INDEX
