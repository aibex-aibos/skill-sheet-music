# skill-sheet-music

Skill `sheet-music` für AIbex AIBOS: baut zu einem Musikstück ein Notenblatt für Klavier und führt es mit dir weiter. Das Blatt zeigt die Noten, darüber die Akkorde mit der Tonfolge („ce–gce“), am Zeilenanfang die Taktnummer; auf Wunsch sind die Noten farbig hinterlegt („Klangfarben“). Fingersätze trägst du im Chat nach, ohne dass etwas anderes verloren geht.

## Voraussetzungen

| Was | Woher |
|---|---|
| macOS | — |
| AIBOS 0.12 oder neuer unter 1.0, Vault gebunden | `aibos --activate` |
| MuseScore 4.7.8 | kommt mit dem Paket `worker-muse-score` (Abhängigkeit), beim Holen nach Plan und Ja eingerichtet |
| Google Chrome | selbst installieren; damit entsteht das PDF |
| Python 3 | von macOS |

## Holen

```bash
aibos --fetch skill-sheet-music --to <projekt> --plan
aibos --fetch skill-sheet-music --to <projekt>
```

Der Plan zeigt auch das Einrichten von MuseScore. Ohne deine Zustimmung oder nach einem gescheiterten Einrichten gibt es den Skill nicht.

## Benutzen

| Du sagst | Ergebnis |
|---|---|
| „Noten zur Mondscheinsonate“ | schwarzes Blatt |
| „Klangfarben: Präludium C-Dur von Bach“ | farbiges Blatt mit Rechtecken |
| „Die Mondscheinsonate mit farbig hinterlegten Kreisen“ | farbiges Blatt mit Kreisen |
| „Mach mir Noten“ | Frage „Für welches Stück?“ |
| „Takt 12 rechts, e: Finger 1“ | derselbe Finger im Blatt, alles andere bleibt |
| „Wähle als Standardeinstellung Kreise“ | nach deinem Ja ein Eintrag in `@/@!Settings/sheet-music.yaml` |

Nicht ausgelöst wird der Skill vom Wort „Noten“ allein, von einem Titel allein, von Fragen zum Stück und von Klangfarbe als Eigenschaft eines Instruments.

## Ablage

```text
<Stück>/
├── @Source/   NN <Originaldatei>, NN <Stück> – Quelle.md
├── @Score/    NN <Stück>.mscz (Quelle des Stücks), NN <Stück>.mid
└── @Sheet/    NN <Stück>.pdf (Blatt)
```

Die MuseScore-Datei ist die Quelle: Was du dort in MuseScore änderst (Farben, Finger, Noten), bleibt beim nächsten Blatt erhalten. Nach jeder Änderung committet der Skill lokal nur die Dateien des Stücks; frühere Fassungen kommen aus Git.

## Einstellungen

| Einstellung | Standard | anders |
|---|---|---|
| Farbe | schwarz | farbig (Klangfarben) |
| Form | Rechtecke | Kreise |
| Akkorde | an | aus |
| Tonfolge | an, daneben | aus, darunter |
| Tonnamen | deutsch (H, B) | international (B, B♭) |
| Taktnummern | an | aus |

Was du zu einem Stück sagst, merkt sich die MuseScore-Datei dieses Stücks. Einen Standard für alle Stücke eines Projekts schreibt der Skill nur auf ausdrücklichen Wunsch nach `@/@!Settings/sheet-music.yaml`.

## Noten

Gesucht wird in deinen Notenquellen (Einträge in `@/@Also/` mit `purpose: sheet-music`), sonst bei Mutopia, Cantorion und IMSLP. Vor jedem Laden nennt der Skill Datei, Quelle, Lizenz und Größe. Eingelesen werden MusicXML und MIDI; gibt es ein Stück nur als PDF, legt der Skill es unverändert ab, ohne Akkorde und Farbe. Akkorde, die der Skill ableitet, sind Deutung; die Fußzeile sagt das.

## Lizenz

Apache-2.0, siehe `LICENSE` und `NOTICE`. MuseScore (GPL 3) kommt über `worker-muse-score` und ist nicht Teil dieses Pakets. Die Lizenz eines Blatts folgt der Lizenz der Noten, die es verwendet; sie steht in der Fußzeile.
