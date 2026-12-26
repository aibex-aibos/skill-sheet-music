# STATUS — skill-sheet-music 0.1.0

Umsetzungsplan Memo 26, freigegeben in Memo 27.

| # | Schritt | Stand | Ergebnis |
|---|---|---|---|
| 1 | Paket-Repo anlegen | ☑ | Manifest, LICENSE, NOTICE, README-Gerüst |
| 2 | Skript: Gerüst, `check`, `status`, Ablage und Nummern | ☑ | `sheet_music.py`; Unit-Tests in `MSS-Sheet-Music/@Test/Unit/` |
| 3 | Einlesen MusicXML und MIDI | ☑ | B1 behoben: Mondscheinsonate mit zwei Notenzeilen, 69 Takte |
| 4 | Eigenschaft `sheet-music`, vier Stufen, `standard` | ☑ | Unit-Tests je Stufe und für die Datei im Masterspace |
| 5 | Akkorde ableiten, Tonfolge, Tonnamen | ☑ | Präludium gegen den Prototyp verglichen (Memo 28) |
| 6 | Blatt bauen | ☑ | Rechtecke, Streifen, Kreise, daneben/darunter, Taktnummern, Fußzeile; MIDI gleich Mutopia (`vergleich.py`) |
| 7 | Fingersatz | ☑ | `finger`, mehrdeutig mit Exit 3; Unit-Test: nur der Finger ändert sich |
| 8 | Holen und Notiz | ☑ | `holen` auch aus Zip, `notiz`; nur PDF legt das Blatt unverändert ab |
| 9 | `SKILL.md` und README | ☐ | |
| 10 | Läufer für headless Schritte | ☐ | |
| 11 | Release-Kandidat `v0.1.0-rc1` | ☐ | wartet auf `worker-muse-score` |
