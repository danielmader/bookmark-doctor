# Bookmark Doctor

Prüft Firefox-Lesezeichen auf kaputte Links und repariert sie, **ohne Tags zu verlieren**.
Läuft als Textoberfläche (TUI) im Terminal, unter Linux, Windows und macOS.

![Profilauswahl](screenshots/bookmark-doctor%201.5.1%20-%20tui1.png)

![Diagnose und Korrektur](screenshots/bookmark-doctor%201.5.1%20-%20tui2.png)

| System | Profile von Firefox | Prüfung |
|---|---|---|
| Linux | `~/.mozilla/firefox`, `~/.config/mozilla/firefox` und das Flatpak (`~/.var/app/org.mozilla.firefox/`) | von Hand und in der CI |
| Windows | `%APPDATA%\Mozilla\Firefox` | in der CI und bei einem Anwender mit echtem Profil |
| macOS | `~/Library/Application Support/Firefox` | nur in der CI, noch nie auf einem echten Mac |

Die CI (GitHub Actions) startet bei jedem Push auf `testing` und `main` und bei jeder Pull Request
auf allen drei Systemen den echten Firefox der Runner und prüft damit die Profilsperre, das Lesen
bei laufendem Firefox und die Prüfung ohne Fenster. Ob Firefox aus dem Microsoft Store seine Profile am selben Ort ablegt, ist nicht geprüft.
Findet das Tool ein Profil nicht, das Profil mit seinem Pfad angeben: `-p <Pfad>` (der Pfad steht
in Firefox unter `about:support`).

Was es anders macht als Browser-Erweiterungen:

- **Tags bleiben erhalten.** Die Erweiterungs-API von Firefox kennt keine Tags. Ändert eine
  Erweiterung die URL, sind die Tags weg. Bookmark Doctor schreibt direkt in `places.sqlite`
  und nimmt Tags und Schlüsselwort auf die neue URL mit, so wie Firefox' eigener
  Bearbeiten-Dialog.
- **Wenig Fehlalarme.** „Tot“ heißt nur: Domain existiert nicht, HTTP 404/410 oder Domain
  geparkt. Botschutz (Cloudflare, Captcha, 403/429), langsame Server, Fehler und
  Intranet-Adressen bekommen eigene Kategorien. Ein toter Link gilt erst als **bestätigt (✔)**,
  wenn er bei zwei Prüfungen im Abstand von mindestens 20 Stunden tot war.
- **Zertifikate wie im Browser.** Fehlt dem Server ein Zwischenzertifikat, ergänzt Firefox
  es selbst; das Tool wertet solche Seiten deshalb normal. Abgelaufene oder falsche
  Zertifikate landen unter „Fehler“, mit dem Hinweis, dass die Seite erreichbar ist.
- **Weiterleitungen werden zu Vorschlägen.** Umgezogene Seiten und http→https kann man mit
  einer Taste übernehmen. Geht nur noch http, schlägt das Tool die http-Adresse vor. Ein
  Lesezeichen auf eine Startseite bleibt die Startseite, auch wenn sie auf eine andere Seite
  desselben Hosts (mit oder ohne `www.`) weiterleitet, z.B. auf `/de/` oder `/home.html`; nur ein
  Wechsel zu https oder `www.` wird vorgeschlagen.
- **Such-Lesezeichen ziehen mit um.** Ein Lesezeichen mit `%s` (eine Suche, meist mit Schlüsselwort)
  fragt das Tool mit dem Testwort `bookmarkdoctorprobe` ab. Einen neuen Vorschlag gibt es nur, wenn
  das Tool die Suche wie jeden Link als umgezogen erkennt (z.B. dauerhafte Weiterleitung, Wechsel zu
  https, nur noch http) und das Testwort in der neuen Adresse so oft steht wie `%s` im Lesezeichen,
  nicht vor dem Pfad und ohne eigenes `%s` der Antwort; an seine Stellen setzt der Vorschlag wieder
  `%s`. Kann das Tool `%s` bei einer dauerhaften Weiterleitung nicht so übertragen, steht die Suche
  unter „Seite weg?“. Bekommt das Testwort HTTP 404 oder 410, fragt das Tool noch mit „wasser“ und
  „water“, nur um zu sehen, ob die Suche überhaupt antwortet (manche Seiten antworten so, wenn sie
  nichts finden): Findet eines davon etwas, ist die Suche ok, sonst „Seite weg?“, nie „tot“. Aus
  diesen Wörtern entsteht nie ein Vorschlag. Steht `%s` vor dem Pfad (Rechnername, Port, Anmeldung)
  oder mischt das Lesezeichen `%s` und `%S`, prüft das Tool die Suche nicht.
- **Themawechsel?** Der Link geht, aber der Seitentitel hat kein Wort mit dem Titel des
  Lesezeichens gemeinsam. Oft hat die Domain einen neuen Besitzer (z.B. ein Online-Casino) oder
  die Seite heißt anders; manchmal ist der Titel nur vage. Der Detailbereich zeigt den aktuellen
  Seitentitel. Bekommt das Lesezeichen mit `e` einen passenden Titel, verlässt es die Kategorie,
  sobald die Änderung geschrieben ist (`a`).
- **Lesezeichen ohne Tag**, **doppelte Lesezeichen** und **URLs mit Tracker** (`utm_…`,
  `fbclid`, `gclid` …) sind eigene Kategorien. Für Tracker schlägt das Tool die bereinigte
  URL vor.
- **Whitelist:** Tracker-Parameter, die eine Seite wirklich braucht, lassen sich pro Domain
  erlauben, und ganze Domains (z.B. Intranet) lassen sich von der Prüfung ausnehmen.
- **Englisch und Deutsch.** Standard ist Englisch.
- **Zweite Meinung von Firefox.** Links mit Botschutz oder Fehler öffnet auf Wunsch ein
  Firefox ohne Fenster (Taste `f`, Befehl `firefox`). Manche Server weisen Programme ab oder
  versagen nur bei ihnen, im Browser geht die Seite. Zeigt Firefox echten Inhalt ohne
  HTTP-Fehler, gilt der Link als ok. Eine Seite ohne sichtbaren Text beurteilt das Tool nach
  ihrem Titel, wenn er ein Wort mit dem Titel des Lesezeichens teilt. Bekommt auch Firefox einen
  HTTP-Fehler (z.B. 403, 404 oder 503), zeigt einen Botschutz, „nicht gefunden“, die Startseite,
  eine Anmeldeseite oder eine geparkte Domain, steht das beim Link. Das dauert etwa 8–10
  Sekunden pro Link. Wird eine normale Prüfung danach wieder abgewiesen oder scheitert sie,
  bleibt das Urteil von Firefox 30 Tage lang stehen. Ein Such-Lesezeichen öffnet Firefox mit
  denselben Suchwörtern wie die normale Prüfung; „nicht gefunden“ im Titel zählt dort nicht.
- **Firefox Sync:** Das Tool führt die Sync-Zähler (`syncChangeCounter`) und die
  Löschmarken (Tombstones) so nach, wie Firefox' Quellcode es tut. Sync hat die
  geschriebenen Änderungen auf andere Geräte übertragen (siehe `STATUS.md`).

## Starten

```bash
uv run bookmark-doctor            # TUI, fragt nach dem Profil
uv run bookmark-doctor -p work    # TUI direkt mit Profil "work"
uv run bookmark-doctor profiles   # gefundene Profile anzeigen
uv run bookmark-doctor -p work check   # alle Links prüfen, ohne Oberfläche
uv run bookmark-doctor -p work firefox # Links mit Botschutz oder Fehler in einem Firefox ohne Fenster prüfen
uv run bookmark-doctor -p work apply   # vorgemerkte Änderungen schreiben
uv run bookmark-doctor categories      # alle Kategorien erklären
uv run bookmark-doctor --lang de       # Deutsch (wird gespeichert; zurück mit --lang en)
uv run bookmark-doctor --version       # Versionsnummer anzeigen
```

`check` druckt am Ende dieselbe Liste wie die Kategorie-Leiste der TUI: gleiche Namen,
gleiche Zahlen, mit demselben Symbol pro Kategorie. In der TUI hat jede Kategorie dazu eine
Farbe, und eine eigene Spalte zeigt die Pflege-Symbole einer Zeile (Themawechsel?,
Tracker, ohne Tag, doppelt). Was jede Kategorie bedeutet, zeigt `?` in der TUI oder `categories`.

Prüfen geht, während Firefox läuft (das Tool liest eine Kopie). **Schreiben geht nur bei
geschlossenem Firefox.** Bis dahin bleiben Änderungen vorgemerkt.

## Tasten in der TUI

| Taste | Wirkung |
|---|---|
| `?` | Hilfe: alle Kategorien und Tasten |
| `C` / `c` / `r` | alle Links / die angezeigte Liste (sind Zeilen markiert: nur diese) / Auswahl prüfen |
| `f` | Links mit Botschutz oder Fehler in der angezeigten Liste in einem Firefox ohne Fenster prüfen |
| `o` | Auswahl im Browser öffnen |
| `b` | die nächsten 10 Links der Liste als Tabs öffnen (nochmal `b`: die nächsten 10) |
| `Leertaste` / `m` | Zeile markieren / alle markieren; eine andere Kategorie oder Suche hebt die Markierung auf |
| `e` | bearbeiten: Titel, URL, Tags (beim Tippen schlägt es vorhandene Tags vor, `↓` wählt; ohne Vorschläge zeigt `↓` alle Tags); mit Wayback-Archiv, Vorschlag, Live-Prüfung; `Enter` in einem Feld speichert |
| `u` | vorgeschlagene URL übernehmen (neue Adresse, ohne Tracker) |
| `d` | zum Löschen vormerken |
| `i` | ignorieren: nur die Adresse (dieses Profil) oder die ganze Domain (alle Profile, kommt auf die Whitelist). Ignorierte Links werden nicht geprüft und zählen nicht als Problem. Auf einer ignorierten Zeile heißt `i` „Wieder beachten“ und nimmt Adresse und Domain zurück |
| `w` | Whitelist: Tracker-Parameter der Domain erlauben oder Domain nicht mehr prüfen |
| `x` | vorgemerkte Änderung verwerfen |
| `z` | letzten Schritt rückgängig machen (`i`, `w`, `e`, `u`, `d`, `x`; nur in dieser Sitzung, nicht nach `a`) |
| `a` | Änderungen in Firefox schreiben; solange es schreibt, ändert keine Taste die Vormerkungen |
| `p` | Profil wechseln |
| `/` | suchen |
| `L` | Sprache wechseln (startet die Oberfläche neu; Markierungen und Suche gehen verloren) |

Die Fußzeile zeigt die häufigen Tasten, bei Bedarf auf mehreren Zeilen. `f`, `u` und `x`
erscheinen nur, wenn ein Link der angezeigten Liste sie brauchen kann, `z` nur, wenn es etwas zurückzunehmen gibt. Alle Tasten stehen in der Hilfe (`?`).
Läuft schon eine Prüfung, fragt eine neue erst, ob sie die laufende abbrechen soll.

## Einstellungen

Sprache und Whitelist stehen in `settings.json` und gelten für alle Profile. Die Datei liegt unter
Linux in `~/.config/bookmark-doctor/`, unter Windows in `%APPDATA%\bookmark-doctor\`, unter macOS
in `~/Library/Application Support/bookmark-doctor/`. Ist `XDG_CONFIG_HOME` auf einen absoluten
Pfad gesetzt, gilt auf jedem System `$XDG_CONFIG_HOME/bookmark-doctor/`. Die TUI schreibt sie mit `L` und mit jedem Schritt, der die Whitelist ändert: `w`, `i` für eine
Domain, „Wieder beachten“ einer Domain und `z` eines solchen Schritts; `z` nimmt dabei nur zurück,
was der Schritt geändert hat. Lässt sich die Datei nicht speichern, sagt die TUI das: Diese
Schritte ändern dann nichts, `L` wechselt die Sprache nur für diesen Lauf. Die Datei lässt sich auch von Hand ändern:

```json
{
  "language": "de",
  "allowed_params": {"shop.example": ["utm_source"]},
  "skip_domains": ["intranet.example"]
}
```

Eine Domain in `skip_domains` gilt mit allen Subdomains. Ist die Datei nicht lesbar, nimmt das
Tool die Standardwerte und sagt es (CLI auf stderr, TUI als Meldung). Das nächste Speichern legt
die alte Datei dann als `settings.json.bak` ab; lässt sie sich nicht öffnen, ersetzt das Tool sie nicht.

Das Tool öffnet Links im laufenden Firefox (unter Linux Flatpak oder nativ) mit dem gewählten
Profil. Anderer Browser: `BOOKMARK_DOCTOR_BROWSER="xdg-open"` (Linux).

## Sicherheit

- Vor jedem Schreiben legt das Tool eine Kopie von `places.sqlite` an:
  `<daten>/<profil>-<id>/backups/` (die letzten 20; `<id>` hängt am Pfad des Profils). `<daten>`
  ist unter Linux `~/.local/share/bookmark-doctor`, unter Windows
  `%LOCALAPPDATA%\bookmark-doctor`, unter macOS `~/Library/Application Support/bookmark-doctor`;
  ein absolutes `XDG_DATA_HOME` gilt auf jedem System. Ordner älterer Versionen bleiben mit ihren Sicherungen als `….old` liegen
  (oder unter altem Namen, wenn das Umbenennen scheitert) und können von Hand gelöscht werden.
- Während des Schreibens hält das Tool Firefox' eigene Profilsperre. Firefox kann also
  nicht gleichzeitig starten.
- Alle Änderungen laufen in einer Transaktion. Vor dem Abschluss prüft das Tool die
  betroffenen Zeilen (URL-Hash, Origin, Referenzzähler, Positionen, `quick_check`). Geht
  etwas schief, wird nichts geschrieben.
- Es schreibt nur in Datenbank-Schemata, die gegen einen echten Firefox geprüft wurden
  (`VERIFIED_SCHEMAS` in `src/bookmark_doctor/places.py`, zurzeit 88 und 89 für Firefox 161
  und 162). Nach einem Firefox-Update mit neuem Schema verweigert es das Schreiben. Dann:
  `uv run python scripts/firefox_oracle.py --profile <name>` ausführen. Das Skript kopiert nur
  `places.sqlite` in ein Wegwerf-Profil, ändert dort Lesezeichen, startet Firefox headless und
  prüft Firefox' eigenen Export.
- Die Firefox-Nachprüfung startet einen eigenen Firefox mit einem leeren Wegwerf-Profil und
  löscht es danach. Die eigenen Profile bleiben unberührt. Beim Flatpak-Firefox liegt das
  Wegwerf-Profil so lange unter `~/.var/app/org.mozilla.firefox/`, weil er das `/tmp` des
  Rechners nicht sieht.
- DNS-Anfragen sind gedrosselt: höchstens 2 neue Hosts pro Sekunde. Antwortet der Resolver
  mit „später“, pausiert der Lauf 70 Sekunden und halbiert das Tempo. Ein DNS-Filter wie
  Pi-hole sperrt sonst den ganzen Rechner. Ein voller Lauf über 1600 Hosts dauert
  deshalb mindestens 13 Minuten (1600 ÷ 2 pro Sekunde).

## Lizenz

[Mozilla Public License 2.0](LICENSE). `placesfn.py` ist aus Firefox (ebenfalls MPL-2.0)
portiert; `places.py` bildet die Schreibwege von Firefox nach.

## Entwicklung

```bash
uv run python -m pytest
uv run ruff check     # Lint
uv run ty check       # Typen
BOOKMARK_DOCTOR_REAL_FIREFOX=1 uv run python -m pytest tests/test_real_firefox.py  # mit dem echten Firefox
```

Was je nach System anders ist (Profilordner, Profilsperre, Firefox-Programm, eigene Ordner),
steht in `src/bookmark_doctor/system.py`. `ty check` prüft nur das System, auf dem es läuft; die
anderen prüft die CI (oder `uv run ty check --python-platform win32` bzw. `darwin`).

Die Schreiblogik bildet Firefox' Quellcode nach. Die Herkunft jeder Funktion steht in den
Docstrings von `places.py` und `placesfn.py`.
