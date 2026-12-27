# STATUS — skill-sheet-music 0.1.0

Umsetzungsplan Memo 26, freigegeben in Memo 27.

| # | Schritt | Stand | Ergebnis |
|---|---|---|---|
| 1 | Paket-Repo anlegen | ☑ | Manifest, LICENSE, NOTICE, README-Gerüst |
| 2 | Skript: Gerüst, `check`, `status`, Ablage und Nummern | ☑ | `sheet_music.py`; Unit-Tests in `MSS-Sheet-Music/@Test/Unit/` |
| 3 | Einlesen MusicXML und MIDI | ☑ | B1 behoben: Mondscheinsonate mit zwei Notenzeilen, 69 Takte |
| 4 | Eigenschaft `sheet-music`, vier Stufen, `standard` | ☑ | Unit-Tests je Stufe und für die Datei im Masterspace |
| 5 | Akkorde ableiten, Tonfolge, Tonnamen | ☑ | Präludium: 30 von 35 Akkorden wie im Prototyp (Memo 28) |
| 6 | Blatt bauen | ☑ | Rechtecke, Streifen, Kreise, daneben/darunter, Taktnummern, Fußzeile; MIDI gleich Mutopia (`vergleich.py`) |
| 7 | Fingersatz | ☑ | `finger`, mehrdeutig mit Exit 3; Unit-Test: nur der Finger ändert sich |
| 8 | Holen und Notiz | ☑ | `holen` auch aus Zip, `notiz`; nur PDF legt das Blatt unverändert ab |
| 9 | `SKILL.md` und README | ☑ | nach Spec 01 und 06, feste Sätze; Prüfliste `anja-pruefen` ohne Befund |
| 10 | Läufer für headless Schritte | ☑ | `MSS-Sheet-Music/@Test/run.py`, an einem echten Transkript geprüft |
| 11 | Release-Kandidat | ☑ | 23 Unit-Tests über `worker-muse-score` 0.1.0 bestanden; Kurzprobe im Testprojekt (Memo 29); `rc2` mit B3, B4 (Memo 29); `rc3` mit B5, B6 (Memo 30); `rc4` mit B7 (Memo 32) |
