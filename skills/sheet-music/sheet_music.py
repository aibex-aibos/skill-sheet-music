#!/usr/bin/env python3
"""sheet_music.py — Werkzeug des Skills sheet-music (Paket skill-sheet-music).

Baut aus der Quelle eines Stücks (MuseScore-Datei) ein Notenblatt als PDF und MIDI, mit
Akkorden, Tonfolge, Taktnummern und auf Wunsch farbiger Hinterlegung. Nur Standardbibliothek.

Befehle (Spec 06): check, status, holen, notiz, bauen, finger, standard.
Exit-Codes: 0 Erfolg, 1 Fehler, 2 falscher Aufruf, 3 mehrdeutig.
"""

import argparse
import base64
import collections
import datetime
import fractions
import glob
import html
import io
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile

VERSION = "0.1.0"

# ---------------------------------------------------------------- Einstellungen

STANDARD = {
    "color": False,
    "shape": "rect",
    "chords": True,
    "tones": True,
    "tones-position": "beside",
    "names": "german",
    "bar-numbers": True,
}
WERTE = {
    "color": (True, False),
    "shape": ("rect", "circle"),
    "chords": (True, False),
    "tones": (True, False),
    "tones-position": ("beside", "below"),
    "names": ("german", "international"),
    "bar-numbers": (True, False),
}
TEXTSCHLUESSEL = ("source", "license", "edition", "chords-derived")
REIHENFOLGE = list(STANDARD) + list(TEXTSCHLUESSEL)

FARBEN = {  # Stammton: (Farbe, Deckung), Spec 04
    "C": ("#8C8C8C", 0.75), "D": ("#E86100", 0.75), "E": ("#1F5FD6", 0.75),
    "F": ("#33A532", 0.75), "G": ("#FFE000", 0.75), "A": ("#E6261F", 0.85),
    "B": ("#8B5A2B", 0.75),
}

NOTEN_ENDUNGEN = (".musicxml", ".mxl", ".xml", ".mid", ".midi", ".pdf")


class Fehler(Exception):
    pass


class Mehrdeutig(Exception):
    pass


def wahr(text):
    t = str(text).strip().lower()
    if t in ("true", "ja", "an"):
        return True
    if t in ("false", "nein", "aus"):
        return False
    raise Fehler(f"kein Wahrheitswert: {text}")


def wert_lesen(schluessel, text):
    if schluessel in ("color", "chords", "tones", "bar-numbers"):
        return wahr(text)
    if schluessel == "chords-derived":
        return wahr(text)
    if schluessel in WERTE:
        if text not in WERTE[schluessel]:
            raise Fehler(f"{schluessel}: erlaubt sind {', '.join(map(str, WERTE[schluessel]))}")
        return text
    return text


def wert_text(v):
    if v is True:
        return "true"
    if v is False:
        return "false"
    return str(v).replace(";", ",")


# ------------------------------------------------------- Datei im Masterspace

def yaml_lesen(pfad):
    """Liest die einfache Datei sheet-music.yaml (Spec 03): flache Schlüssel und colors."""
    daten, farben, in_farben = {}, {}, False
    for zeile in pfad.read_text(encoding="utf-8").splitlines():
        if not zeile.strip() or zeile.lstrip().startswith("#"):
            continue
        if zeile.startswith("colors:"):
            in_farben = True
            continue
        if in_farben and zeile.startswith((" ", "\t")):
            m = re.match(r'\s+([A-H]):\s*\{\s*hex:\s*"?(#[0-9A-Fa-f]{6})"?\s*,\s*opacity:\s*([\d.]+)\s*\}', zeile)
            if not m:
                raise Fehler(f"{pfad}: Zeile nicht lesbar: {zeile.strip()}")
            ton = "B" if m[1] == "H" else m[1]
            farben[ton] = (m[2].upper(), float(m[3]))
            continue
        in_farben = False
        m = re.match(r"([a-z-]+):\s*(.*?)\s*$", zeile)
        if not m or m[1] not in STANDARD:
            raise Fehler(f"{pfad}: unbekannte Zeile: {zeile.strip()}")
        daten[m[1]] = wert_lesen(m[1], m[2].strip('"'))
    if farben:
        daten["colors"] = farben
    return daten


def yaml_schreiben(pfad, daten):
    zeilen = [f"{k}: {wert_text(daten[k])}" for k in STANDARD if k in daten]
    if daten.get("colors"):
        zeilen.append("colors:")
        for ton in "CDEFGAB":
            if ton in daten["colors"]:
                hexwert, deckung = daten["colors"][ton]
                zeilen.append(f'  {"H" if ton == "B" else ton}: {{hex: "{hexwert}", opacity: {deckung:g}}}')
    pfad.write_text("\n".join(zeilen) + "\n", encoding="utf-8")


def masterspaces(projekt):
    """Masterspaces der Kette, vom Projekt aufwärts (nächstes zuerst)."""
    out, p = [], projekt.resolve()
    while True:
        if (p / "@").is_dir():
            out.append(p / "@")
        if p.parent == p:
            return out
        p = p.parent


def einstellungen_kette(projekt):
    """Stufe 3: die Datei im Masterspace; das nächste Masterspace gewinnt je Schlüssel."""
    daten, farben = {}, {}
    for ms in reversed(masterspaces(projekt)):
        f = ms / "@!Settings" / "sheet-music.yaml"
        if f.is_file():
            d = yaml_lesen(f)
            farben.update(d.pop("colors", {}))
            daten.update(d)
    palette = dict(FARBEN)
    palette.update(farben)
    return daten, palette


# ------------------------------------------------------------- Pfade, Nummern

def schublade_name(stueck):
    name = re.sub(r"[/:\\]", "-", stueck).strip().strip(".")
    if not name:
        raise Fehler("Stück ohne Namen")
    return name


def nummer(datei):
    m = re.match(r"(\d+) ", datei.name)
    return int(m[1]) if m else None


def naechste_nummer(mappe):
    nummern = [nummer(p) for p in mappe.iterdir()] if mappe.is_dir() else []
    return max([n for n in nummern if n is not None] + [0]) + 1


def nn(n):
    return f"{n:02d}"


class Stueck:
    def __init__(self, projekt, stueck):
        self.projekt = pathlib.Path(projekt).resolve()
        if not self.projekt.is_dir():
            raise Fehler(f"Projekt fehlt: {self.projekt}")
        self.name = schublade_name(stueck)
        self.ordner = self.projekt / self.name
        self.source = self.ordner / "@Source"
        self.score = self.ordner / "@Score"
        self.sheet = self.ordner / "@Sheet"

    def quelle(self):
        """Die Quelle des Stücks: die .mscz mit der kleinsten Nummer ohne Variante."""
        if not self.score.is_dir():
            return None
        kandidaten = sorted(p for p in self.score.glob("*.mscz") if nummer(p) is not None)
        genau = [p for p in kandidaten if p.stem == f"{nn(nummer(p))} {self.name}"]
        return (genau or kandidaten or [None])[0]

    def originale(self):
        if not self.source.is_dir():
            return []
        return sorted(p for p in self.source.iterdir()
                      if p.suffix.lower() in NOTEN_ENDUNGEN and nummer(p) is not None)

    def notiz(self):
        if not self.source.is_dir():
            return None
        notizen = sorted(self.source.glob("* – Quelle.md"))
        return notizen[-1] if notizen else None

    def blatt(self, n):
        return self.sheet / f"{nn(n)} {self.name}.pdf"

    def midi(self, n):
        return self.score / f"{nn(n)} {self.name}.mid"


# ---------------------------------------------------------------- Programme

def mscore_pfad():
    pfad = os.environ.get("SHEET_MUSIC_MSCORE") or str(pathlib.Path.home() / ".aibos/bin/muse-score")
    return pfad


def chrome_pfad():
    return os.environ.get("SHEET_MUSIC_CHROME") or "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


def schriften_ordner():
    kandidaten = []
    m = pathlib.Path(mscore_pfad())
    try:
        echt = m.resolve()
        kandidaten.append(echt.parent.parent / "Resources" / "fonts")
    except OSError:
        pass
    for wurzel in ("workers", "models"):
        kandidaten += [pathlib.Path(p).parent for p in glob.glob(
            str(pathlib.Path.home() / ".aibos" / wurzel / "worker-muse-score/**/Edwin-Bold.otf"), recursive=True)]
    kandidaten.append(pathlib.Path("/Applications/MuseScore 4.app/Contents/Resources/fonts"))
    for k in kandidaten:
        if (k / "Edwin-Bold.otf").is_file():
            return k
    return None


def mscore(eingabe, ausgabe, pruefen=None):
    """Ruft MuseScore auf und prüft die geschriebene Datei statt des Exit-Codes (Memo 22)."""
    ausgabe = pathlib.Path(ausgabe)
    letzte = ""
    for _ in range(2):
        if ausgabe.exists() and ausgabe.suffix != ".svg":
            ausgabe.unlink()
        try:
            r = subprocess.run([mscore_pfad(), "-o", str(ausgabe), str(eingabe)],
                               capture_output=True, text=True, timeout=300)
            letzte = (r.stderr or r.stdout or "").strip().splitlines()[-1:] or [""]
            letzte = letzte[0]
        except (OSError, subprocess.TimeoutExpired) as e:
            letzte = str(e)
        ziel = pruefen or ausgabe
        if ziel.exists() and ziel.stat().st_size > 0 and lesbar(ziel):
            return
    raise Fehler(f"MuseScore hat {ziel.name} nicht geschrieben ({letzte})")


def lesbar(pfad):
    try:
        if pfad.suffix == ".mscz":
            with zipfile.ZipFile(pfad) as z:
                return any(n.endswith(".mscx") for n in z.namelist())
        if pfad.suffix in (".musicxml", ".svg"):
            ET.parse(pfad)
            return True
        if pfad.suffix == ".mid":
            return pfad.read_bytes()[:4] == b"MThd"
        return True
    except (zipfile.BadZipFile, ET.ParseError, OSError):
        return False


# ------------------------------------------------------------------ MIDI

def _var(data, i):
    v = 0
    while True:
        v = (v << 7) | (data[i] & 0x7F)
        i += 1
        if data[i - 1] < 0x80:
            return v, i


def _enc(v):
    out = [v & 0x7F]
    v >>= 7
    while v:
        out.insert(0, (v & 0x7F) | 0x80)
        v >>= 7
    return bytes(out)


def _midi_spuren(data):
    if data[:4] != b"MThd":
        raise Fehler("keine MIDI-Datei")
    pos = 8 + int.from_bytes(data[4:8], "big")
    kopf, spuren = data[:pos], []
    while pos + 8 <= len(data):
        n = int.from_bytes(data[pos + 4:pos + 8], "big")
        if data[pos:pos + 4] == b"MTrk":
            spuren.append(data[pos + 8:pos + 8 + n])
        pos += 8 + n
    return kopf, spuren


def _midi_ereignisse(body):
    i, status, out = 0, 0, []
    while i < len(body):
        d, i = _var(body, i)
        if body[i] & 0x80:
            status = body[i]
            i += 1
        if status == 0xFF:
            typ = body[i]
            n, j = _var(body, i + 1)
            out.append((d, status, bytes([0xFF, typ]) + _enc(n) + body[j:j + n]))
            i = j + n
        elif status in (0xF0, 0xF7):
            n, j = _var(body, i)
            out.append((d, status, bytes([status]) + _enc(n) + body[j:j + n]))
            i = j + n
        else:
            laenge = 1 if status >> 4 in (0xC, 0xD) else 2
            out.append((d, status, bytes([status]) + body[i:i + laenge]))
            i += laenge
    return out


def midi_je_hand(quelle, ziel):
    """Befund B1: Jede Spur mit Noten bekommt ein Instrument mit einer Notenzeile.

    Die Spur mit der höchsten mittleren Tonhöhe wird Violinschlüssel (Programm 40), die übrigen
    Bassschlüssel (Programm 42); merge_hands() fügt die Teile danach zu einem Klavier zusammen.
    Gibt die Reihenfolge der Spuren von oben nach unten zurück.
    """
    kopf, spuren = _midi_spuren(pathlib.Path(quelle).read_bytes())
    info = []
    for body in spuren:
        ev = _midi_ereignisse(body)
        toene = [e[2][1] for e in ev if e[1] >> 4 == 9 and len(e[2]) > 2 and e[2][2] > 0]
        kanal = next((e[1] & 15 for e in ev if e[1] >> 4 == 9), 0)
        info.append((ev, toene, kanal))
    mit = [k for k, x in enumerate(info) if x[1]]
    if not mit:
        raise Fehler("die MIDI-Datei enthält keine Noten")
    oben = sorted(mit, key=lambda k: -sum(info[k][1]) / len(info[k][1]))
    programm = {k: (40 if r == 0 else 42) for r, k in enumerate(oben)}
    out = kopf
    for k, (ev, _, kanal) in enumerate(info):
        if k in programm:
            ev = [e for e in ev if e[1] >> 4 != 0xC]
            ev.insert(0, (0, 0xC0 | kanal, bytes([0xC0 | kanal, programm[k]])))
        body = b"".join(_enc(d) + roh for d, _, roh in ev)
        out += b"MTrk" + len(body).to_bytes(4, "big") + body
    pathlib.Path(ziel).write_bytes(out)
    return len(oben)


# -------------------------------------------------------------- MusicXML

SCHRITTE = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def kind_text(el, name):
    k = el.find(name)
    return k.text.strip() if k is not None and k.text else None


def musicxml_lesen(pfad):
    pfad = pathlib.Path(pfad)
    if pfad.suffix.lower() == ".mxl":
        with zipfile.ZipFile(pfad) as z:
            namen = z.namelist()
            root = None
            if "META-INF/container.xml" in namen:
                c = ET.fromstring(z.read("META-INF/container.xml"))
                rf = c.find(".//{*}rootfile")
                if rf is None:
                    rf = c.find(".//rootfile")
                root = rf.get("full-path") if rf is not None else None
            root = root or next(n for n in namen if n.endswith((".musicxml", ".xml")) and not n.startswith("META-INF"))
            return ET.ElementTree(ET.fromstring(z.read(root)))
    return ET.parse(pfad)


def musicxml_schreiben(baum, pfad):
    ET.indent(baum) if hasattr(ET, "indent") else None
    baum.write(pfad, encoding="UTF-8", xml_declaration=True)


def note_info(n):
    p = n.find("pitch")
    if p is None:
        return None
    step = kind_text(p, "step")
    alter = int(float(kind_text(p, "alter") or 0))
    octave = int(kind_text(p, "octave"))
    return step, alter, octave, 12 * (octave + 1) + SCHRITTE[step] + alter


class Note:
    __slots__ = ("el", "idx", "takt", "staff", "voice", "step", "alter", "octave", "midi",
                 "onset", "dur", "farbe", "grace")


class Akkordsymbol:
    __slots__ = ("el", "takt", "onset", "root", "kind", "kind_text", "bass", "degrees")


class Takt:
    def __init__(self, el, nummer, start):
        self.el, self.nummer, self.start, self.laenge = el, nummer, start, 0
        self.noten, self.symbole = [], []


def partitur_lesen(baum):
    """Liest die Noten aller Teile mit Takt, Notenzeile, Einsatz und Dauer (in Teilen der Viertel).

    Mehrere Teile werden zu fortlaufenden Notenzeilen (Teil 1 Zeile 1, 2 …).
    """
    root = baum.getroot()
    teile = root.findall("part")
    takte, noten, symbole = [], [], []
    staff_basis = 0
    for t_i, teil in enumerate(teile):
        divisions, zeilen, pos_global = 1, 1, fractions.Fraction(0)
        for m_i, mel in enumerate(teil.findall("measure")):
            if t_i == 0:
                takte.append(Takt(mel, mel.get("number"), pos_global))
            takt = takte[m_i] if m_i < len(takte) else None
            pos, maxpos, letzter = fractions.Fraction(0), fractions.Fraction(0), fractions.Fraction(0)
            for el in mel:
                if el.tag == "attributes":
                    d = kind_text(el, "divisions")
                    if d:
                        divisions = int(d)
                    s = kind_text(el, "staves")
                    if s:
                        zeilen = int(s)
                elif el.tag == "backup":
                    pos -= fractions.Fraction(int(kind_text(el, "duration")), divisions)
                elif el.tag == "forward":
                    pos += fractions.Fraction(int(kind_text(el, "duration")), divisions)
                    maxpos = max(maxpos, pos)
                elif el.tag == "harmony":
                    off = el.find("offset")
                    a = Akkordsymbol()
                    a.el, a.takt = el, m_i
                    a.onset = pos + (fractions.Fraction(int(off.text), divisions) if off is not None else 0)
                    r = el.find("root")
                    a.root = (kind_text(r, "root-step"), int(float(kind_text(r, "root-alter") or 0))) if r is not None else None
                    k = el.find("kind")
                    a.kind = (k.text or "").strip() if k is not None else "none"
                    a.kind_text = k.get("text") if k is not None else None
                    b = el.find("bass")
                    a.bass = (kind_text(b, "bass-step"), int(float(kind_text(b, "bass-alter") or 0))) if b is not None else None
                    a.degrees = [(int(kind_text(d, "degree-value") or 0), int(float(kind_text(d, "degree-alter") or 0)),
                                  kind_text(d, "degree-type") or "add") for d in el.findall("degree")]
                    if takt is not None:
                        takt.symbole.append(a)
                    symbole.append(a)
                elif el.tag == "note":
                    grace = el.find("grace") is not None
                    dur_el = el.find("duration")
                    dur = fractions.Fraction(int(dur_el.text), divisions) if dur_el is not None and not grace else fractions.Fraction(0)
                    if el.find("chord") is not None:
                        onset = letzter
                    else:
                        onset = pos
                        letzter = pos
                        pos += dur
                        maxpos = max(maxpos, pos)
                    info = note_info(el)
                    if info is None:
                        continue
                    n = Note()
                    n.el, n.idx, n.takt = el, len(noten), m_i
                    n.staff = staff_basis + int(kind_text(el, "staff") or 1)
                    n.voice = kind_text(el, "voice") or "1"
                    n.step, n.alter, n.octave, n.midi = info
                    n.onset, n.dur, n.grace = onset, dur, grace
                    nh = el.find("notehead")
                    farbe = el.get("color") or (nh.get("color") if nh is not None else None)
                    n.farbe = farbe.upper()[:7] if farbe else None
                    noten.append(n)
                    if takt is not None:
                        takt.noten.append(n)
            if takt is not None:
                takt.laenge = max(takt.laenge, maxpos)
                pos_global += maxpos
        staff_basis += zeilen
    return takte, noten, symbole, max(staff_basis, 1)


def merge_hands(baum):
    """Fügt Teile mit je einer Notenzeile (aus midi_je_hand) zu einem Klavier mit zwei Zeilen zusammen."""
    root = baum.getroot()
    teile = root.findall("part")
    if len(teile) < 2:
        return
    def clef_g(teil):
        s = teil.find("measure/attributes/clef/sign")
        return s is not None and s.text == "G"
    teile.sort(key=lambda t: 0 if clef_g(t) else 1)
    oben, unten = teile[0], teile[1:]
    takte_oben = oben.findall("measure")
    for z, teil in enumerate(unten, start=2):
        for m_i, mel in enumerate(teil.findall("measure")):
            if m_i >= len(takte_oben):
                break
            ziel = takte_oben[m_i]
            laenge = _takt_laenge(ziel)
            if laenge:
                b = ET.SubElement(ziel, "backup")
                ET.SubElement(b, "duration").text = str(laenge)
            for el in list(mel):
                if el.tag == "attributes":
                    for c in el.findall("clef"):
                        c.set("number", str(z))
                        a = ET.SubElement(ziel, "attributes")
                        a.append(c)
                    continue
                if el.tag in ("note", "direction", "forward"):
                    _staff_setzen(el, z)
                    v = el.find("voice")
                    if v is not None:
                        v.text = str(int(v.text) + 4 * (z - 1))
                if el.tag == "print":
                    continue
                ziel.append(el)
        root.remove(teil)
        for sp in root.findall("part-list/score-part"):
            if sp.get("id") == teil.get("id"):
                root.find("part-list").remove(sp)
    for el in oben.iter():
        if el.tag in ("note", "direction", "forward") and el.find("staff") is None:
            _staff_setzen(el, 1)
    erste = takte_oben[0].find("attributes")
    if erste is not None:
        for c in erste.findall("clef"):
            c.set("number", "1")
        staves = erste.find("staves")
        if staves is None:
            staves = ET.Element("staves")
            # staves vor clef einsetzen
            kinder = list(erste)
            pos = next((i for i, c in enumerate(kinder) if c.tag == "clef"), len(kinder))
            erste.insert(pos, staves)
        staves.text = str(1 + len(unten))
        # Schlüssel der unteren Zeilen aus deren erstem Takt
        for z in range(2, 2 + len(unten)):
            if not any(c.get("number") == str(z) for c in erste.findall("clef")):
                c = ET.SubElement(erste, "clef", number=str(z))
                ET.SubElement(c, "sign").text = "F"
                ET.SubElement(c, "line").text = "4"
        # Schlüssel aus den angehängten attributes des ersten Takts nach vorn holen
        for a in takte_oben[0].findall("attributes")[1:]:
            for c in a.findall("clef"):
                if c.get("number") != "1":
                    vorhanden = [x for x in erste.findall("clef") if x.get("number") == c.get("number")]
                    for x in vorhanden:
                        erste.remove(x)
                    erste.append(c)
                    a.remove(c)
            if not list(a):
                takte_oben[0].remove(a)
    sp = root.find("part-list/score-part")
    if sp is not None:
        pn = sp.find("part-name")
        if pn is not None:
            pn.text = "Klavier"
            pn.set("print-object", "no")


def _staff_setzen(el, z):
    s = el.find("staff")
    if s is None:
        s = ET.Element("staff")
        # staff steht in note nach voice/type/dot/accidental …, MuseScore ist nachsichtig
        el.append(s)
    s.text = str(z)


def _takt_laenge(mel):
    pos = maxpos = 0
    for el in mel:
        if el.tag == "backup":
            pos -= int(kind_text(el, "duration"))
        elif el.tag == "forward":
            pos += int(kind_text(el, "duration"))
            maxpos = max(maxpos, pos)
        elif el.tag == "note" and el.find("chord") is None and el.find("grace") is None:
            d = el.find("duration")
            if d is not None:
                pos += int(d.text)
                maxpos = max(maxpos, pos)
    return maxpos


# -------------------------------------------------------------- Akkorde

VORLAGEN = [  # Name-Endung, Halbtöne, MusicXML-kind, Grade
    ("", (0, 4, 7), "major", []),
    ("m", (0, 3, 7), "minor", []),
    ("7", (0, 4, 7, 10), "dominant", []),
    ("maj7", (0, 4, 7, 11), "major-seventh", []),
    ("m7", (0, 3, 7, 10), "minor-seventh", []),
    ("m7♭5", (0, 3, 6, 10), "half-diminished", []),
    ("dim7", (0, 3, 6, 9), "diminished-seventh", []),
    ("dim", (0, 3, 6), "diminished", []),
    ("+", (0, 4, 8), "augmented", []),
    ("sus4", (0, 5, 7), "suspended-fourth", []),
    ("7sus4", (0, 5, 7, 10), "suspended-fourth", [(7, -1, "add")]),
]
KIND_TOENE = {
    "major": {0, 4, 7}, "minor": {0, 3, 7}, "augmented": {0, 4, 8}, "diminished": {0, 3, 6},
    "dominant": {0, 4, 7, 10}, "major-seventh": {0, 4, 7, 11}, "minor-seventh": {0, 3, 7, 10},
    "diminished-seventh": {0, 3, 6, 9}, "augmented-seventh": {0, 4, 8, 10},
    "half-diminished": {0, 3, 6, 10}, "major-minor": {0, 3, 7, 11}, "major-sixth": {0, 4, 7, 9},
    "minor-sixth": {0, 3, 7, 9}, "dominant-ninth": {0, 4, 7, 10, 2}, "major-ninth": {0, 4, 7, 11, 2},
    "minor-ninth": {0, 3, 7, 10, 2}, "suspended-second": {0, 2, 7}, "suspended-fourth": {0, 5, 7},
    "power": {0, 7},
}
GRAD = {1: 0, 2: 2, 3: 4, 4: 5, 5: 7, 6: 9, 7: 11, 9: 2, 11: 5, 13: 9}


def pc(step, alter):
    return (SCHRITTE[step] + alter) % 12


def tonname(step, alter, namen):
    if namen == "german" and step == "B":
        if alter == -1:
            return "B"
        buchstabe = "H"
    else:
        buchstabe = step
    return buchstabe + ("♯" * alter if alter > 0 else "♭" * (-alter))


def symbol_name(a, namen):
    if a.root is None or a.kind == "none":
        return ""
    toene = set(KIND_TOENE.get(a.kind, set()))
    for wert, alter, typ in a.degrees:
        iv = (GRAD.get(wert, 0) + alter) % 12
        if typ == "subtract":
            toene.discard(iv)
            if wert == 3:
                toene.discard(3)
                toene.discard(4)
        elif typ == "alter":
            toene.discard(GRAD.get(wert, 0) % 12)
            toene.add(iv)
        else:
            toene.add(iv)
    endung = next((v[0] for v in VORLAGEN if set(v[1]) == toene), None)
    if endung is None:
        endung = a.kind_text or {"major-sixth": "6", "minor-sixth": "m6", "power": "5"}.get(a.kind, a.kind)
    name = tonname(a.root[0], a.root[1], namen) + endung
    if a.bass and pc(*a.bass) != pc(*a.root):
        name += "/" + tonname(a.bass[0], a.bass[1], namen)
    return name


BUCHSTABEN = "CDEFGAB"
STUFE = {3: 2, 4: 2, 5: 3, 6: 4, 7: 4, 8: 4, 9: 6, 10: 6, 11: 6}  # Halbtöne -> Abstand der Buchstaben


def terzen_geschrieben(grund, toene, schreibungen):
    """Wie viele Töne der Vorlage so geschrieben sind, wie es über diesem Grundton üblich ist.

    Entscheidet bei symmetrischen Akkorden (verminderter Septakkord, übermäßiger Dreiklang) den
    Grundton nach der Schreibung der Noten: C♯–E–G–B♭ ist C♯dim7, nicht Gdim7.
    """
    if not schreibungen[grund]:
        return 0
    g = BUCHSTABEN.index(schreibungen[grund].most_common(1)[0][0])
    treffer = 0
    for iv in toene[1:]:
        s = schreibungen[(grund + iv) % 12]
        if s and BUCHSTABEN.index(s.most_common(1)[0][0]) == (g + STUFE.get(iv, -1)) % 7:
            treffer += 1
    return treffer


def klingende(noten, von, bis):
    """Noten, die im Abschnitt [von, bis) klingen, mit ihrem Anteil an der Dauer."""
    out = []
    for n in noten:
        if n.grace:
            continue
        a, b = max(n.onset, von), min(n.onset + n.dur, bis)
        if b > a:
            out.append((n, b - a))
    return out


def akkord_ableiten(noten, von, bis):
    """Spec 04, Akkorde ableiten: gibt (root, kind, bass, grade, endung) oder None."""
    klang = klingende(noten, von, bis)
    if not klang:
        return None
    gewicht = collections.Counter()
    for n, d in klang:
        gewicht[pc(n.step, n.alter)] += d
    if len(gewicht) < 3:
        return None
    gesamt = sum(gewicht.values())
    tiefster = min(klang, key=lambda x: x[0].midi)[0]
    bass_pc = pc(tiefster.step, tiefster.alter)
    schreibungen = collections.defaultdict(collections.Counter)
    for n, d in klang:
        schreibungen[pc(n.step, n.alter)][n.step] += d
    beste = None
    for grund in range(12):
        for endung, toene, kind, grade in VORLAGEN:
            noetig = {(grund + i) % 12 for i in toene}
            if not noetig <= set(gewicht):
                continue
            anteil = sum(gewicht[p] for p in noetig) / gesamt
            schluessel = (anteil, -len(toene), terzen_geschrieben(grund, toene, schreibungen), grund == bass_pc)
            if beste is None or schluessel > beste[0]:
                beste = (schluessel, grund, endung, kind, grade)
    if beste is None or beste[0][0] < fractions.Fraction(3, 4):
        return None
    _, grund, endung, kind, grade = beste

    def schreibung(p):
        c = collections.Counter((n.step, n.alter) for n, _ in klang if pc(n.step, n.alter) == p)
        return c.most_common(1)[0][0]

    root = schreibung(grund)
    bass = (tiefster.step, tiefster.alter) if bass_pc != grund else None
    return root, kind, bass, grade, endung


def abschnitte(takt, symbole_nutzen=True):
    """Abschnitte eines Takts: an den Akkordsymbolen, sonst Takt bzw. zwei Hälften (Spec 04)."""
    ende = takt.laenge
    if symbole_nutzen and takt.symbole:
        starts = sorted({a.onset for a in takt.symbole})
        return [(s, (starts[i + 1] if i + 1 < len(starts) else ende)) for i, s in enumerate(starts)]
    if ende <= 0:
        return []
    mitte = ende / 2
    erste, zweite = akkord_ableiten(takt.noten, 0, mitte), akkord_ableiten(takt.noten, mitte, ende)
    if erste and zweite and erste[:3] != zweite[:3]:
        return [(fractions.Fraction(0), mitte), (mitte, ende)]
    return [(fractions.Fraction(0), ende)]


def harmony_element(root, kind, bass, grade, divisions_offset=None, kind_attr=None):
    h = ET.Element("harmony")
    r = ET.SubElement(h, "root")
    ET.SubElement(r, "root-step").text = root[0]
    if root[1]:
        ET.SubElement(r, "root-alter").text = str(root[1])
    k = ET.SubElement(h, "kind")
    k.text = kind
    if kind_attr:
        k.set("text", kind_attr)
    if bass:
        b = ET.SubElement(h, "bass")
        ET.SubElement(b, "bass-step").text = bass[0]
        if bass[1]:
            ET.SubElement(b, "bass-alter").text = str(bass[1])
    for wert, alter, typ in grade:
        d = ET.SubElement(h, "degree")
        ET.SubElement(d, "degree-value").text = str(wert)
        ET.SubElement(d, "degree-alter").text = str(alter)
        ET.SubElement(d, "degree-type").text = typ
    if divisions_offset:
        ET.SubElement(h, "offset").text = str(divisions_offset)
    return h


def takt_divisions(baum):
    d = baum.getroot().find("part/measure/attributes/divisions")
    return int(d.text) if d is not None else 1


def harmony_einsetzen(mel, h):
    """Setzt harmony an den Anfang des Takts, nach print und attributes."""
    kinder = list(mel)
    pos = 0
    while pos < len(kinder) and kinder[pos].tag in ("print", "attributes", "harmony"):
        pos += 1
    mel.insert(pos, h)


def akkorde_in_baum(baum):
    """Leitet die Akkorde fürs ganze Stück ab und schreibt sie als harmony in den Baum.

    Gibt True zurück, wenn abgeleitet wurde, False, wenn die Quelle eigene Akkordsymbole hat.
    """
    takte, _, symbole, _ = partitur_lesen(baum)
    if symbole:
        return False
    div = takt_divisions(baum)
    for takt in takte:
        for von, bis in abschnitte(takt, symbole_nutzen=False):
            a = akkord_ableiten(takt.noten, von, bis)
            if a is None:
                continue
            root, kind, bass, grade, _ = a
            harmony_einsetzen(takt.el, harmony_element(root, kind, bass, grade, int(von * div) or None))
    return True


# --------------------------------------------------------------- Tonfolge

def tonfolge(noten, von, bis, rechte_zeilen, namen, einzeilig=False):
    klang = [n for n, _ in klingende(noten, von, bis)]
    teile = []
    for rechts in (False, True):
        hand = [n for n in klang if (n.staff in rechte_zeilen) == rechts]
        verschieden = {(n.step, n.alter, n.octave): n for n in sorted(hand, key=lambda n: (n.onset, n.midi))}
        if len(verschieden) > 6:  # Lauf: jeden Tonnamen einmal, nach dem ersten Anschlag
            gesehen, folge = set(), []
            for n in sorted(hand, key=lambda n: (n.onset, n.midi)):
                if (n.step, n.alter) not in gesehen:
                    gesehen.add((n.step, n.alter))
                    folge.append(n)
        else:
            folge = sorted(verschieden.values(), key=lambda n: n.midi)
        teile.append("".join(tonname(n.step, n.alter, namen).lower() for n in folge))
    if einzeilig:
        return teile[1]
    return "–".join(teile)


# ------------------------------------------------------------ MuseScore-Datei

def mscz_lesen(pfad):
    with zipfile.ZipFile(pfad) as z:
        name = next(n for n in z.namelist() if n.endswith(".mscx"))
        return name, ET.fromstring(z.read(name))


def mscz_schreiben(pfad, name, root):
    daten = ET.tostring(root, encoding="UTF-8", xml_declaration=True)
    tmp = pfad.with_suffix(".tmp")
    with zipfile.ZipFile(pfad) as alt, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as neu:
        for info in alt.infolist():
            neu.writestr(info, daten if info.filename == name else alt.read(info.filename))
    tmp.replace(pfad)


def eigenschaft_lesen(root):
    for mt in root.iter("metaTag"):
        if mt.get("name") == "sheet-music":
            return eigenschaft_parsen(mt.text or "")
    return {}


def eigenschaft_parsen(text):
    out = {}
    for teil in text.split(";"):
        if ":" not in teil:
            continue
        k, v = teil.split(":", 1)
        k, v = k.strip(), v.strip()
        if k in STANDARD or k in TEXTSCHLUESSEL:
            try:
                out[k] = wert_lesen(k, v)
            except Fehler:
                pass
    return out


def eigenschaft_text(werte):
    return "; ".join(f"{k}: {wert_text(werte[k])}" for k in REIHENFOLGE if k in werte)


def eigenschaft_schreiben(root, werte):
    score = root.find("Score")
    mt = next((m for m in root.iter("metaTag") if m.get("name") == "sheet-music"), None)
    if mt is None:
        mt = ET.Element("metaTag", name="sheet-music")
        andere = score.findall("metaTag")
        pos = list(score).index(andere[-1]) + 1 if andere else 0
        score.insert(pos, mt)
    mt.text = eigenschaft_text(werte)


# Ticks im mscx: Viertel = 480
DAUER = {"whole": 4, "half": 2, "quarter": 1, "eighth": fractions.Fraction(1, 2),
         "16th": fractions.Fraction(1, 4), "32nd": fractions.Fraction(1, 8),
         "64th": fractions.Fraction(1, 16), "128th": fractions.Fraction(1, 32),
         "breve": 8, "long": 16}


def tpc_ton(tpc):
    return "FCGDAEB"[(tpc + 1) % 7], (tpc + 1) // 7 - 2


def mscx_noten(root):
    """Alle Noten des mscx: (staff_id, takt (0-basiert), onset, pitch, step, alter, Note-Element)."""
    out = []
    score = root.find("Score")
    for staff in score.findall("Staff"):
        sid = int(staff.get("id"))
        for t_i, takt in enumerate(staff.findall("Measure")):
            for voice in takt.findall("voice"):
                pos, faktor = fractions.Fraction(0), [fractions.Fraction(1)]
                for el in voice:
                    if el.tag == "location":
                        f = el.find("fractions")
                        if f is not None:
                            pos += fractions.Fraction(f.text)
                    elif el.tag == "Tuplet":
                        normal, actual = int(el.findtext("normalNotes")), int(el.findtext("actualNotes"))
                        faktor.append(faktor[-1] * fractions.Fraction(normal, actual))
                    elif el.tag == "endTuplet":
                        if len(faktor) > 1:
                            faktor.pop()
                    elif el.tag in ("Chord", "Rest"):
                        dt = el.findtext("durationType") or "quarter"
                        if dt == "measure":
                            d = fractions.Fraction(el.findtext("duration") or "4/4") * 4
                        else:
                            d = fractions.Fraction(DAUER.get(dt, 1))
                            punkte = int(el.findtext("dots") or 0)
                            d = d * (2 - fractions.Fraction(1, 2 ** punkte))
                        grace = any(el.find(g) is not None for g in
                                    ("acciaccatura", "appoggiatura", "grace4", "grace16", "grace32",
                                     "grace8after", "grace16after", "grace32after"))
                        if el.tag == "Chord":
                            for note in el.findall("Note"):
                                step, alter = tpc_ton(int(note.findtext("tpc")))
                                out.append((sid, t_i, pos, int(note.findtext("pitch")), step, alter, note, grace))
                        if not grace:
                            pos += d * faktor[-1]
    return out


DEUTSCH = {"c": ("C", 0), "d": ("D", 0), "e": ("E", 0), "f": ("F", 0), "g": ("G", 0),
           "a": ("A", 0), "h": ("B", 0), "b": ("B", -1)}


def ton_lesen(text):
    t = text.strip().lower().replace("#", "♯")
    m = re.fullmatch(r"([a-h])(isis|is|eses|es|s|♯♯|♯|♭♭|♭)?", t)
    if not m:
        raise Fehler(f"Ton nicht lesbar: {text}")
    step, alter = DEUTSCH[m[1]]
    zusatz = m[2] or ""
    alter += {"is": 1, "isis": 2, "♯": 1, "♯♯": 2, "es": -1, "s": -1, "eses": -2, "♭": -1, "♭♭": -2}.get(zusatz, 0)
    if m[1] == "b" and zusatz:
        raise Fehler(f"Ton nicht lesbar: {text}")
    return step, alter


# ------------------------------------------------------------------ Bauen

def quelle_einlesen(st, original, tmp, palette, stueck_titel):
    """Liest die Originaldatei ein und schreibt die erste Quelle des Stücks (Spec 02, 03)."""
    endung = original.suffix.lower()
    if endung in (".mid", ".midi"):
        vor = tmp / "spuren.mid"
        midi_je_hand(original, vor)
        xml = tmp / "midi.musicxml"
        mscore(vor, xml)
        baum = ET.parse(xml)
        merge_hands(baum)
        # Texte aus der MIDI-Datei (Meta-Ereignisse wie „creator:“) sind keine Noten: weg;
        # die Tempoangabe bleibt für das MIDI, wird aber nicht gezeichnet.
        for mel in baum.getroot().iter("measure"):
            for d in mel.findall("direction"):
                if d.find("direction-type/words") is not None:
                    mel.remove(d)
                elif d.find("direction-type/metronome") is not None:
                    d.find("direction-type/metronome").set("print-object", "no")
            for note in mel.findall("note"):
                for ly in note.findall("lyric"):
                    note.remove(ly)
    else:
        baum = musicxml_lesen(original)
    root = baum.getroot()
    work = root.find("work")
    if work is None or not (work.findtext("work-title") or "").strip():
        if work is None:
            work = ET.Element("work")
            root.insert(0, work)
        wt = work.find("work-title")
        if wt is None:
            wt = ET.SubElement(work, "work-title")
        wt.text = stueck_titel
    # Notenköpfe nach den Farben färben (Spec 03, 04)
    _, noten, _, _ = partitur_lesen(baum)
    for n in noten:
        farbe = palette[n.step][0]
        n.el.set("color", farbe)
        nh = n.el.find("notehead")
        if nh is None:
            nh = ET.Element("notehead")
            nh.text = "normal"
            # notehead steht vor staff/notations; MuseScore liest es auch weiter hinten
            n.el.append(nh)
        nh.set("color", farbe)
    abgeleitet = akkorde_in_baum(baum)
    eingang = tmp / "eingang.musicxml"
    musicxml_schreiben(baum, eingang)
    n_score = naechste_nummer(st.score)
    st.score.mkdir(parents=True, exist_ok=True)
    ziel = st.score / f"{nn(n_score)} {st.name}.mscz"
    mscore(eingang, ziel)
    return ziel, abgeleitet


def notiz_lesen(pfad):
    if pfad is None:
        return {}
    text = pfad.read_text(encoding="utf-8")
    out = {}
    for feld, schluessel in (("Quelle", "source"), ("Lizenz", "license"), ("Fassung", "edition")):
        m = re.search(rf"^\*\*{feld}:\*\*\s*(.+?)\s*$", text, re.M)
        if m:
            wert = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", m[1])
            out[schluessel] = wert.replace(";", ",")
    return out


def zeilen_einteilen(takte):
    zeilen, aktuell = [], []
    for t in takte:
        aktuell.append(t)
        grenze = 3 if any(len(x.noten) > 16 for x in aktuell) else 4
        if len(aktuell) >= grenze:
            if len(aktuell) > grenze:
                zeilen.append(aktuell[:-1])
                aktuell = aktuell[-1:]
            else:
                zeilen.append(aktuell)
                aktuell = []
    if aktuell:
        zeilen.append(aktuell)
    return zeilen


def probe_farbe(i):
    return "#%06X" % i


def blatt_bauen(st, quelle, werte, palette, tmp):
    """Baut PDF und MIDI aus der Quelle des Stücks (Spec 04). Gibt Zahlen für die Meldung zurück."""
    export = tmp / "export.musicxml"
    mscore(quelle, export)
    baum = ET.parse(export)
    takte, noten, symbole, zeilen_zahl = partitur_lesen(baum)
    rechte = set(range(1, zeilen_zahl // 2 + 1)) if zeilen_zahl > 1 else {1}
    namen = werte["names"]

    # MIDI aus einer Kopie ohne Akkordsymbole
    midi_baum = ET.parse(export)
    for mel in midi_baum.getroot().iter("measure"):
        for h in mel.findall("harmony"):
            mel.remove(h)
    midi_xml = tmp / "midi-export.musicxml"
    musicxml_schreiben(midi_baum, midi_xml)
    n_quelle = nummer(quelle)
    midi_ziel = st.midi(n_quelle)
    mscore(midi_xml, midi_ziel)

    # Fassung zum Zeichnen: alle übrigen Farben (Hälse, Balken …) weg, schwarz gezeichnet;
    # jede Note und jeder Abschnitt trägt eine eigene Probe-Farbe
    for el in baum.getroot().iter():
        if "color" in el.attrib and el.tag not in ("note", "notehead"):
            del el.attrib["color"]
    for n in noten:
        f = probe_farbe(n.idx + 1)
        n.el.set("color", f)
        nh = n.el.find("notehead")
        if nh is None:
            nh = ET.SubElement(n.el, "notehead")
            nh.text = "normal"
        nh.set("color", f)
    beschriftet = werte["chords"] or werte["tones"]
    texte = {}  # Probe-Farbe -> (Takt, Akkordname, Tonfolge, Einsatz)
    div = takt_divisions(baum)
    nr = 0x100000
    for t_i, takt in enumerate(takte):
        abschn = abschnitte(takt)
        for h in takt.el.findall("harmony"):
            takt.el.remove(h)
        if not beschriftet:
            continue
        for von, bis in abschn:
            nr += 1
            sym = next((a for a in takt.symbole if a.onset == von), None)
            name = symbol_name(sym, namen) if sym is not None else ""
            folge = tonfolge(takt.noten, von, bis, rechte, namen, einzeilig=zeilen_zahl == 1)
            if not name and not folge.strip("–"):
                continue
            h = harmony_element(("C", 0), "none", None, [], int(von * div) or None, "N.C.")
            h.set("color", probe_farbe(nr))
            harmony_einsetzen(takt.el, h)
            texte[probe_farbe(nr).lower()] = (t_i, name if werte["chords"] else "",
                                             folge if werte["tones"] else "", von)
    # Umbruch und Taktnummern
    for mel in baum.getroot().iter("measure"):
        for p in mel.findall("print"):
            for a in ("new-system", "new-page"):
                p.attrib.pop(a, None)
    zeilen = zeilen_einteilen(takte)
    for zeile in zeilen[1:]:
        mel = zeile[0].el
        p = mel.find("print")
        if p is None:
            p = ET.Element("print")
            mel.insert(0, p)
        p.set("new-system", "yes")
    erste = takte[0].el
    p = erste.find("print")
    if p is None:
        p = ET.Element("print")
        erste.insert(0, p)
    for mn in p.findall("measure-numbering"):
        p.remove(mn)
    ET.SubElement(p, "measure-numbering").text = "system" if werte["bar-numbers"] else "none"
    # Text-Richtungen mit unseren alten Tonfolgen entfernen ist nicht nötig; fremde bleiben.
    zeichnung = tmp / "blatt.musicxml"
    musicxml_schreiben(baum, zeichnung)
    for alt in tmp.glob("blatt-*.svg"):
        alt.unlink()
    mscore(zeichnung, tmp / "blatt.svg", pruefen=tmp / "blatt-1.svg")
    seiten = sorted(tmp.glob("blatt-*.svg"), key=lambda p: int(p.stem.split("-")[1]))
    probe_farben = {probe_farbe(n.idx + 1).lower() for n in noten} | set(texte)

    fuss = fusszeile(werte)
    html_seiten, gefunden, ab_gefunden = [], set(), set()
    for seite in seiten:
        svg = seite.read_text(encoding="utf-8")
        svg = svg[svg.index("<svg"):]
        svg, g, ab = seite_zeichnen(svg, noten, texte, werte, palette, zeilen_zahl, fuss, probe_farben)
        gefunden |= g
        ab_gefunden |= ab
        html_seiten.append(svg)
    fehlend = [n for n in noten if n.idx not in gefunden]
    if fehlend:
        raise Fehler(f"{len(fehlend)} Notenköpfe im Blatt nicht gefunden (erste in Takt {takte[fehlend[0].takt].nummer})")
    if beschriftet and set(texte) - ab_gefunden:
        raise Fehler(f"{len(set(texte) - ab_gefunden)} Beschriftungen nicht gesetzt")
    st.sheet.mkdir(parents=True, exist_ok=True)
    pdf = st.blatt(n_quelle)
    drucken(html_seiten, pdf, tmp)
    return {"noten": len(noten), "takte": len(takte), "seiten": len(seiten), "pdf": pdf, "midi": midi_ziel}


def fusszeile(werte):
    teile = []
    if werte.get("source"):
        teile.append(f"Quelle: {werte['source']}")
    if werte.get("license"):
        lz = f"Lizenz: {werte['license']}"
        if re.search(r"BY-SA", werte["license"], re.I):
            lz += ". Dieses Blatt steht unter derselben Lizenz."
        teile.append(lz)
    if werte.get("edition"):
        teile.append(f"Fassung: {werte['edition']}")
    if werte.get("chords-derived") and werte["chords"]:
        teile.append("Akkorde abgeleitet, ohne Gewähr")
    return " · ".join(teile)


ZAHL = r"-?\d+(?:\.\d+)?(?:e-?\d+)?"


def transform(tag):
    m = re.search(r"matrix\(([^)]*)\)", tag)
    if m:
        return tuple(float(v) for v in re.findall(ZAHL, m[1]))
    m = re.search(r"translate\(([^)]*)\)", tag)
    if m:
        v = [float(x) for x in re.findall(ZAHL, m[1])] + [0.0]
        return 1.0, 0.0, 0.0, 1.0, v[0], v[1]
    return 1.0, 0.0, 0.0, 1.0, 0.0, 0.0


def _pfad_punkte(d):
    n = [float(v) for v in re.findall(ZAHL, d)]
    return n[0::2], n[1::2]


def seite_zeichnen(svg, noten, texte, werte, palette, zeilen_zahl, fuss, probe_farben):
    vb = [float(v) for v in re.search(r'viewBox="([^"]+)"', svg)[1].split()]
    breite, hoehe = vb[2], vb[3]
    s = breite / 2977.2  # Maßstab gegenüber MuseScore 4.5.2, für den die Werte des Prototyps galten
    linien = sorted({float(y) for y in re.findall(r'<polyline class="StaffLines"[^>]*points="' + ZAHL + r',(' + ZAHL + r')', svg)})
    systeme = [(linien[i], linien[i + 4]) for i in range(0, len(linien) - 4, 5)]
    koepfe = []  # (Note, cx, cy, r)
    gefunden = set()
    for tag in re.findall(r'<path class="Note"[^>]*>', svg):
        m = re.search(r'fill="(#[0-9a-fA-F]{6})"', tag)
        if not m or m[1].lower() not in probe_farben:
            continue
        idx = int(m[1][1:], 16) - 1
        if idx >= len(noten):
            continue
        a, b, c, d, e, f = transform(tag)
        xs0, ys0 = _pfad_punkte(re.search(r' d="([^"]*)"', tag)[1])
        xs = [a * x + c * y + e for x, y in zip(xs0, ys0)]
        ys = [b * x + d * y + f for x, y in zip(xs0, ys0)]
        cx, cy, r = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, (max(xs) - min(xs)) * 0.95
        gefunden.add(idx)
        koepfe.append((noten[idx], cx, cy, r))

    def system_von(note, cy):
        kand = [k for k in range(len(systeme)) if k % zeilen_zahl == (note.staff - 1) % zeilen_zahl]
        kand = kand or list(range(len(systeme)))
        return min(kand, key=lambda k: abs(cy - sum(systeme[k]) / 2))

    marken = []
    if werte["color"] and systeme:
        gruppen = collections.defaultdict(list)
        for kopf in koepfe:
            n = kopf[0]
            if not n.farbe or n.farbe == "#000000":
                continue
            gruppen[(system_von(n, kopf[2]), n.takt, n.onset)].append(kopf)
        zentren = collections.defaultdict(list)
        for (sy, _, _), g in gruppen.items():
            zentren[sy].append(sum(k[1] for k in g) / len(g))
        for (sy, _, _), g in gruppen.items():
            cx = sum(k[1] for k in g) / len(g)
            r = max(k[3] for k in g)
            if werte["shape"] == "circle":
                for n, x, y, rr in g:
                    marken.append(f'<ellipse cx="{x:.1f}" cy="{y:.1f}" rx="{rr*0.8:.1f}" ry="{rr*0.6:.1f}" {farbe_attr(n, palette)}/>')
                continue
            oben, unten = systeme[sy]
            oben = min([oben] + [k[2] - 0.6 * k[3] for k in g])
            unten = max([unten] + [k[2] + 0.6 * k[3] for k in g])
            abstand = min((abs(cx - z) for z in zentren[sy] if abs(cx - z) > 1), default=4 * r)
            halb = max(min(r, abstand / 2 - 0.8 * s), r * 0.15)
            streifen = sorted(g, key=lambda k: k[0].midi)
            breite_s = 2 * halb / len(streifen)
            for i, (n, _, _, _) in enumerate(streifen):
                x0 = cx - halb + i * breite_s
                marken.append(f'<rect x="{x0:.1f}" y="{oben:.1f}" width="{breite_s:.1f}" height="{unten-oben:.1f}" {farbe_attr(n, palette)}/>')

    # Beschriftung: Lage aus den Glyphen von MuseScore, x am ersten Ton des Abschnitts
    glyphen = collections.defaultdict(list)
    for tag in re.findall(r'<path class="Harmony"[^>]*>', svg):
        m = re.search(r'fill="(#[0-9a-fA-F]{6})"', tag)
        d = re.search(r' d="([^"]+)"', tag)
        if m and d and m[1].lower() in texte:
            xs, ys = _pfad_punkte(d[1])
            glyphen[m[1].lower()].append((min(xs), max(ys)))
    beschriftung, ab_gefunden = [], set()

    # Probe-Farben schwarz
    svg = re.sub(r'(fill|stroke)="(#[0-9a-fA-F]{6})"',
                 lambda m: f'{m[1]}="#000000"' if m[2].lower() in probe_farben else m[0], svg)
    eintraege = []
    for farbe, gl in glyphen.items():
        t_i, name, folge, von = texte[farbe]
        x = min(g[0] for g in gl)
        base = max(g[1] for g in sorted(gl)[:1])
        erste = [k for k in koepfe if k[0].takt == t_i and k[0].onset == von]
        if erste:
            x = min(k[1] - k[3] / 2 for k in erste)
        eintraege.append([x, base, t_i, name, folge, farbe])
        ab_gefunden.add(farbe)
    # Platzmangel je Takt
    darunter_takte = set()
    groesse_a, groesse_t = 68 * s, 75 * s
    reihen = collections.defaultdict(list)
    for e in eintraege:
        reihen[round(e[1] / (200 * s))].append(e)
    for reihe in reihen.values():
        reihe.sort()
        for i, e in enumerate(reihe):
            b = textbreite(e[3], groesse_a) + (textbreite("   " + e[4], groesse_t) if e[4] else 0)
            if i + 1 < len(reihe) and e[0] + b > reihe[i + 1][0] - 20 * s:
                darunter_takte.add(e[2])
    for x, base, t_i, name, folge, _ in eintraege:
        if werte["tones-position"] == "beside" and t_i not in darunter_takte:
            teile = [(name, "a", groesse_a)] if name else []
            if folge:
                teile.append((("   " if name else "") + folge, "t", groesse_t))
            beschriftung.append(textzeile(x, base - 42 * s, teile))
        else:
            if name:
                beschriftung.append(textzeile(x, base - 66 * s, [(name, "a", 50 * s)]))
            if folge:
                beschriftung.append(textzeile(x, base - (16 * s if name else 40 * s), [(folge, "t", 40 * s)]))
    svg = re.sub(r'<path class="Harmony" [^>]*/>\s*', "", svg)
    if not werte["bar-numbers"]:
        svg = re.sub(r'<path class="MeasureNumber" [^>]*/>\s*', "", svg)
    if fuss:
        groesse_f = 32 * s
        zeilen_f = fusszeilen(fuss, breite * 0.86, groesse_f)
        for i, zeile in enumerate(zeilen_f):
            y = hoehe - hoehe * 0.025 - (len(zeilen_f) - 1 - i) * groesse_f * 1.25
            beschriftung.append(f'<text x="{breite*0.07:.1f}" y="{y:.1f}" class="f" '
                                f'font-size="{groesse_f:.0f}">{html.escape(zeile)}</text>')
    ende = svg.rindex("</svg>")
    svg = svg[:ende] + "".join(beschriftung) + svg[ende:]
    if marken:
        at = svg.index('<polyline class="StaffLines"')
        svg = svg[:at] + "".join(marken) + svg[at:]
    return svg, gefunden, ab_gefunden


def fusszeilen(text, max_breite, groesse):
    """Bricht die Fußzeile an Leerzeichen um, damit nichts rechts abgeschnitten wird (Befund B3)."""
    zeilen, aktuell = [], ""
    for wort in text.split(" "):
        probe = (aktuell + " " + wort).strip()
        if aktuell and len(probe) * groesse * 0.5 > max_breite:
            zeilen.append(aktuell)
            aktuell = wort
        else:
            aktuell = probe
    if aktuell:
        zeilen.append(aktuell)
    return zeilen


def farbe_attr(n, palette):
    deckung = palette.get(n.step, FARBEN[n.step])[1]
    return f'fill="{n.farbe}" fill-opacity="{deckung:g}"'


def textbreite(text, groesse):
    return len(text) * groesse * 0.55


def textzeile(x, y, teile):
    """Eine Textzeile aus (Text, Schrift, Größe); ♯ und ♭ stehen kleiner und hochgestellt."""
    out, lage = [], 0
    for text, klasse, groesse in teile:
        for stueck in re.split("([♯♭])", text):
            if not stueck:
                continue
            hoch = stueck in "♯♭"
            neu = -0.38 * groesse if hoch else 0
            out.append(f'<tspan class="{"z" if hoch else klasse}" font-size="{groesse * (0.72 if hoch else 1):.0f}" '
                       f'dy="{neu - lage:.1f}">{html.escape(stueck)}</tspan>')
            lage = neu
    return f'<text x="{x:.1f}" y="{y:.1f}" xml:space="preserve">{"".join(out)}</text>'


def drucken(seiten, pdf, tmp):
    css = ("<!doctype html><meta charset=\"utf-8\"><style>@page{size:210mm 297mm;margin:0}html,body{margin:0}"
           "div{height:296.5mm;overflow:hidden;break-after:page}div:last-child{height:296mm;break-after:auto}"
           "svg{display:block;width:209mm;height:295.4mm}")
    fonts = schriften_ordner()
    if fonts:
        for name, datei in (("fett", "Edwin-Bold.otf"), ("kursiv", "Edwin-Italic.otf"), ("normal", "Edwin-Roman.otf")):
            if (fonts / datei).is_file():
                daten = base64.b64encode((fonts / datei).read_bytes()).decode()
                css += f"@font-face{{font-family:{name};src:url(data:font/otf;base64,{daten})}}"
    css += ("text{fill:#000}.a{font-family:fett,serif;font-weight:bold}.t{font-family:kursiv,serif;font-style:italic}"
            ".z{font-family:kursiv,serif}.f{font-family:normal,serif}</style>")
    seite = tmp / "blatt.html"
    seite.write_text(css + "".join(f"<div>{s}</div>" for s in seiten), encoding="utf-8")
    if pdf.exists():
        pdf.unlink()
    r = subprocess.run([chrome_pfad(), "--headless", "--disable-gpu", "--no-pdf-header-footer",
                        f"--print-to-pdf={pdf}", seite.as_uri()], capture_output=True, text=True, timeout=180)
    if not pdf.exists() or pdf.stat().st_size == 0:
        raise Fehler(f"Chrome hat das PDF nicht geschrieben ({(r.stderr or '').strip()[-200:]})")


def pdf_seiten(pdf):
    return len(re.findall(rb"/Type\s*/Page[^s]", pdf.read_bytes()))


# --------------------------------------------------------------- Befehle

def cmd_check(args):
    ok = True
    if sys.platform != "darwin":
        print("fehlt: macOS")
        ok = False
    m = mscore_pfad()
    try:
        r = subprocess.run([m, "--version"], capture_output=True, text=True, timeout=60)
        v = (r.stdout or r.stderr).strip()
        if r.returncode == 0 and v:
            print(f"ok: MuseScore {v.split()[-1]} ({m})")
        else:
            raise OSError(v)
    except (OSError, subprocess.TimeoutExpired):
        print(f"fehlt: MuseScore des Arbeitspferds worker-muse-score ({m})")
        ok = False
    c = chrome_pfad()
    if os.path.isfile(c) and os.access(c, os.X_OK):
        print(f"ok: Google Chrome ({c})")
    else:
        print(f"fehlt: Google Chrome ({c})")
        ok = False
    return 0 if ok else 1


def cmd_status(args):
    st = Stueck(args.projekt, args.stueck)
    print(f"schublade: {st.ordner if st.ordner.is_dir() else 'keine'}")
    q = st.quelle()
    print(f"quelle: {q if q else 'keine'}")
    if q:
        b = st.blatt(nummer(q))
        print(f"blatt: {b if b.exists() else 'keines'}")
        _, root = mscz_lesen(q)
        print(f"einstellungen: {eigenschaft_text(eigenschaft_lesen(root)) or 'keine'}")
    else:
        pdfs = sorted(st.sheet.glob("*.pdf")) if st.sheet.is_dir() else []
        print(f"blatt: {pdfs[0] if pdfs else 'keines'}")
        originale = st.originale()
        print(f"original: {originale[-1] if originale else 'keines'}")
    return 0


def groesse_text(n):
    return f"{n} Bytes" if n < 1024 else f"{n / 1024:.1f} KB" if n < 1024 * 1024 else f"{n / 1024 / 1024:.1f} MB"


def cmd_holen(args):
    st = Stueck(args.projekt, args.stueck)
    if args.plan:
        # Befund B4: Größe vor dem Laden nennen, ohne etwas zu schreiben
        url = args.url
        if url.startswith(("http://", "https://")):
            req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "sheet-music/" + VERSION})
            with urllib.request.urlopen(req, timeout=60) as r:
                laenge = r.headers.get("Content-Length")
            name = urllib.parse.unquote(pathlib.PurePosixPath(urllib.parse.urlparse(url).path).name) or "download"
            print(f"datei: {name}")
            print(f"größe: {groesse_text(int(laenge)) if laenge else 'unbekannt'}")
        else:
            quelle = pathlib.Path(url).expanduser()
            if not quelle.is_file():
                raise Fehler(f"Datei fehlt: {quelle}")
            print(f"datei: {quelle.name}")
            print(f"größe: {groesse_text(quelle.stat().st_size)}")
            name = quelle.name
        if name.lower().endswith(".zip"):
            # Befund B6: bei einem Archiv die enthaltenen Dateien nennen; geladen wird nur in einen
            # temporären Ordner, im Projekt entsteht nichts
            with tempfile.TemporaryDirectory() as t:
                roh = pathlib.Path(t) / "archiv.zip"
                if url.startswith(("http://", "https://")):
                    req = urllib.request.Request(url, headers={"User-Agent": "sheet-music/" + VERSION})
                    with urllib.request.urlopen(req, timeout=120) as r:
                        roh.write_bytes(r.read())
                else:
                    shutil.copyfile(pathlib.Path(url).expanduser(), roh)
                with zipfile.ZipFile(roh) as z:
                    for info in z.infolist():
                        if not info.is_dir():
                            print(f"enthält: {info.filename} ({groesse_text(info.file_size)})")
        print(f"ziel: {st.source}/")
        return 0
    st.source.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as t:
        roh = pathlib.Path(t) / "download"
        url = args.url
        if url.startswith(("http://", "https://")):
            req = urllib.request.Request(url, headers={"User-Agent": "sheet-music/" + VERSION})
            with urllib.request.urlopen(req, timeout=120) as r:
                roh.write_bytes(r.read())
            name = urllib.parse.unquote(pathlib.PurePosixPath(urllib.parse.urlparse(url).path).name) or "download"
        else:
            quelle = pathlib.Path(url).expanduser()
            if not quelle.is_file():
                raise Fehler(f"Datei fehlt: {quelle}")
            shutil.copyfile(quelle, roh)
            name = quelle.name
        if args.member or name.lower().endswith(".zip"):
            with zipfile.ZipFile(roh) as z:
                member = args.member or next((n for n in z.namelist() if n.lower().endswith(NOTEN_ENDUNGEN)), None)
                if member is None or member not in z.namelist():
                    raise Fehler(f"im Archiv nicht gefunden: {args.member or 'Notendatei'}; enthalten: {', '.join(z.namelist())}")
                daten = z.read(member)
                name = pathlib.PurePosixPath(member).name
        else:
            daten = roh.read_bytes()
    if not name.lower().endswith(NOTEN_ENDUNGEN):
        raise Fehler(f"kein Notenformat: {name}")
    ziel = st.source / f"{nn(naechste_nummer(st.source))} {name}"
    ziel.write_bytes(daten)
    print(f"geschrieben: {ziel}")
    return 0


def cmd_notiz(args):
    st = Stueck(args.projekt, args.stueck)
    originale = st.originale()
    if not originale:
        raise Fehler("keine Originaldatei in @Source/")
    original = originale[-1]
    ziel = st.source / f"{nn(nummer(original))} {st.name} – Quelle.md"
    heute = datetime.date.today().isoformat()
    link = f"[{args.source}]({args.link})" if args.link else args.source
    datei = original.name[len(nn(nummer(original))) + 1:]
    zeilen = [f"# {st.name} – Quelle", "", f"**Datum:** {heute}", "**Status:** Notiz",
              f"**Quelle:** {link}",
              f"**Datei:** [{datei}]({args.file_link})" if args.file_link else f"**Datei:** {datei}",
              f"**Lizenz:** {args.license}"]
    if args.edition:
        zeilen.append(f"**Fassung:** {args.edition}")
    zeilen += [f"**Geladen:** {heute}", ""]
    ziel.write_text("\n".join(zeilen), encoding="utf-8")
    print(f"geschrieben: {ziel}")
    return 0


def cmd_bauen(args):
    st = Stueck(args.projekt, args.stueck)
    gesagt = {}
    for k in STANDARD:
        v = getattr(args, k.replace("-", "_"))
        if v is not None:
            gesagt[k] = wert_lesen(k, v)
    kette, palette = einstellungen_kette(st.projekt)
    quelle = st.quelle()
    with tempfile.TemporaryDirectory() as t:
        tmp = pathlib.Path(t)
        neu = quelle is None
        if neu:
            originale = st.originale()
            if not originale:
                raise Fehler("keine Originaldatei in @Source/ und keine Quelle in @Score/")
            original = originale[-1]
            if original.suffix.lower() == ".pdf":
                st.sheet.mkdir(parents=True, exist_ok=True)
                ziel = st.sheet / f"{nn(naechste_nummer(st.sheet))} {st.name}.pdf"
                shutil.copyfile(original, ziel)
                print(f"geschrieben: {ziel}")
                print("nur-pdf: Akkorde, Tonfolge und Farbe fehlen")
                return 0
            quelle, abgeleitet = quelle_einlesen(st, original, tmp, palette, args.stueck)
            print(f"geschrieben: {quelle}")
            name, root = mscz_lesen(quelle)
            vorher = notiz_lesen(st.notiz())
            vorher["chords-derived"] = abgeleitet
            if "color" not in gesagt:
                gesagt["color"] = kette.get("color", STANDARD["color"])
        else:
            name, root = mscz_lesen(quelle)
            vorher = eigenschaft_lesen(root)
        jetzt = dict(vorher)
        jetzt.update(gesagt)
        geaendert = [k for k in gesagt if vorher.get(k) != gesagt[k]]
        if neu or geaendert:
            eigenschaft_schreiben(root, jetzt)
            mscz_schreiben(quelle, name, root)
            if not lesbar(quelle):
                raise Fehler(f"{quelle.name} nach dem Schreiben nicht lesbar")
        werte = dict(STANDARD)
        werte.update({k: v for k, v in kette.items() if k in STANDARD})
        werte.update(jetzt)
        ergebnis = blatt_bauen(st, quelle, werte, palette, tmp)
    print(f"geschrieben: {ergebnis['pdf']}")
    print(f"geschrieben: {ergebnis['midi']}")
    print("geändert: " + (", ".join(f"{k}: {wert_text(jetzt[k])}" for k in geaendert) if geaendert else "nichts"))
    print("unverändert: " + ", ".join(f"{k}: {wert_text(werte[k])}" for k in STANDARD if k not in geaendert))
    print(f"noten: {ergebnis['noten']}, takte: {ergebnis['takte']}, seiten: {ergebnis['seiten']}")
    return 0


def cmd_finger(args):
    st = Stueck(args.projekt, args.stueck)
    quelle = st.quelle()
    if quelle is None:
        raise Fehler("das Stück hat keine Quelle in @Score/ (nur PDF?); ein Fingersatz ist nicht möglich")
    step, alter = ton_lesen(args.ton)
    hand = {"rechts": 1, "links": 2}[args.hand]
    name, root = mscz_lesen(quelle)
    noten = [n for n in mscx_noten(root) if n[0] == hand and n[1] == args.takt - 1 and not n[7]]
    passend = sorted([n for n in noten if n[4] == step and n[5] == alter], key=lambda n: (n[2], n[3]))
    tn = tonname(step, alter, "german").lower()
    if not passend:
        print(f"mehrdeutig: kein {tn} in Takt {args.takt} {args.hand}")
        return 3
    if args.nr:
        einsaetze = sorted({n[2] for n in passend})
        if args.nr > len(passend):
            print(f"mehrdeutig: nur {len(passend)}-mal {tn} in Takt {args.takt} {args.hand}")
            return 3
        ziel = passend[args.nr - 1]
    else:
        erster = passend[0][2]
        gleich = [n for n in passend if n[2] == erster]
        if len(gleich) > 1:
            print(f"mehrdeutig: {tn} klingt in Takt {args.takt} {args.hand} zugleich in {len(gleich)} Oktaven")
            return 3
        ziel = gleich[0]
    note = ziel[6]
    oktave = (ziel[3] - alter) // 12 - 1
    for f in note.findall("Fingering"):
        note.remove(f)
    if args.finger != "weg":
        if args.finger not in ("1", "2", "3", "4", "5"):
            raise Fehler("Finger 1 bis 5 oder weg")
        fg = ET.Element("Fingering")
        ET.SubElement(fg, "text").text = args.finger
        kinder = list(note)
        pos = next((i for i, c in enumerate(kinder) if c.tag == "pitch"), len(kinder))
        note.insert(pos, fg)
    mscz_schreiben(quelle, name, root)
    if not lesbar(quelle):
        raise Fehler(f"{quelle.name} nach dem Schreiben nicht lesbar")
    zaehl = f", {args.nr}." if args.nr else ""
    was = "Finger weg" if args.finger == "weg" else f"Finger {args.finger}"
    print(f"gefunden: Takt {args.takt} {args.hand}, {tn}{oktave}{zaehl}: {was}")
    return 0


def cmd_standard(args):
    ms = pathlib.Path(args.masterspace).resolve()
    if ms.name != "@":
        ms = ms / "@"
    if not ms.is_dir():
        raise Fehler(f"kein Masterspace: {ms}")
    datei = ms / "@!Settings" / "sheet-music.yaml"
    daten = yaml_lesen(datei) if datei.is_file() else {}
    k = args.schluessel
    if k not in STANDARD:
        raise Fehler(f"unbekannte Einstellung: {k}")
    if args.wert == "weg":
        daten.pop(k, None)
        aktion = "entfernt"
    else:
        v = wert_lesen(k, args.wert)
        if v == STANDARD[k]:
            daten.pop(k, None)
            aktion = "entfernt"
        else:
            daten[k] = v
            aktion = "geschrieben"
    if args.modus == "plan":
        print(f"plan: {datei}: " + (f"{k} heraus" if aktion == "entfernt" else f"{k}: {wert_text(daten[k])}"))
        return 0
    if daten:
        datei.parent.mkdir(parents=True, exist_ok=True)
        yaml_schreiben(datei, daten)
        print(f"{aktion}: {datei}: {k}")
    else:
        if datei.exists():
            datei.unlink()
        print(f"entfernt: {datei}")
    return 0


def parser():
    p = argparse.ArgumentParser(prog="sheet_music.py")
    sub = p.add_subparsers(dest="befehl", required=True)
    sub.add_parser("check")
    s = sub.add_parser("status")
    s.add_argument("projekt")
    s.add_argument("stueck")
    s = sub.add_parser("holen")
    s.add_argument("projekt")
    s.add_argument("stueck")
    s.add_argument("url")
    s.add_argument("--member")
    s.add_argument("--plan", action="store_true")
    s = sub.add_parser("notiz")
    s.add_argument("projekt")
    s.add_argument("stueck")
    s.add_argument("--source", required=True)
    s.add_argument("--license", required=True)
    s.add_argument("--edition")
    s.add_argument("--link")
    s.add_argument("--file-link")
    s = sub.add_parser("bauen")
    s.add_argument("projekt")
    s.add_argument("stueck")
    for k in STANDARD:
        s.add_argument("--" + k)
    s = sub.add_parser("finger")
    s.add_argument("projekt")
    s.add_argument("stueck")
    s.add_argument("takt", type=int)
    s.add_argument("hand", choices=("rechts", "links"))
    s.add_argument("ton")
    s.add_argument("finger")
    s.add_argument("--nr", type=int)
    s = sub.add_parser("standard")
    s.add_argument("masterspace")
    s.add_argument("schluessel")
    s.add_argument("wert")
    s.add_argument("modus", choices=("plan", "yes"))
    return p


def main(argv=None):
    try:
        args = parser().parse_args(argv)
    except SystemExit as e:
        return 2 if e.code else 0
    befehle = {"check": cmd_check, "status": cmd_status, "holen": cmd_holen, "notiz": cmd_notiz,
               "bauen": cmd_bauen, "finger": cmd_finger, "standard": cmd_standard}
    try:
        return befehle[args.befehl](args)
    except Mehrdeutig as e:
        print(f"mehrdeutig: {e}")
        return 3
    except Fehler as e:
        print(f"fehler: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
