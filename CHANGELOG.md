# Changelog

Alle nennenswerten Änderungen von Bookmark Doctor. Die Versionen folgen
[Semantic Versioning](https://semver.org/lang/de/).

## 1.5.1 – 2026-12-16

Am Programm selbst ändert sich gegenüber 1.5.0 nichts; behoben sind ein Test und die
Entwicklungsumgebung.

- Der Test der Fußzeile wartet, bis ihre Tasten angeordnet sind. Vorher las er manchmal zu früh
  und ließ dann die CI unter Windows scheitern, obwohl die Fußzeile in Ordnung war.
- `ty` prüft das Projekt mit dessen eigener Umgebung (`.venv`), auch wenn ein Ordner darüber eine
  eigene ty-Konfiguration hat.

## 1.5.0 – 2026-12-11

- Läuft jetzt auch unter Windows und macOS, nicht mehr nur unter Linux. Das Tool findet die
  Profile in `%APPDATA%\Mozilla\Firefox` (Windows) und `~/Library/Application Support/Firefox`
  (macOS), hält Firefox' Profilsperre so wie Firefox selbst (Windows: `parent.lock`, ohne Freigabe
  geöffnet; sonst `.parentlock` mit `fcntl`) und findet das Firefox-Programm (Windows: über den
  Registry-Eintrag „App Paths“ des Installers, dann `Program Files`; macOS: `Firefox.app`).
  Einstellungen und Daten liegen unter Windows in `%APPDATA%\bookmark-doctor` und
  `%LOCALAPPDATA%\bookmark-doctor`, unter macOS in `~/Library/Application Support/bookmark-doctor`;
  unter Linux bleibt alles, wo es war. macOS ist nur in der CI geprüft.
- Neue CI (GitHub Actions) für Linux, Windows und macOS: ruff, ty und alle Tests, dazu Tests mit dem
  echten Firefox der Runner (Profilsperre, Lesen bei laufendem Firefox, Prüfung ohne Fenster).
- Ein relatives `XDG_CONFIG_HOME` gilt nicht mehr (wie schon bei `XDG_DATA_HOME`); die
  XDG-Regeln sagen, es zu übergehen.
- `scripts/firefox_oracle.py` nimmt den installierten Firefox, nicht nur das Flatpak, und beendet
  ihn auch, wenn etwas schiefgeht.
- `c` prüft nur die markierten Zeilen, wenn welche markiert sind; sonst wie bisher die angezeigte
  Liste (Wunsch von Mad).
- Läuft schon eine Prüfung, fragt eine neue (`c`, `C`, `r`, `f`) erst, ob sie die laufende
  abbrechen soll. Bisher brach die neue sie ohne Frage ab.
- Während `a` schreibt, ändert keine Taste die Vormerkungen. Eine Vormerkung, die ein anderes
  Programm in dieser Zeit ändert, bleibt vorgemerkt, statt mit der alten zu verschwinden.
- Sicherungen von `places.sqlite` tragen die Mikrosekunde im Namen: Zwei Schreibvorgänge in
  derselben Sekunde überschreiben einander nicht mehr.
- Lassen sich die Lesezeichen nicht lesen (keine saubere Kopie, fehlende Tabelle), zeigen TUI und
  CLI eine Meldung statt abzustürzen.
- Eine kaputte `settings.json` meldet jetzt auch die TUI, und zwar in der gewählten Sprache.
  Bisher stand die Meldung nur auf stderr, in der TUI also nicht sichtbar. Eine Datei, die sich
  nicht öffnen lässt, ist beim Lesen eine Meldung statt eines Absturzes; das Tool ersetzt sie nicht.
  Kann `--lang` die Datei nicht speichern, sagt die CLI das, und die Sprache gilt nur für diesen
  Lauf. Gültiges JSON, das kein Objekt ist, sichert das nächste Speichern jetzt auch als
  `settings.json.bak`.
- Lässt sich `settings.json` nicht speichern, stürzt die TUI nicht mehr ab. Ein Schritt, der die
  Whitelist ändert (`w`, `i` für eine Domain, „Wieder beachten“ einer Domain, `z` eines solchen
  Schritts), meldet es und ändert dann nichts; `L` wechselt die Sprache trotzdem, für diesen Lauf.
- `z` nimmt an der Whitelist nur zurück, was der Schritt selbst geändert hat; was ein anderes
  Fenster oder eine Änderung von Hand inzwischen eingetragen hat, bleibt. Andere Schritte nimmt `z`
  zurück, ohne die Einstellungen zu schreiben, ebenso einen Schritt, den schon jemand anders
  zurückgenommen hat; und ein Schritt, der an der Whitelist nichts ändert, schreibt sie nicht.
- In der CLI ist ein Fehler des Betriebssystems (z.B. eine Profilsperre ohne Zugriffsrecht) eine
  Meldung mit Exit-Code 2, kein Traceback.
- `-p <Pfad>` nimmt jeden Ordner mit `places.sqlite`, auch wenn das Tool kein Firefox-Profil
  findet.
- Die normale Prüfung und die Firefox-Nachprüfung lesen eine Seite nach denselben Regeln: Eine
  Zahl wie 14045 im Seitentitel heißt nicht mehr „Seite weg?“; die Firefox-Nachprüfung erkennt
  Botschutz auf einer Fehlerseite an denselben Merkmalen wie die normale Prüfung, und
  Anmeldeseiten an denselben Wörtern wie die Regel für „Themawechsel?“ (auch „einloggen“,
  „Signin“).
- Seitentitel und Seitenname gehen nicht mehr verloren, wenn die Seite hinter einem
  Zertifikatsfehler liegt oder nur unter http antwortet.
- Ein Lesezeichen, dessen Adresse Python nicht zerlegen kann (z.B. `http://[::1/x`), hält den
  Aufbau der Liste nicht mehr an.
- Intern, nach einem Code-Review: Die Regeln der TUI für Zeilen (wann `f` und `i` gelten, was
  ein Bearbeiten vormerkt) stehen in `review.py`; Dialoge, Fußzeile und Farben haben eigene
  Module; die CLI hat eine Funktion pro Befehl. Textual ist auf Version 8 begrenzt, ruff prüft
  auch die Bugbear-Regeln.

## 1.4.0 – 2026-12-10

- Such-Lesezeichen (mit `%s`) werden wieder geprüft. Das Tool fragt die Suche mit dem Testwort
  `bookmarkdoctorprobe` ab. Erkennt es sie wie jeden Link als umgezogen (z.B. dauerhafte
  Weiterleitung, Wechsel zu https, nur noch http) und steht das Testwort in der neuen Adresse so oft
  wie `%s` im Lesezeichen, nicht vor dem Pfad, schlägt das Tool die neue Adresse vor, mit `%s` an
  den Stellen des Testworts, und `u` übernimmt sie mit Schlüsselwort und Tags
  (`scripts/firefox_oracle.py` prüft das gegen Firefox). Kann das Tool `%s` bei einer dauerhaften
  Weiterleitung nicht so übertragen, steht die Suche unter „Seite weg?“. HTTP 404 oder 410 heißt bei
  einer Suche nie „tot“, und „nicht gefunden“ im Seitentitel zählt nicht: Manche Seiten antworten
  so, wenn sie nichts finden. Bei 404 oder 410 fragt das Tool noch mit „wasser“ und „water“, nur um
  zu sehen, ob die Suche antwortet; daraus entsteht nie ein Vorschlag. Die Firefox-Nachprüfung (`f`)
  fragt genauso; Vorschläge macht sie nicht. Such-Lesezeichen erscheinen nicht unter
  „Themawechsel?“. Ungeprüft bleibt eine Suche mit `%s` vor dem Pfad (Rechnername, Port, Anmeldung)
  oder mit `%s` und `%S` zugleich. Ältere Ergebnisse einer Suche (übersprungen, oder mit wörtlichem
  `%s` geprüft) zählen nicht mehr: Die Suche steht unter „Noch nicht geprüft“, bis `c` oder `C` sie
  prüft. Eine Adresse, die Python nicht zerlegen kann (z.B. `http://[bad`), beendet die Prüfung
  aller Links nicht mehr.

## 1.3.0 – 2026-12-10

- Schreibt in das Datenbank-Schema 89 von Firefox 162. Firefox 162 hebt `places.sqlite` beim
  ersten Start auf Schema 89, und `apply` verweigerte deshalb das Schreiben. Schema 89 legt nur
  einen Index in `favicons.sqlite` an; `scripts/firefox_oracle.py` hat das Schreiben gegen
  Firefox 162 geprüft. Schema 88 (Firefox 161) bleibt erlaubt: Das Tool schreibt in jedes
  geprüfte Schema.
- Die Firefox-Nachprüfung (`f`, `firefox`) nimmt auch Links unter „Fehler“. Manche Server
  versagen nur bei Programmen, im Browser geht die Seite. Eine Seite ohne sichtbaren Text wird
  nach ihrem Titel beurteilt, wenn er ein Wort mit dem Titel des Lesezeichens teilt. Scheitert
  eine normale Prüfung danach wieder, bleibt das Urteil von Firefox 30 Tage stehen, wie beim
  Botschutz. Die Taste heißt jetzt „In Firefox prüfen“.
- Die Firefox-Nachprüfung liest den HTTP-Status der Seite. Bekommt auch Firefox 401, 403, 429
  oder 999, steht der Link unter „Botschutz“; bei 404 oder 410 unter „Seite weg?“; bei einem
  anderen Fehler (z.B. 502 oder 503) unter „Fehler“. Eine Seite mit HTTP-Fehler wird auch ohne
  sichtbaren Text beurteilt. Bisher galt eine Fehlerseite mit normalem Titel als ok.
- Der Zustand eines Profils (Prüf-Verlauf, ignorierte Links, Vormerkungen, Sicherungen) bleibt nach
  einem Neustart erhalten. Bisher enthielt der Name seines Ordners die Gerätenummer der Datei
  `places.sqlite`. Auf btrfs ändert sie sich bei einem Neustart, und das Tool fing mit einem
  anderen, oft älteren Stand an. Der Ordner heißt jetzt nach dem Pfad des Profils. Beim ersten
  Start führt das Tool die alten Ordner eines Profils darin zusammen: Prüf-Verlauf, ignorierte
  Links und Sicherungen aus allen, Vormerkungen nur aus dem zuletzt benutzten. Die alten Dateien
  liest es nur (über Kopien); ihre Ordner bleiben als `….old` liegen (oder unter altem Namen, wenn
  das Umbenennen scheitert). Lässt sich ein alter Ordner nicht übernehmen (beschädigt, unlesbar,
  von einem anderen Programm gehalten, Platte voll), meldet das Tool das mit Ordner und Grund,
  ändert nichts und versucht es beim nächsten Start wieder.

## 1.2.0 – 2026-12-08

- Ein Lesezeichen auf eine Startseite bleibt die Startseite. Leitet sie innerhalb ihrer Site
  weiter (z.B. auf `/de/` oder `/de/home.html`), gilt der Link als ok. Bisher stand er unter
  „umgezogen“, und `u` hat die lange Adresse übernommen. Wechselt dabei nur https oder `www.`,
  schlägt das Tool die neue Startseite vor, ohne den Pfad.
- Ein Botschutz-Text im Seitentitel zählt jetzt auch auf großen Seiten, wenn ihn nur Bot-Prüfungen
  verwenden (z.B. „Just a moment“, „Verifying your request“; nicht „Access denied“). Bisher wurden
  nur Seiten unter 16 KB nach solchen Texten durchsucht, und eine große Botschutz-Seite stand unter
  „ok“ (und damit oft unter „Themawechsel?“).

## 1.1.1 – 2026-12-08

- Die Kategorie „Thema gewechselt?“ heißt auf Deutsch jetzt „Themawechsel?“; der alte Name war
  in der Kategorie-Leiste abgeschnitten.

## 1.1.0 – 2026-12-08

- Neue Kategorie „Thema gewechselt?“ (≠): Der Link geht, aber der Seitentitel hat kein Wort mit
  dem Titel des Lesezeichens gemeinsam. So fallen Domains auf, die jetzt jemand anderem gehören.
  Der Detailbereich zeigt den Seitentitel. Die Prüfung merkt sich dafür Seitentitel und
  `og:site_name`; Links, die vor dieser Version geprüft wurden, kommen erst nach einer neuen
  Prüfung in die Kategorie.
- Drei weitere Texte von Botschutz-Seiten werden erkannt: „Dein Browser wird geprüft!“, „Making
  sure you're not a bot!“ und „Verifying your request“. Solche Seiten standen bisher unter „ok“.

## 1.0.2 – 2026-12-08

- Der Detailbereich zeigt den Ablagepfad in einer eigenen Zeile. Die Ordner eines Pfads trennt
  jetzt überall ` > ` statt `/`.

## 1.0.1 – 2026-12-08

- Scheitert beim Schreiben aus der Textoberfläche schon das Öffnen der eigenen Zustandsdatei, kommt
  jetzt die Meldung „nichts geschrieben“ statt eines unbehandelten Fehlers.
- Interner Umbau ohne Änderung für den Benutzer: Die Zustandsdatei wird nach dem Schreiben
  geschlossen, und kleine Abhängigkeiten zwischen den Modulen sind aufgeräumt.

## 1.0.0 – 2026-12-08

Erste veröffentlichte Version. Was sie kann, steht im [README](README.md); kurz:

- Liest alle Firefox-Profile (nativ und Flatpak) und prüft die Links der Lesezeichen. Jeder Link
  bekommt eine Kategorie: ok, umgezogen, tot, geparkt, „Seite weg?“, Botschutz, Fehler, langsam,
  lokal, nur http, übersprungen.
- Ein toter Link gilt erst nach zwei Prüfungen im Abstand von mindestens 20 Stunden als bestätigt.
- Links mit Botschutz kann ein Firefox ohne Fenster nachprüfen (Taste `f`, Befehl `firefox`).
- Eigene Kategorien für Lesezeichen ohne Tag, doppelte Lesezeichen und URLs mit Tracker.
- Textoberfläche auf Englisch und Deutsch: bearbeiten mit Tag-Vorschlägen, Vorschläge übernehmen,
  löschen, ignorieren (Adresse oder Domain), Whitelist, Rückgängig mit `z`.
- Schreibt Änderungen in `places.sqlite` und behält dabei Tags und Schlüsselwort. Vorher legt es
  eine Sicherung an und hält Firefox' Profilsperre. Schreiben geht nur bei geschlossenem Firefox;
  bis dahin bleiben Änderungen vorgemerkt. Geschrieben wird nur in das Datenbank-Schema, das gegen
  einen echten Firefox geprüft ist (Schema 88).
- Befehle ohne Oberfläche: `check`, `firefox`, `apply`, `profiles`, `categories`, `--version`.
- Braucht Python 3.13 oder neuer. Getestet unter Linux.

Zuletzt behoben, nach einem Code-Review:

- Eine Adresse, die sich nicht lesen lässt, beendet die Prüfung nicht mehr.
- Ein langer Artikel, der einen Parking-Dienst nur erwähnt, gilt nicht mehr als geparkt.
- Eine Nachprüfung von Links, die fast alle tot sind, wird gespeichert statt verworfen.
- Im Bearbeiten-Dialog lässt sich ein geplantes Feld wieder auf den alten Wert setzen.
- Die Profilsperre bleibt bestehen, wenn während des Schreibens noch einmal `a` gedrückt wird.
