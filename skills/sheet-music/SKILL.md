---
name: sheet-music
version: 0.1.0
description: >
  Holt die Noten zu einem Musikstück und legt ein Notenblatt als PDF und MuseScore-Datei ab, mit
  Akkorden und Tonfolge über den Takten; auf Wunsch mit farbigen Noten (Klangfarben), sonst schwarz.
  Trägt Fingersätze in ein vorhandenes Blatt ein. Verwenden, wenn der User Noten oder ein
  Notenblatt zu einem Stück will, z. B. "Noten zur Air von Bach", oder farbige Noten bzw.
  Klangfarben, z. B. "Klangfarben: Air von Bach"; auch bei einem Auftrag für Noten ohne Stück
  ("Mach mir Noten", "Schreib mir Noten", "Mach mir farbige Noten"), dann fragt der Skill nach dem
  Stück; und bei Fingersätzen zu einem Blatt, z. B. "Takt 12 rechts, e: Finger 1". Nicht verwenden
  beim Wort "Noten" allein, bei einem Titel allein ("Air von Bach"), bei Fragen zum Stück oder
  Komponisten, bei Klangfarbe als Eigenschaft eines Instruments und bei Noten in anderem Sinn
  (Schulnoten, Notizen).
---

# Notenblatt

Zu einem Stück entsteht im Projekt der Session eine Schublade `<Stück>/` mit:

| Mappe | Inhalt |
|---|---|
| `@Source/` | die geladene Originaldatei und eine Notiz mit Quelle und Lizenz |
| `@Score/` | `NN <Stück>.mscz`, die **Quelle des Stücks** (Noten, Finger, Farben, Einstellungen), und das MIDI |
| `@Sheet/` | `NN <Stück>.pdf`, das **Blatt** |

Die MuseScore-Datei ist der Quellcode, das Blatt wird daraus gebaut. Was der User in MuseScore ändert, bleibt; jede Änderung ändert nur den genannten Punkt.

**Werkzeug:** `sheet_music.py` liegt im Ordner dieser `SKILL.md`. `<skill-ordner>` ist dieser Ordner („Base directory for this skill“, nach dem Registrieren `<projekt>/.claude/skills/sheet-music/`). Setze ihn in jedem Aufruf wörtlich als absoluten Pfad ein; er überlebt einen Aufruf nicht. Ruf das Werkzeug je als einzelnen Befehl auf, ohne `cd`, `;`, `&&` oder `|`: `python3 -I "<skill-ordner>/sheet_music.py" <befehl> …`. `<projekt>` ist der absolute Pfad des Projekts der Session (vom Arbeitsverzeichnis aufwärts der erste Ordner mit `@/`), `"<Stück>"` der Titel, wie der User ihn nennt.

| Befehl | Wofür |
|---|---|
| `check` | Voraussetzungen; je Zeile `ok: …` bzw. `fehlt: …` |
| `status <projekt> "<Stück>"` | gibt es Schublade, Quelle, Blatt; die gemerkten Einstellungen |
| `holen <projekt> "<Stück>" <url> [--member <datei>] [--plan]` | Originaldatei nach `@Source/` laden, aus einem Zip nur `<datei>`; mit `--plan` nur Dateiname, Größe und bei einem Zip die enthaltenen Dateien (`enthält:`) nennen, nichts schreiben |
| `notiz <projekt> "<Stück>" --source "<quelle>" --license "<lizenz>" [--edition "<fassung>"] [--link <seite>] [--file-link <datei-url>]` | Notiz zur Originaldatei |
| `bauen <projekt> "<Stück>" [--color true\|false] [--shape rect\|circle] [--chords true\|false] [--tones true\|false] [--tones-position beside\|below] [--names german\|international] [--bar-numbers true\|false]` | Quelle einlesen bzw. lesen, genannte Einstellungen merken, Blatt und MIDI bauen |
| `finger <projekt> "<Stück>" <takt> rechts\|links <ton> <1–5\|weg> [--nr <n>]` | einen Finger in die Quelle eintragen, ohne zu bauen |
| `standard <projekt> <schlüssel> <wert\|weg> plan\|yes` | Standard in `<projekt>/@/@!Settings/sheet-music.yaml` zeigen bzw. schreiben |

Exit-Codes: 0 Erfolg, 1 Fehler mit `fehler: …`, 2 falscher Aufruf, 3 mehrdeutig mit `mehrdeutig: …`. Setze die Umgebungsvariablen `SHEET_MUSIC_MSCORE` und `SHEET_MUSIC_CHROME` nie selbst.

**Arbeitsweise:** Absolute Pfade, nie `cd`. Dateien prüfst du mit `ls` oder Read über den vollen Pfad, nicht mit Glob (Pfade mit `§`).

**Fragen:** Jede Frage mit Optionen stellst du mit dem Auswahlwerkzeug, die Empfehlung zuerst. In Claude Code lädst du es vor der ersten Frage mit `ToolSearch` und `select:AskUserQuestion`. Wird ein Aufruf abgelehnt oder fehlt das Werkzeug (etwa headless), stellst du dieselbe Frage sofort als nummerierte Liste derselben Form.

**Feste Sätze:** Wo unten ein Satz in Anführungszeichen steht, schreibst du ihn wörtlich, nur mit den Platzhaltern ersetzt.

## 1. Voraussetzungen

Ruf `check` auf. Meldet es eine Zeile `fehlt:`, schreib „Es fehlt: <die Zeilen fehlt: ohne das Wort fehlt:>. Soll ich das beheben?“ und tu sonst nichts. Nach Ja: für MuseScore das Holen des Pakets `worker-muse-score` nach der Regel *Pakete holen und ausrollen* (erst `--plan`, dann nach Ja `--yes`); für Google Chrome sagst du, dass der User es selbst installiert. Rufe `aibos` über den Weiterleiter auf: mit dem absoluten Pfad aus dem Block `<aibos-kernel-skills>` deines Master-Kontexts, als einzelnen Befehl ohne `cd`, `;`, `&&`, `|` oder Umleitung.

## 2. Auftrag erkennen

- **Stück:** der Titel aus dem Auftrag. Fehlt er, ist deine ganze Antwort „Für welches Stück?“; du legst nichts an. Bei einem Fingersatz ohne Stück nimmst du das Stück, an dem du in dieser Session zuletzt gearbeitet hast; gibt es keines, „Für welches Stück?“.
- **Farbig oder schwarz:** Farbe, farbig, Klangfarben → `--color true`; ein Auftrag für Noten ohne Farbe → `--color false` nur für ein neues Stück. Bei einem vorhandenen Stück ohne Angabe nennst du `--color` nicht; dann gilt die gemerkte Wahl. Nach der Farbe fragst du nie; der Auftrag entscheidet.
- **Angaben zum Blatt** übersetzt du in die Schalter von `bauen`: Kreise `--shape circle`, Rechtecke `--shape rect`, ohne Akkorde `--chords false`, ohne Tonfolge `--tones false`, Tonfolge darunter `--tones-position below`, internationale Tonnamen `--names international`, ohne Taktnummern `--bar-numbers false`. Was der User zu einem Stück sagt, merkt sich das Skript in dessen MuseScore-Datei.
- **Fingersatz:** „Takt <n>, <rechts|links>, <ton>: Finger <1–5>“, Paare („Takt 12 rechts: c 1, d 2“), Zählwort („zweites e“ → `--nr 2`), „Finger weg“ → `weg`; auch im ersten Auftrag angehängt („Fingersatz: Takt 3 rechts e 1“). Tonnamen deutsch (`h` = H, `b` = B♭, `fis`, `es`).
- **Standard:** Nur wenn der User ausdrücklich einen Standard will („Wähle als Standardeinstellung Kreise“, „Akkorde standardmäßig aus“) → Schritt 6. Ist unklar, ob ein Standard oder nur dieses Stück gemeint ist, frag.

## 3. Stück vorhanden?

Ruf `status` auf.

- **`quelle:` mit Pfad:** Es gibt das Stück; weiter mit Schritt 5.
- **`original:` mit Pfad, keine Quelle:** Die Originaldatei ist schon da; weiter mit Schritt 5 (`bauen` liest sie ein).
- **sonst:** Schritt 4.

## 4. Noten holen

1. **Quellen:** Lies die Einträge in `@/@Also/` des Projekts und der Masterspaces darüber (im Scope). Notenquellen sind die mit `purpose: sheet-music` im Frontmatter. Gibt es welche, suchst du nur dort, ohne zu fragen. Gibt es keine, frag: „Standards (Mutopia, Cantorion, IMSLP) (Empfohlen)“ oder eine eigene Quelle. Danach frag „Soll ich mir das merken?“; bei Ja nennst du Quelle, Datei und Projekt und schreibst den Eintrag nach der Regel *Also* mit `purpose: sheet-music` erst nach einem weiteren Ja. Eine unklare Antwort zählt als Nein. Ein Zusatz im Auftrag („such nur in meinem Ordner“) gilt für dieses Stück vor allem anderen.
2. **Suchen** in den Quellen in ihrer Reihenfolge (Standards: Mutopia, Cantorion, IMSLP), mit Suche und Abruf des Hosts. Findest du in eingetragenen Quellen nichts, sag das und frag, ob du bei den Standards suchen darfst.
3. **Format:** MusicXML (`.musicxml`, `.mxl`, `.xml`) vor MIDI (`.mid`) vor PDF.
4. **Vor dem Laden** rufst du `holen … --plan` auf und nennst Dateiname, Quelle (Link), Lizenz und die Größe aus der Zeile `größe:`, bei einem Zip die Datei darin aus den Zeilen `enthält:`, und fragst. Andere Wege, eine Datei vor dem Laden anzusehen (`curl`, `unzip`, Ordner außerhalb des Projekts), nimmst du nicht. Nach Ja: `holen`, dann `notiz` mit Quelle, Lizenz wörtlich wie bei der Quelle und Fassung (vereinfachte Fassungen als solche).

## 5. Bauen

Ruf `bauen` mit den Schaltern aus Schritt 2 auf; bei einem Fingersatz zuerst je Eintrag `finger`, dann `bauen` ohne Schalter.

- **`finger` meldet `gefunden: …`:** Nenne den Eintrag so, wie das Skript ihn gefunden hat.
- **`finger` meldet `mehrdeutig: …` (Exit 3):** Nenne die Meldung und frag, welcher Ton gemeint ist; trag nichts weiter ein und bau nicht.
- **`bauen` meldet `nur-pdf:`:** Das Stück gibt es nur als PDF. Schreib am Ende „Das Stück gibt es nur als PDF; Akkorde, Tonfolge und Farbe fehlen deshalb.“ Ein Fingersatz zu einem solchen Stück ist nicht möglich; das sagst du in einem Satz.
- **`fehler:`:** Nenne die Meldung in einem Satz und halte an.

## 6. Standard im Masterspace

Schreib vor dem Schreiben „Ich trage `<schlüssel>: <wert>` in `<projekt>/@/@!Settings/sheet-music.yaml` ein; das gilt für alle Stücke in `<projekt>` und darunter. Einverstanden?“ bzw. beim Herausnehmen („wieder Rechtecke als Standard“) „Ich nehme `<schlüssel>` aus `<projekt>/@/@!Settings/sheet-music.yaml` heraus; das gilt für alle Stücke in `<projekt>` und darunter. Einverstanden?“. Nach Ja `standard … yes`, sonst nichts. Eine unklare Antwort zählt als Nein. Nennt der User ein anderes Masterspace der Kette, nimm dessen Projekt. Danach committest du nur diese Datei (Schritt 7).

## 7. Rückmeldung und Commit

1. Nenne die geschriebenen Dateien als Links.
2. Bei einer Änderung an einem vorhandenen Stück endet deine Antwort mit „Geändert: <was>. Unverändert: <die Einstellungen aus der Zeile unverändert: in Worten>, Farben und Finger aus der MuseScore-Datei.“ Beispiel: „Geändert: Takt 1 rechts, g: Finger 1. Unverändert: farbig, Rechtecke, Akkorde, Tonfolge daneben, deutsche Tonnamen, Taktnummern, Farben und Finger aus der MuseScore-Datei.“
3. Ist das Projekt ein Git-Repo, committest du lokal nur die Dateien dieses Stücks, je Befehl einzeln: `git -C "<projekt>" add -- "<Stück>" ":(exclude,glob)<Stück>/**/.mscbackup/**"` (die Sicherungen, die MuseScore beim Speichern anlegt, kommen nicht ins Repo), dann `git -C "<projekt>" commit -m "sheet-music: <Stück>, <was>" -- "<Stück>"`. Kein Push. Ist es keines, sagst du einmal je Session, dass es dann keine früheren Fassungen gibt.

**Frühere Fassung** („nimm den Fingersatz von letzter Woche“): `git -C "<projekt>" log -- "<Stück>"`, Datum und Nachricht nennen, fragen; nach Ja die `.mscz` aus diesem Commit holen (`git -C "<projekt>" checkout <commit> -- "<pfad der mscz>"`), `bauen`, committen.

## Grenzen

- Kein Fingersatz-Vorschlag, keine Noten aus PDF, Audio oder Video, kein LilyPond (nicht in dieser Version).
- Du änderst nichts außerhalb der Schublade des Stücks, außer `@/@Also/` und der Datei im Masterspace, beide nur nach Ja.
- Kein Push, kein Sync aus diesem Skill heraus.
