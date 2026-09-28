// Škoda Enyaq iV 80 — prozedurales 3D-Modell (three.js), ohne externe Assets.
// Maße nach Herstellerangaben: Länge 4649, Breite 1879 (ohne Spiegel), Höhe 1616,
// Radstand 2765, Spur ~1587 mm, Räder 235/50 R20.
//
// Aufbau: Die Karosserie ist ein Loft aus Querschnitten entlang der Fahrzeuglänge
// (Unterbau bis zur Gürtellinie + Glashaus darüber). Scheinwerfer, Leuchten,
// Verkleidungen und Fenstergrafik sind Materialzonen auf diesem Loft; Grill,
// Kennzeichen, Spiegel, Räder usw. sitzen als eigene Teile darauf.
//
// Koordinaten der Rückgabe-Gruppe: +X = Front, +Y = oben, +Z = rechte Fahrzeugseite,
// Ursprung = Boden unter der Fahrzeugmitte. Intern wird ab der Front gemessen (s).
import * as THREE from "three";
import { RoundedBoxGeometry } from "three/addons/geometries/RoundedBoxGeometry.js";

export const ENYAQ = { laenge: 4.649, breite: 1.879, hoehe: 1.616, radstand: 2.765, spur: 1.587, rad: .372 };
export const FARBEN = {
  "Mondweiß": "#E4E5E0", "Race-Blau": "#1F4E8C", "Graphit-Grau": "#4B5054",
  "Magic-Schwarz": "#0F1113", "Velvet-Rot": "#6E0E1C",
};

const L = ENYAQ.laenge, FA = .865, RA = FA + ENYAQ.radstand, RAD = ENYAQ.rad, BOGEN = .445, SPUR = ENYAQ.spur / 2;
const LACK = 0, SCHWARZ = 1, PLASTIK = 2, GLAS = 3, SCHEINW = 4, DRL = 5, RUECK = 6, CHROM = 7;

// ---------- Profilkurven (s = Abstand ab Front, Meter) -------------------------------
function kurve(pkte) {
  const s = pkte.map(p => p[0]), v = pkte.map(p => p[1]), n = s.length;
  const m = v.map((_, i) => i === 0 ? (v[1] - v[0]) / (s[1] - s[0])
    : i === n - 1 ? (v[n - 1] - v[n - 2]) / (s[n - 1] - s[n - 2])
    : (v[i + 1] - v[i - 1]) / (s[i + 1] - s[i - 1]));
  return x => {
    if (x <= s[0]) return v[0];
    if (x >= s[n - 1]) return v[n - 1];
    let i = 0; while (x > s[i + 1]) i++;
    const h = s[i + 1] - s[i], t = (x - s[i]) / h, t2 = t * t, t3 = t2 * t;
    return (2 * t3 - 3 * t2 + 1) * v[i] + (t3 - 2 * t2 + t) * h * m[i]
      + (-2 * t3 + 3 * t2) * v[i + 1] + (t3 - t2) * h * m[i + 1];
  };
}
// Oberkante Unterbau: Front → Motorhaube → Gürtellinie (steigt nach hinten) → Heckklappe
const OBEN = kurve([[0, .86], [.04, .89], [.12, .91], [.35, .945], [.8, .99], [1.3, 1.04], [1.62, 1.075],
  [2.2, 1.09], [3, 1.11], [3.7, 1.14], [4.15, 1.16], [4.42, 1.155], [4.56, 1.125], [4.62, 1.10], [L, 1.06]]);
// Unterkante ohne Radläufe (Schweller, Stoßfänger)
const SOCKEL = kurve([[0, .34], [.1, .27], [.35, .23], [.8, .215], [3.9, .215], [4.3, .25], [4.52, .32], [L, .40]]);
// halbe Breite in der Draufsicht (gerundete Ecken vorn/hinten)
const BREITE = kurve([[0, .80], [.03, .855], [.1, .9], [.25, .925], [.6, .935], [1.2, .94], [3.9, .94],
  [4.3, .93], [4.5, .905], [4.6, .87], [L, .83]]);
// Schulter-Einzug zur Gürtellinie hin
const EINZUG = kurve([[0, .1], [1.4, .09], [1.8, .075], [L, .075]]);
// Glashaus: Dachlinie + halbe Dachbreite
const G0 = 1.36, G1 = 4.56;
const DACH = kurve([[1.36, 1.05], [1.55, 1.19], [1.8, 1.355], [2.05, 1.49], [2.3, 1.572], [2.7, 1.605],
  [3.4, 1.616], [3.95, 1.605], [4.22, 1.585], [4.32, 1.565], [4.40, 1.50], [4.47, 1.36], [4.53, 1.22], [4.56, 1.15]]);
const DACHBREITE = kurve([[1.36, .82], [1.7, .745], [2.3, .67], [3.2, .645], [4.1, .63], [4.35, .66], [4.56, .74]]);

function unten(s) {
  let b = SOCKEL(s);
  for (const a of [FA, RA]) {
    const d = s - a;
    if (Math.abs(d) < BOGEN) b = Math.max(b, RAD + Math.sqrt(BOGEN * BOGEN - d * d));
  }
  return b;
}

// Halber Querschnitt Unterbau (rechte Seite), von Unterseite-Mitte bis Oberseite-Mitte.
// Punkte: 3 Boden, 4 untere Kante, 6 Flanke, 8 Schulter, 6 Haube/Deck = 27
function schnittUnten(s) {
  const W = BREITE(s), T = OBEN(s), B = unten(s), ins = EINZUG(s), rb = .05;
  const hs = Math.max(.01, Math.min(.13, (T - B - rb) * .5)), cr = s < 1.62 ? .035 : .012;
  const p = [];
  for (let i = 0; i < 3; i++) p.push([(W - rb) * i / 2, B]);
  for (let i = 1; i <= 4; i++) {
    const a = -Math.PI / 2 + Math.PI / 2 * i / 4;
    p.push([W - rb + rb * Math.cos(a), B + rb + rb * Math.sin(a)]);
  }
  const y0 = B + rb, y1 = T - hs;
  for (let i = 1; i <= 6; i++) { const t = i / 6; p.push([W + .006 * Math.sin(Math.PI * t), y0 + (y1 - y0) * t]); }
  for (let i = 1; i <= 8; i++) {
    const th = Math.PI / 2 * i / 8;
    p.push([W - ins + ins * Math.pow(Math.cos(th), .8), y1 + hs * Math.pow(Math.sin(th), .8)]);
  }
  const wt = W - ins;
  for (let i = 1; i <= 6; i++) { const z = wt * (1 - i / 6); p.push([z, T + cr * (1 - (z / wt) ** 2)]); }
  return p;
}
// Halber Querschnitt Glashaus: 8 Flanke, 5 Dachkante, 6 Dach = 19
function schnittGlas(s) {
  const yb = OBEN(s) + .004, yt = Math.max(DACH(s), yb + .002);
  const wb = BREITE(s) - EINZUG(s) - .008, wt = Math.min(DACHBREITE(s), wb);
  const rr = Math.min(.08, (yt - yb) * .45), p = [];
  for (let i = 0; i < 8; i++) { const t = i / 7; p.push([wb + (wt - wb) * t, yb + (yt - rr - yb) * t]); }
  for (let i = 1; i <= 5; i++) { const a = Math.PI / 2 * i / 5; p.push([wt - rr + rr * Math.cos(a), yt - rr + rr * Math.sin(a)]); }
  const wd = wt - rr;
  for (let i = 1; i <= 6; i++) { const z = wd * (1 - i / 6); p.push([z, yt + .03 * (1 - (z / wd) ** 2)]); }
  return p;
}
// z der Karosserieflanke auf Höhe y (für Anbauteile auf der Seite)
function seitenZ(s, y, schnitt = schnittUnten) {
  const p = schnitt(s); let z = 0;
  for (let i = 0; i < p.length - 1; i++) {
    const [z1, y1] = p[i], [z2, y2] = p[i + 1];
    if (y1 !== y2 && (y1 - y) * (y2 - y) <= 0) z = Math.max(z, z1 + (z2 - z1) * (y - y1) / (y2 - y1));
  }
  return z;
}
// Frontneigung: die Frontfläche kippt oben nach hinten (Scherung, klingt bis s = 0,5 m aus)
const RAKE = .2, Y0 = .34;
const scher = (s, y) => RAKE * Math.max(0, y - Y0) * Math.max(0, 1 - s / .5);
const P = (s, y, z) => new THREE.Vector3(L / 2 - s - scher(s, y), y, z);

// ---------- Loft: Stationen → Geometrie mit Materialgruppen, beide Seiten ------------
function loft(stationen, matFn) {
  const n = stationen[0].p.length, S = stationen.length, half = S * n;
  const pos = new Float32Array(half * 6);
  let o = 0;
  for (const seite of [1, -1]) for (const st of stationen) for (const [z, y] of st.p) {
    pos[o++] = L / 2 - st.s - scher(st.s, y); pos[o++] = y; pos[o++] = z * seite;
  }
  const proMat = [];
  for (let i = 0; i < S - 1; i++) for (let j = 0; j < n - 1; j++) {
    const a = i * n + j, b = (i + 1) * n + j, c = (i + 1) * n + j + 1, d = i * n + j + 1;
    const pa = stationen[i].p[j], pc = stationen[i + 1].p[j + 1];
    const A = stationen[i].art, B = stationen[i + 1].art;
    const art = A === B ? A : (A !== "seite" ? A : B);
    const m = matFn((stationen[i].s + stationen[i + 1].s) / 2, (pa[1] + pc[1]) / 2, (pa[0] + pc[0]) / 2, art, j);
    // rechts: (a,d,b)+(d,c,b) zeigt nach außen; links gespiegelt mit umgekehrter Reihenfolge
    (proMat[m] ||= []).push(a, d, b, d, c, b, half + a, half + b, half + d, half + b, half + c, half + d);
  }
  const idx = [], geo = new THREE.BufferGeometry();
  geo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
  proMat.forEach((liste, m) => {
    if (!liste) return;
    geo.addGroup(idx.length, liste.length, m);
    for (const v of liste) idx.push(v);
  });
  geo.setIndex(idx); geo.computeVertexNormals();
  return geo;
}

function canvasTex(w, h, zeichne) {
  const c = document.createElement("canvas"); c.width = w; c.height = h;
  zeichne(c.getContext("2d"), w, h);
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 8;
  return t;
}

// ---------- Fahrzeug bauen ----------------------------------------------------------
export function baueEnyaq({ farbe = FARBEN["Mondweiß"], dach = null, kennzeichen = "NM·EV 80E" } = {}) {
  const lack = new THREE.MeshPhysicalMaterial({ color: farbe, metalness: .45, roughness: .32,
    clearcoat: 1, clearcoatRoughness: .05, envMapIntensity: 1.1 });
  const M = [
    lack,
    new THREE.MeshPhysicalMaterial({ color: "#0B0D0E", metalness: .3, roughness: .12, clearcoat: 1, clearcoatRoughness: .05 }),
    new THREE.MeshStandardMaterial({ color: "#1C1E20", roughness: .78, metalness: 0 }),
    new THREE.MeshPhysicalMaterial({ color: "#070A0C", metalness: .1, roughness: .03, envMapIntensity: .75 }),
    new THREE.MeshPhysicalMaterial({ color: "#1A232A", metalness: .6, roughness: .06, clearcoat: 1, envMapIntensity: 1.8 }),
    new THREE.MeshStandardMaterial({ color: "#DDEBFF", emissive: "#E8F3FF", emissiveIntensity: 1.6, toneMapped: false }),
    new THREE.MeshStandardMaterial({ color: "#5E0A0C", emissive: "#E0141C", emissiveIntensity: .3, roughness: .12, metalness: .3 }),
    new THREE.MeshStandardMaterial({ color: "#D9DDE0", metalness: 1, roughness: .12 }),
  ];
  const dachMat = dach ? new THREE.MeshPhysicalMaterial({ color: dach, metalness: .3, roughness: .15, clearcoat: 1 }) : lack;
  const felgeMat = new THREE.MeshStandardMaterial({ color: "#C9CDD1", metalness: .9, roughness: .22 });
  const felgeDunkel = new THREE.MeshStandardMaterial({ color: "#2A2E32", metalness: .7, roughness: .3 });
  const reifenMat = new THREE.MeshStandardMaterial({ color: "#161718", roughness: .88 });
  const fugeMat = new THREE.MeshBasicMaterial({ color: "#0a0b0c" });
  const rippeMat = new THREE.MeshStandardMaterial({ color: "#8A9197", metalness: .9, roughness: .3,
    emissive: "#EAF4FF", emissiveIntensity: 0 });
  const blinker = new THREE.MeshStandardMaterial({ color: "#6b4a10", emissive: "#FFA31A", emissiveIntensity: .2 });
  const ledLime = new THREE.MeshStandardMaterial({ color: "#2a3a20", emissive: "#A3E635", emissiveIntensity: 0, toneMapped: false });

  const gruppe = new THREE.Group(); gruppe.name = "Enyaq iV 80";
  const add = (m, parent = gruppe) => { m.castShadow = true; m.receiveShadow = true; parent.add(m); return m; };

  // --- Unterbau -------------------------------------------------------------------
  const st = [];
  const s0 = schnittUnten(0), sL = schnittUnten(L);
  const ring = (p, k, cy) => p.map(([z, y]) => [z * k, cy + (y - cy) * k]);
  const cyF = (unten(0) + OBEN(0)) / 2, cyH = (unten(L) + OBEN(L)) / 2;
  const RINGE = [0, .12, .25, .38, .5, .6, .7, .78, .85, .91, .96];
  for (const k of RINGE) st.push({ s: 0, p: ring(s0, k, cyF), art: "front" });
  for (let s = 0; s <= L + 1e-6; s += .015) st.push({ s: Math.min(s, L), p: schnittUnten(Math.min(s, L)), art: "seite" });
  if (st[st.length - 1].s < L) st.push({ s: L, p: sL, art: "seite" });
  for (const k of [...RINGE].reverse()) st.push({ s: L, p: ring(sL, k, cyH), art: "heck" });

  // Nur Unterseite/Radhaus-Decke schwarz. Verkleidungen und Leuchten-Umgriffe sitzen als
  // eigene, der Fläche folgende Bänder darauf — Materialzonen auf dem Loft würden an
  // schrägen Grenzen treppig.
  const matUnten = (s, y, z, art, j) => (art === "seite" && j < 6 ? PLASTIK : LACK);
  add(new THREE.Mesh(loft(st, matUnten), M));

  // Band auf der Karosserieflanke: fn(u, v) → [s, y], folgt der Fläche mit Abstand off
  const band = (fn, mat, off = .003, nu = 60, nv = 4) => {
    for (const sg of [1, -1]) {
      const pos = [], idx = [];
      for (let i = 0; i <= nu; i++) for (let j = 0; j <= nv; j++) {
        const [s, y] = fn(i / nu, j / nv), p = P(s, y, (seitenZ(s, y) + off) * sg);
        pos.push(p.x, p.y, p.z);
      }
      for (let i = 0; i < nu; i++) for (let j = 0; j < nv; j++) {
        const a = i * (nv + 1) + j, b = a + nv + 1, c = b + 1, d = a + 1;
        idx.push(...(sg > 0 ? [a, d, b, d, c, b] : [a, b, d, b, c, d]));
      }
      const g = new THREE.BufferGeometry();
      g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3)); g.setIndex(idx); g.computeVertexNormals();
      const m = add(new THREE.Mesh(g, mat)); m.material.side = THREE.DoubleSide;
    }
  };
  const plastikBand = M[PLASTIK].clone(); plastikBand.side = THREE.DoubleSide;
  for (const a of [FA, RA]) band((u, v) => {                                  // Radlauf-Verkleidung
    const th = Math.PI * u, r = BOGEN + .004 + .052 * v;
    return [a - r * Math.cos(th), RAD + r * Math.sin(th)];
  }, plastikBand, .004, 64, 3);
  const schweller = (sA, sE, yo) => band((u, v) => {
    const s = sA + (sE - sA) * u, yu = unten(s) + .012; return [s, yu + ((typeof yo === "function" ? yo(s) : yo) - yu) * v];
  }, plastikBand, .003, 60, 4);
  schweller(FA + BOGEN + .03, RA - BOGEN - .03, .335);
  schweller(.03, FA - BOGEN - .03, .37);
  schweller(RA + BOGEN + .03, L - .01, s => .42 + .04 * (s - 4.1) / .55);
  const swBand = M[SCHEINW].clone(); swBand.side = THREE.DoubleSide;
  band((u, v) => { const s = .004 + .22 * u; return [s, .75 + .04 * u + (.86 - .006 * u - .75 - .04 * u) * v]; }, swBand, .003, 30, 3);
  const rlBand = M[RUECK]; rlBand.side = THREE.DoubleSide;
  band((u, v) => { const s = 4.53 + (L - .006 - 4.53) * u; return [s, .962 - .004 * u + (1.022 - .962 + .004 * u) * v]; }, rlBand, .003, 24, 3);
  for (const sg of [1, -1]) {                                                 // Tagfahrlicht-Umgriff
    const v = []; for (let s = .01; s <= .2; s += .019) v.push(P(s, .85, (seitenZ(s, .85) + .007) * sg));
    add(new THREE.Mesh(new THREE.TubeGeometry(new THREE.CatmullRomCurve3(v), 20, .0045, 6), M[DRL]));
  }

  // --- Glashaus -------------------------------------------------------------------
  const sg = [];
  for (let s = G0; s <= G1 + 1e-6; s += .015) sg.push({ s: Math.min(s, G1), p: schnittGlas(Math.min(s, G1)), art: "seite" });
  const matGlas = (s, y, z, art, j) => {
    if (j >= 12) return s < 2.30 || s > 4.33 ? GLAS : 8;                    // Frontscheibe / Dach / Heckscheibe
    if (j >= 7) return s < 2.30 ? SCHWARZ : 8;                               // A-Säule / Dachkante
    if (s < 1.80) return SCHWARZ;
    if (s < 2.93) return GLAS;                                               // vordere Tür
    if (s < 3.03) return SCHWARZ;                                            // B-Säule
    if (s < 3.72) return GLAS;                                               // hintere Tür
    if (s < 3.77) return SCHWARZ;
    if (s < 4.08) return GLAS;                                               // Dreiecksfenster
    return LACK;                                                             // D-Säule
  };
  add(new THREE.Mesh(loft(sg, matGlas), [...M, dachMat]));

  // --- Innenliegend: Radhäuser + Unterboden (verhindert Durchblick) ------------------
  for (const a of [FA, RA]) {
    const g = new THREE.CylinderGeometry(BOGEN + .015, BOGEN + .015, 1.74, 32, 1, true, Math.PI / 2, Math.PI);
    g.rotateX(Math.PI / 2);
    const m = new THREE.Mesh(g, M[PLASTIK].clone()); m.material.side = THREE.DoubleSide;
    m.position.set(L / 2 - a, RAD, 0); gruppe.add(m);
  }
  add(new THREE.Mesh(new THREE.BoxGeometry(RA - FA + .2, .5, 1.28), M[PLASTIK])).position.set(L / 2 - (FA + RA) / 2, .5, 0);

  // --- Fenstereinfassung Chrom -------------------------------------------------------
  {
    const pts = [], sa = 1.80, se = 4.08, N = 40;
    for (let i = 0; i <= N; i++) { const s = sa + (se - sa) * i / N, q = schnittGlas(s)[0]; pts.push(P(s, q[1] + .004, q[0] + .006)); }
    for (let j = 1; j <= 7; j++) { const q = schnittGlas(se)[j]; pts.push(P(se, q[1], q[0] + .006)); }
    for (let i = N; i >= 0; i--) { const s = sa + (se - sa) * i / N, q = schnittGlas(s)[7]; pts.push(P(s, q[1] + .004, q[0] + .004)); }
    for (let j = 6; j >= 1; j--) { const q = schnittGlas(sa)[j]; pts.push(P(sa, q[1], q[0] + .006)); }
    for (const seite of [1, -1]) {
      const kurveC = new THREE.CatmullRomCurve3(pts.map(v => new THREE.Vector3(v.x, v.y, v.z * seite)), true, "centripetal");
      add(new THREE.Mesh(new THREE.TubeGeometry(kurveC, 400, .0075, 6, true), M[CHROM]));
    }
  }

  // --- Spaltmaße (Türen, Motorhaube) --------------------------------------------------
  const fuge = (pkte, r = .0023) => {
    for (const seite of [1, -1]) {
      const v = pkte.map(([s, y, dz = 0]) => P(s, y, (seitenZ(s, y) + .0015 + dz) * seite));
      add(new THREE.Mesh(new THREE.TubeGeometry(new THREE.CatmullRomCurve3(v), Math.max(8, v.length * 3), r, 4), fugeMat));
    }
  };
  fuge([[1.43, .33], [1.44, .6], [1.46, .85], [1.48, 1.055]]);                  // Vordertür vorn
  fuge([[2.97, .32], [2.97, .7], [2.975, 1.09]]);                             // Türtrennung
  {
    const b = [[3.80, 1.125], [3.80, .9]];
    const a0 = Math.acos((3.80 - RA) / .50);
    for (let i = 0; i <= 12; i++) { const a = a0 + (Math.PI - a0) * i / 12; b.push([RA + .5 * Math.cos(a), RAD + .5 * Math.sin(a)]); }
    b.push([RA - .5, .32]);
    fuge(b);                                                                   // Hintertür um den Radlauf
  }
  fuge([[1.43, .325], [2.2, .318], [3.13, .318]]);                            // Türunterkante
  for (const seite of [1, -1]) {                                              // Haubenfuge entlang der Kotflügel + Querfuge
    const v = [];
    for (let s = .09; s <= 1.3; s += .05) v.push(P(s, OBEN(s) + .006, (BREITE(s) - EINZUG(s) - .03) * seite));
    add(new THREE.Mesh(new THREE.TubeGeometry(new THREE.CatmullRomCurve3(v), 60, .0022, 4), fugeMat));
  }
  {
    const v = []; const s = 1.3, w = BREITE(s) - EINZUG(s) - .03;
    for (let i = 0; i <= 12; i++) { const z = -w + 2 * w * i / 12; v.push(P(s, OBEN(s) + .012 + .02 * (1 - (z / w) ** 2), z)); }
    add(new THREE.Mesh(new THREE.TubeGeometry(new THREE.CatmullRomCurve3(v), 40, .0022, 4), fugeMat));
  }
  // Scheibenwischer
  for (const [z, len, rot] of [[-.1, .62, .10], [.42, .52, .06]]) {
    const w = add(new THREE.Mesh(new THREE.BoxGeometry(.018, .012, len), M[SCHWARZ]));
    w.position.copy(P(1.42, OBEN(1.42) + .03, z)); w.rotation.y = rot;
  }

  // --- Anbauteile Front (Blick auf +X) --------------------------------------------------
  // Alles in einer Gruppe, die wie die Frontfläche geneigt ist. Lokale Koordinaten:
  // x = Abstand vor der Fläche, y = Höhe über Y0, z = quer.
  const vorn = new THREE.Group(); vorn.position.set(L / 2, Y0, 0); vorn.rotation.z = Math.atan(RAKE); gruppe.add(vorn);
  const addV = m => add(m, vorn);
  const formVorn = (pkte, tiefe, mat, dx = .002, bevel = .004) => {
    const sh = new THREE.Shape(pkte.map(([z, y]) => new THREE.Vector2(-z, y - Y0)));
    const g = new THREE.ExtrudeGeometry(sh, { depth: tiefe, bevelEnabled: bevel > 0, bevelThickness: bevel, bevelSize: bevel, bevelSegments: 2 });
    const m = addV(new THREE.Mesh(g, mat)); m.rotation.y = Math.PI / 2; m.position.x = dx; return m;
  };
  const formHinten = (pkte, tiefe, mat, dx = .002, bevel = .004) => {
    const sh = new THREE.Shape(pkte.map(([z, y]) => new THREE.Vector2(z, y)));
    const g = new THREE.ExtrudeGeometry(sh, { depth: tiefe, bevelEnabled: bevel > 0, bevelThickness: bevel, bevelSize: bevel, bevelSegments: 2 });
    const m = add(new THREE.Mesh(g, mat)); m.rotation.y = -Math.PI / 2; m.position.x = -L / 2 - dx; return m;
  };
  const spiegeln = pk => pk.map(([z, y]) => [-z, y]);

  // Crystal Face: schwarzer Grill-Spiegel mit senkrechten Lamellen, Chromrahmen
  const grill = [[-.50, .815], [.50, .815], [.47, .72], [.43, .64], [-.43, .64], [-.47, .72]];
  formVorn(grill, .012, M[SCHWARZ]);
  for (let i = 0; i < 21; i++) {
    const z = -.42 + .84 * i / 20, yo = .803, yu = .652;
    const r = addV(new THREE.Mesh(new THREE.BoxGeometry(.012, yo - yu, .006), rippeMat));
    r.position.set(.02, (yo + yu) / 2 - Y0, z);
  }
  {
    const v = grill.map(([z, y]) => new THREE.Vector3(.02, y - Y0, z));
    addV(new THREE.Mesh(new THREE.TubeGeometry(new THREE.CatmullRomCurve3(v, true, "catmullrom", .1), 120, .006, 6, true), M[CHROM]));
  }
  // Scheinwerfer (schmal, innen spitz zum Grill), LED-Tagfahrlicht oben, zwei Projektoren
  const sw = [[.51, .80], [.56, .745], [.80, .752], [.80, .86], [.53, .838]];
  for (const pk of [sw, spiegeln(sw)]) formVorn(pk, .008, M[SCHEINW]);
  for (const sg of [1, -1]) {
    const v = [[.535, .834], [.66, .845], [.795, .854]].map(([z, y]) => new THREE.Vector3(.016, y - Y0, z * sg));
    addV(new THREE.Mesh(new THREE.TubeGeometry(new THREE.CatmullRomCurve3(v), 20, .0055, 6), M[DRL]));
    for (const z of [.62, .70]) {
      const p = addV(new THREE.Mesh(new THREE.CylinderGeometry(.021, .021, .01, 20), M[CHROM]));
      p.rotation.z = Math.PI / 2; p.position.set(.014, .792 - Y0, z * sg);
      const l = addV(new THREE.Mesh(new THREE.CircleGeometry(.013, 20), M[DRL]));
      l.rotation.y = Math.PI / 2; l.position.set(.02, .792 - Y0, z * sg);
    }
  }
  // unterer Lufteinlass mit Lamellen, seitliche Air Curtains, schwarze Unterlippe
  formVorn([[-.62, .48], [.62, .48], [.56, .355], [-.56, .355]], .01, M[SCHWARZ]);
  for (const y of [.39, .43]) {
    const l = addV(new THREE.Mesh(new THREE.BoxGeometry(.012, .008, 1.1), M[CHROM])); l.position.set(.02, y - Y0, 0);
  }
  for (const sg of [1, -1]) formVorn([[.66 * sg, .38], [.71 * sg, .40], [.72 * sg, .62], [.67 * sg, .60]], .01, M[SCHWARZ]);
  formVorn([[-.74, .342], [.74, .342], [.79, .39], [.79, .40], [-.79, .40], [-.79, .39]], .006, M[PLASTIK], .001, .002);
  // Emblem an der Haubenkante
  {
    const tex = canvasTex(128, 128, (g) => {
      g.fillStyle = "#101214"; g.beginPath(); g.arc(64, 64, 60, 0, 7); g.fill();
      g.strokeStyle = "#dfe3e6"; g.lineWidth = 8; g.beginPath(); g.arc(64, 64, 55, 0, 7); g.stroke();
      g.fillStyle = "#dfe3e6"; g.beginPath();
      g.moveTo(26, 58); g.quadraticCurveTo(58, 34, 82, 52); g.lineTo(102, 46); g.lineTo(88, 66);
      g.quadraticCurveTo(62, 60, 40, 84); g.closePath(); g.fill();
    });
    const e = addV(new THREE.Mesh(new THREE.CircleGeometry(.03, 32), new THREE.MeshStandardMaterial({ map: tex, metalness: .7, roughness: .25 })));
    e.rotation.y = Math.PI / 2; e.position.set(.014, .84 - Y0, 0);
  }
  // Kennzeichen
  const schild = (text) => canvasTex(520, 110, (g, w, h) => {
    g.fillStyle = "#F6F6F2"; g.fillRect(0, 0, w, h);
    g.strokeStyle = "#111"; g.lineWidth = 6; g.strokeRect(3, 3, w - 6, h - 6);
    g.fillStyle = "#1F3F9A"; g.fillRect(6, 6, 48, h - 12);
    g.fillStyle = "#FFD83A"; for (let i = 0; i < 12; i++) { const a = i / 12 * 6.283; g.fillRect(28 + 13 * Math.cos(a) - 1.5, 34 + 13 * Math.sin(a) - 1.5, 3, 3); }
    g.fillStyle = "#fff"; g.font = "700 26px Arial"; g.textAlign = "center"; g.fillText("D", 30, 90);
    g.fillStyle = "#111"; g.font = "700 72px 'Arial Narrow', Arial"; g.textAlign = "center"; g.textBaseline = "middle";
    g.fillText(text, 290, 60);
  });
  const schildTex = schild(kennzeichen);
  const kzV = addV(new THREE.Mesh(new THREE.PlaneGeometry(.52, .11), new THREE.MeshStandardMaterial({ map: schildTex, roughness: .5 })));
  kzV.rotation.y = Math.PI / 2; kzV.position.set(.026, .50 - Y0, 0);

  // --- Anbauteile Heck (Blick auf -X) -----------------------------------------------------
  const rl = [[.42, .975], [.83, .955], [.835, 1.035], [.47, 1.022]];
  for (const pk of [rl, spiegeln(rl)]) formHinten(pk, .01, M[RUECK]);
  for (const sg of [1, -1]) for (const y of [.978, .995, 1.012]) {                 // kristalline Lichtstruktur
    const v = [new THREE.Vector3(-L / 2 - .016, y, .46 * sg), new THREE.Vector3(-L / 2 - .016, y - .012, .80 * sg)];
    add(new THREE.Mesh(new THREE.TubeGeometry(new THREE.LineCurve3(...v), 4, .0025, 4), M[DRL].clone())).material.emissive.set("#FF6A6A");
  }
  {
    const tex = canvasTex(1024, 128, (g, w, h) => {
      g.fillStyle = "#E5E8EA"; g.font = "700 104px 'Space Grotesk', Arial"; g.textAlign = "center"; g.textBaseline = "middle";
      g.letterSpacing = "38px"; g.fillText("ŠKODA", w / 2 + 19, h / 2 + 4);
    });
    const t = add(new THREE.Mesh(new THREE.PlaneGeometry(.56, .07), new THREE.MeshStandardMaterial({ map: tex, transparent: true, alphaTest: .4, metalness: .9, roughness: .2 })));
    t.rotation.y = -Math.PI / 2; t.position.set(-L / 2 - .006, .915, 0);
    const b = canvasTex(256, 64, (g, w, h) => {
      g.fillStyle = "#E5E8EA"; g.font = "700 44px 'Space Grotesk', Arial"; g.textBaseline = "middle"; g.fillText("iV 80", 8, h / 2 + 2);
    });
    const bm = add(new THREE.Mesh(new THREE.PlaneGeometry(.16, .04), new THREE.MeshStandardMaterial({ map: b, transparent: true, alphaTest: .4, metalness: .9, roughness: .2 })));
    bm.rotation.y = -Math.PI / 2; bm.position.set(-L / 2 - .006, .62, -.46);
  }
  formHinten([[-.78, .40], [.78, .40], [.83, .45], [.83, .49], [-.83, .49], [-.83, .45]], .006, M[PLASTIK], .001, .002);
  const kzH = add(new THREE.Mesh(new THREE.PlaneGeometry(.52, .11), new THREE.MeshStandardMaterial({ map: schildTex, roughness: .5 })));
  kzH.rotation.y = -Math.PI / 2; kzH.position.set(-L / 2 - .008, .765, 0);
  for (const sg of [1, -1]) {                                                     // Heckklappenfuge + Reflektoren
    const v = [[.47, .56], [.47, .95]].map(([z, y]) => new THREE.Vector3(-L / 2 - .004, y, z * sg));
    add(new THREE.Mesh(new THREE.TubeGeometry(new THREE.LineCurve3(...v), 2, .0022, 4), fugeMat));
    const r = add(new THREE.Mesh(new THREE.BoxGeometry(.01, .025, .16), M[RUECK])); r.position.set(-L / 2 - .006, .47, .70 * sg);
  }
  add(new THREE.Mesh(new THREE.TubeGeometry(new THREE.LineCurve3(new THREE.Vector3(-L / 2 - .004, .56, -.47), new THREE.Vector3(-L / 2 - .004, .56, .47)), 2, .0022, 4), fugeMat));
  // Dachspoiler mit drittem Bremslicht, Heckwischer
  {
    const s = 4.35, w = DACHBREITE(4.3) - .1;
    const sp = add(new THREE.Mesh(new THREE.BoxGeometry(.16, .025, 2 * w), dachMat));
    sp.position.copy(P(s, DACH(4.3) - .005, 0)); sp.rotation.z = -.08;
    const bl = add(new THREE.Mesh(new THREE.BoxGeometry(.01, .012, .3), M[RUECK])); bl.position.copy(P(4.46, DACH(4.3) - .03, 0));
    const wi = add(new THREE.Mesh(new THREE.BoxGeometry(.012, .01, .38), M[SCHWARZ]));
    wi.position.copy(P(4.505, 1.27, .08)); wi.rotation.x = .25; wi.rotation.z = .55;
  }

  // --- Dach: Relingschienen, Haifischantenne ------------------------------------------
  for (const sg of [1, -1]) {
    const v = [];
    for (let s = 2.45; s <= 4.26; s += .09) v.push(P(s, DACH(s) + .05, (DACHBREITE(s) - .13) * sg));
    const r = add(new THREE.Mesh(new THREE.TubeGeometry(new THREE.CatmullRomCurve3(v), 60, .014, 8), M[CHROM]));
    r.scale.y = 1;
    for (const s of [2.47, 4.24]) {
      const f = add(new THREE.Mesh(new THREE.BoxGeometry(.08, .05, .03), M[SCHWARZ]));
      f.position.copy(P(s, DACH(s) + .03, (DACHBREITE(s) - .13) * sg));
    }
  }
  {
    const sh = new THREE.Shape(); sh.moveTo(0, 0); sh.lineTo(.16, 0); sh.quadraticCurveTo(.04, .02, 0, .065); sh.closePath();
    const g = new THREE.ExtrudeGeometry(sh, { depth: .04, bevelEnabled: true, bevelThickness: .01, bevelSize: .008, bevelSegments: 3 });
    g.translate(0, 0, -.02);
    const a = add(new THREE.Mesh(g, M[SCHWARZ])); a.position.copy(P(4.24, DACH(4.2) + .02, 0)); a.rotation.y = Math.PI;
  }

  // --- Außenspiegel -----------------------------------------------------------------------
  for (const sg of [1, -1]) {
    const s = 1.86, y = 1.13, z0 = seitenZ(s, y, schnittGlas);
    const kopf = add(new THREE.Mesh(new RoundedBoxGeometry(.13, .12, .24, 4, .045), lack));
    kopf.position.copy(P(s, y + .03, (z0 + .15) * sg)); kopf.rotation.y = -.12 * sg;
    const glas = add(new THREE.Mesh(new THREE.CircleGeometry(1, 24), M[GLAS]));
    glas.scale.set(.1, .055, 1); glas.rotation.y = -Math.PI / 2; glas.position.copy(P(s + .03, y + .03, (z0 + .15) * sg));
    const fuss = add(new THREE.Mesh(new THREE.BoxGeometry(.1, .035, .12), M[SCHWARZ]));
    fuss.position.copy(P(s + .01, y - .005, (z0 + .06) * sg));
    const bl = add(new THREE.Mesh(new THREE.BoxGeometry(.05, .01, .1), blinker));
    bl.position.copy(P(s - .06, y + .008, (z0 + .19) * sg)); bl.rotation.y = .5 * sg;
  }

  // --- Türgriffe --------------------------------------------------------------------------
  for (const sg of [1, -1]) for (const s of [2.66, 3.50]) {
    const y = .985, z = seitenZ(s, y) + .01;
    const g = add(new THREE.Mesh(new THREE.BoxGeometry(.17, .028, .018), lack)); g.position.copy(P(s, y, z * sg));
    const c = add(new THREE.Mesh(new THREE.BoxGeometry(.15, .006, .006), M[CHROM])); c.position.copy(P(s, y + .012, (z + .008) * sg));
  }

  // --- Ladeklappe hinten rechts (Enyaq: CCS hinten rechts über dem Radlauf) --------------
  const lade = new THREE.Group(); gruppe.add(lade);
  const portPos = P(3.98, .99, seitenZ(3.98, .99));
  {
    const zOff = portPos.z;
    const buchse = add(new THREE.Mesh(new THREE.CylinderGeometry(.045, .045, .02, 24), M[SCHWARZ]));
    buchse.rotation.x = Math.PI / 2; buchse.position.set(portPos.x, portPos.y, zOff - .006);
    const ringLed = add(new THREE.Mesh(new THREE.TorusGeometry(.05, .006, 8, 32), ledLime));
    ringLed.position.set(portPos.x, portPos.y, zOff + .001);
    // Klappe: Scharnier an der Vorderkante, schwenkt nach außen
    lade.position.set(portPos.x + .075, portPos.y, zOff + .009);
    const klappe = add(new THREE.Mesh(new THREE.BoxGeometry(.15, .11, .008), lack), lade);
    klappe.position.set(-.075, 0, 0);
    const rand = add(new THREE.Mesh(new THREE.TorusGeometry(.078, .0018, 4, 4), fugeMat), lade);
    rand.rotation.z = Math.PI / 4; rand.scale.set(1.35, 1, 1); rand.position.set(-.075, 0, .004);
  }

  // --- Räder (235/50 R20, Aero-Felge mit 5 Doppelspeichen) ---------------------------------
  const raeder = [];
  const reifenGeo = (() => {
    const pr = [[.254, -.105], [.29, -.114], [.335, -.117], [.358, -.108], [.369, -.085], [.372, -.04], [.372, .04],
      [.369, .085], [.358, .108], [.335, .117], [.29, .114], [.254, .105]].map(([r, y]) => new THREE.Vector2(r, y));
    const g = new THREE.LatheGeometry(pr, 56); g.rotateX(Math.PI / 2); return g;
  })();
  const felgeGeo = (() => {
    const sh = new THREE.Shape(); sh.absarc(0, 0, .248, 0, Math.PI * 2, false);
    const loch = (a1, a2, r1, r2) => {
      const h = new THREE.Path(); h.absarc(0, 0, r2, a1, a2, false); h.absarc(0, 0, r1, a2, a1, true); h.closePath(); return h;
    };
    const d = THREE.MathUtils.degToRad;
    for (let i = 0; i < 5; i++) {
      const A = i * 72;
      sh.holes.push(loch(d(A - 4.2), d(A + 4.2), .11, .205));               // schmaler Schlitz im Speichenpaar
      sh.holes.push(loch(d(A + 12), d(A + 60), .085, .222));                  // große Öffnung zwischen den Paaren
    }
    const g = new THREE.ExtrudeGeometry(sh, { depth: .02, bevelEnabled: true, bevelThickness: .008, bevelSize: .006, bevelSegments: 2, curveSegments: 40 });
    return g;
  })();
  for (const [s, sg] of [[FA, 1], [FA, -1], [RA, 1], [RA, -1]]) {
    const rad = new THREE.Group(); rad.position.copy(P(s, RAD, SPUR * sg));
    if (sg < 0) rad.rotation.y = Math.PI;                                       // Felgenseite immer außen
    const dreh = new THREE.Group(); rad.add(dreh);
    add(new THREE.Mesh(reifenGeo, reifenMat), dreh);
    const bett = new THREE.Mesh(new THREE.CylinderGeometry(.252, .252, .2, 40, 1, true), felgeDunkel);
    bett.material.side = THREE.DoubleSide; bett.rotation.x = Math.PI / 2; dreh.add(bett);
    const aero = add(new THREE.Mesh(new THREE.CircleGeometry(.235, 40), felgeDunkel), dreh); aero.position.z = .045;
    const stern = add(new THREE.Mesh(felgeGeo, felgeMat), dreh); stern.position.z = .058;
    const kappe = add(new THREE.Mesh(new THREE.CylinderGeometry(.05, .052, .02, 32), M[SCHWARZ]), dreh);
    kappe.rotation.x = Math.PI / 2; kappe.position.z = .092;
    const kr = add(new THREE.Mesh(new THREE.TorusGeometry(.05, .004, 6, 32), M[CHROM]), dreh); kr.position.z = .1;
    for (let i = 0; i < 5; i++) {
      const a = i * Math.PI * 2 / 5 + Math.PI / 5;
      const b = add(new THREE.Mesh(new THREE.CylinderGeometry(.011, .011, .02, 10), M[CHROM]), dreh);
      b.rotation.x = Math.PI / 2; b.position.set(Math.cos(a) * .072, Math.sin(a) * .072, .085);
    }
    // Bremsscheibe + Sattel (dreht nicht mit)
    const scheibe = add(new THREE.Mesh(new THREE.CylinderGeometry(.19, .19, .026, 36), felgeDunkel), rad);
    scheibe.rotation.x = Math.PI / 2; scheibe.position.z = -.01;
    const sattel = add(new THREE.Mesh(new THREE.BoxGeometry(.12, .07, .06), M[PLASTIK]), rad);
    sattel.position.set(-.13, .12, .02);
    gruppe.add(rad); raeder.push(dreh);
  }

  // --- Schalter --------------------------------------------------------------------------
  const api = {
    gruppe, raeder,
    port: (() => { const o = new THREE.Object3D(); o.position.copy(portPos); o.position.z += .02; gruppe.add(o); return o; })(),
    setzeFarbe(hex) { lack.color.set(hex); },
    setzeLicht(an) {
      M[DRL].emissiveIntensity = an ? 2.4 : .6;
      M[RUECK].emissiveIntensity = an ? .9 : .2;
    },
    setzeGrill(an) { rippeMat.emissiveIntensity = an ? 1.5 : 0; },
    setzeLaden(an, staerke = 1) {
      lade.rotation.y = an ? 1.35 : 0;
      ledLime.emissiveIntensity = an ? 1.8 * staerke : 0;
    },
    materialien: { lack, drl: M[DRL], rueck: M[RUECK], led: ledLime },
  };
  api.setzeLicht(true); api.setzeGrill(false); api.setzeLaden(false);
  return api;
}
