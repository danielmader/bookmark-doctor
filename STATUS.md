# Status

Stand 2026-12-16.

Arbeit läuft auf `testing`; `main` bekommt Änderungen nur per Pull Request (auf GitHub
erzwungen).

Seit 2026-12-06 öffentlich unter MPL-2.0. Vorher wurde die Historie bereinigt: echte
Lesezeichen-URLs in Testdaten, Gerätenamen und die private E-Mail-Adresse sind ersetzt; ein
Abgleich mit allen Lesezeichen fand danach keine Treffer. Das alte private Repo
`bookmark-doctor-old` hat Mad am 2026-12-06 auf GitHub gelöscht.

## Fertig

- Lesen aller Profile (nativ + Flatpak, gleiche Dateien werden zusammengefasst), Profilauswahl.
- Link-Prüfung mit Kategorien, Verlauf und Bestätigung toter Links über zwei Läufe.
- DNS-Drosselung: Ein ungedrosselter erster Lauf hat am 2026-12-05 das Ratenlimit des
  Pi-hole ausgelöst (der Resolver antwortete `REFUSED`, DNS am ganzen Rechner ca. 1 min weg).
  Danach 3 neue Hosts/s: voller Lauf (2395 Links, 12 min) mit nur noch zwei kurzen
  `REFUSED` im DNS-Wächter (alle 10 s gemessen). Jetzt: 2 Hosts/s, Pause von 70 s und
  halbes Tempo bei `EAI_AGAIN`; dieser Stand ist noch nicht mit einem vollen Lauf gemessen.
- Erster voller Lauf (eigenes Profil): 1807 ok, 239 umgezogen, 174 Botschutz, 75 tot,
  38 Fehler, 23 lokal, 22 „Seite weg?“, 4 geparkt, 4 nur-http, 4 langsam. Zertifikatsfehler
  wegen fehlender Zwischenzertifikate waren Fehlalarme (6 von 11); seitdem behoben.
- TUI: prüfen, Kategorien stapelweise im Browser öffnen, bearbeiten (Tags, Wayback,
  Vorschlag), löschen, ignorieren, anwenden.
- Oberfläche überarbeitet (2026-12-06, Wunsch von Mad): passt in 80 Spalten (mit Textual
  headless bei 80, 100, 140 und 200 Spalten getestet), Hilfe mit `?`, Englisch/Deutsch
  (Standard Englisch, `L` oder `--lang`), Kategorie „mit Tracker“ und Whitelist (`w`).
  CLI und TUI zeigen dieselben Kategorien mit denselben Zahlen; „ok“ zählt jetzt jeden
  funktionierenden Link, auch ohne Tag. Alte Prüfergebnisse zeigen ihren gespeicherten
  deutschen Detailtext, bis der Link neu geprüft wird.
  Ein Review mit frischem Kontext fand danach 10 Punkte (u.a. Absturz bei `[` im Titel,
  `c`/`r` prüften Whitelist-Domains, kaputte `settings.json` verhinderte den Start); alle
  behoben und mit Tests abgedeckt. Bewusst so gelassen: „Diese Domain wieder prüfen“ entfernt
  auch einen Eintrag der Elterndomain, der die Domain abdeckt.
- Schreibweg nach Firefox-Quellcode; geprüft mit `scripts/firefox_oracle.py` gegen
  Firefox 161 (Schema 88): URL-Wechsel mit Tags und Schlüsselwort, Tag setzen, Löschen
  mit Tombstone, Konsistenz. Ein unabhängiger Review gegen den Firefox-Quellcode fand
  am 2026-12-05 acht Abweichungen in Randfällen (Tag-Schreibweise, Tag-Ordner mit gleichem
  Namen in anderer Schreibweise, Längengrenzen, unnötige Sync-Zähler, Frecency-Trigger);
  alle behoben und als Tests in `tests/test_places.py` festgehalten.

- Symbole und Farben (2026-12-06, Wunsch von Mad): jede Kategorie hat ein Symbol (auch in
  `check` und `categories`) und in der TUI eine Farbe; Pflege-Symbole in eigener Spalte;
  Abschnitte der Leiste mit Abstand und farbiger Überschrift. Mad hat es am 2026-12-06
  in seinem Terminal ausprobiert und bestätigt.
- Code-Qualität (2026-12-06, Wunsch von Mad): `uv run ruff check` und `uv run ty check` ohne
  Befund (vorher 18 und 88 Meldungen); beide als Dev-Abhängigkeit festgelegt. Dabei behoben:
  Im Profil-Dialog stürzten `c`, `C`, `r`, `i`, `x` und `a` ab; jetzt wirken die
  Lesezeichen-Tasten erst mit geladenem Profil.
- Firefox Sync übernimmt die Änderungen: Was `apply` geschrieben hat, kam per Sync auf Mads
  anderen Geräten an (Mad, 2026-12-06).
- Erkennung nachgeschärft (2026-12-06, Wunsch von Mad), gemessen an allen 2323 Seiten einer
  neuen Prüfung von Mads Profil; ein Firefox ohne Fenster diente als Vergleich. Neu erkannt:
  Botschutz-Seiten, die mit HTTP 200 kommen (11, vorher „ok“), geparkte GoDaddy-Domains
  (`/lander`) und Seiten, die ihre eigene Domain zum Verkauf anbieten (3, vorher „ok“);
  401 heißt jetzt „Anmeldung nötig“ (6 Links, Status bleibt Botschutz). Ein Link auf eine
  Startseite (`/de/`, `/index.php`, `/home/`), der auf `/` landet, ist nicht mehr „Seite weg?“
  (8 Links; 6 jetzt „umgezogen“, 2 „ok“). Die übrigen 2295 Urteile blieben gleich; alle
  28 Änderungen von Hand geprüft. Ein zweites Review fand zu weite Muster für „zum Verkauf“
  und „geparkt“ (z.B. „example.com is not for sale“); enger gefasst, die 28 Änderungen bleiben.
- Firefox-Nachprüfung (2026-12-06, Mad hat sie gewünscht): Taste `f` und Befehl `firefox`
  öffnen Botschutz-Links in einem Firefox ohne Fenster (Marionette, Wegwerf-Profil). Lauf über
  eine Kopie von Mads Zustand: 166 Botschutz-Links in 1531 s (gut 9 s pro Link); danach 122 ok,
  5 „Seite weg?“, 39 weiter Botschutz (25 hängen auch in Firefox in der Bot-Prüfung, 7
  Anmeldeseiten, 7 ohne Urteil). Mad hat den Lauf am 2026-12-07 auf seinem echten Profil
  wiederholt: wieder 39 bleiben Botschutz; danach 1954 ok, 28 „Seite weg?“. Mit PR #3
  gemergt (Mad, 2026-12-07). Firefox urteilt
  seitdem auch „auf der Startseite gelandet“ wie die normale Prüfung; über die gespeicherten
  Firefox-Seiten nachgerechnet ändert das unter den Botschutz-Links nur einen (ein
  Such-Lesezeichen mit `%s`; solche stehen inzwischen unter „übersprungen“). Ein Firefox-Urteil gilt 30 Tage; danach zählt
  wieder die normale Prüfung.
- Such-Lesezeichen mit `%s` in der URL (Firefox-Schlüsselwörter) stehen unter „übersprungen“
  und werden nicht mehr abgerufen (Mad, 2026-12-07). In Mads Daten sind es 23; bisher standen
  sie unter ok (11), Botschutz (7), umgezogen (3) und Fehler (2). Sie wechseln bei der nächsten
  Prüfung; bis dahin öffnet `f` sie nicht, und ein alter Umzugs-Vorschlag wird nicht angeboten.
- Volle Prüfung von Mads Profil mit dem Stand von PR #4 (Mad, 2026-12-07): 28 übersprungen,
  7 geparkt (vorher 4), 19 „Seite weg?“ (vorher 28), 51 Botschutz (vorher 39). Das passt zum
  Nachrechnen: 11 Botschutz-Seiten mit HTTP 200, 3 geparkte Domains, 8 Startseiten-Links.
  Die neuen Botschutz-Links hat Firefox noch nicht gesehen.
- Markierungen gelten nur für die angezeigte Liste (2026-12-07). Mad fand den Fehler: Zeilen,
  die in einer anderen Kategorie markiert wurden, blieben nach dem Wechsel unsichtbar markiert
  und zählten mit; `d` in „Seite weg?“ wollte so 281 Lesezeichen löschen. Jetzt hebt ein
  Wechsel der Kategorie oder der Suche die Markierung auf, und jede Taste wirkt nur auf
  markierte Zeilen, die zu sehen sind.
- Fußzeile mit mehr Tasten (Mad, 2026-12-07): mehrere Zeilen, wenn nötig (bei 80 Spalten
  drei); `f`, `u` und `x` nur, wenn ein Link der angezeigten Liste sie brauchen kann.
- Tag-Vorschläge beim Bearbeiten (Mad, 2026-12-07): Beim Tippen in der Tag-Zeile erscheint eine
  Liste vorhandener Tags (zuerst die, die mit dem Getippten beginnen, dann die meistbenutzten);
  `↓` wählt, `Esc` geht zurück in die Zeile. Der Dialog scrollt auf kleinen Terminals.
  Ohne Vorschläge zeigt `↓` alle Tags, die noch nicht in der Zeile stehen, alphabetisch (Mad,
  2026-12-08); `Enter` in einem Feld speichert den Dialog.
- Ignorieren überarbeitet (Mad, 2026-12-08): `i` fragt, ob nur die Adresse (dieses Profil) oder
  die ganze Domain (Whitelist, alle Profile) ignoriert wird. Auf ignorierten Zeilen heißt `i`
  „Wieder beachten“ und nimmt beides zurück. Vorher blieb ein Lesezeichen einer Whitelist-Domain
  nach `i` ignoriert, obwohl die Meldung „nicht mehr ignoriert“ sagte: `i` löschte nur den
  Eintrag der Adresse. In Mads Profilen war das jeder ignorierte Link (keine Adresse ignoriert,
  4 Domains auf der Whitelist).
- Rückgängig mit `z` (Mad, 2026-12-08): nimmt `i`, `w`, `e`, `u`, `d` und `x` Schritt für Schritt
  zurück, bis zu 50 Schritte, nur in der laufenden Sitzung; nach `a` und einem Profilwechsel ist
  die Liste leer.
- URLs im Detailbereich (Mad, 2026-12-08): Adresse, „landet auf“ (nur wenn anders als Adresse und
  Vorschlag) und Vorschlag stehen ganz unten, untereinander, mit gemeinsamer Einrückung, blau und
  unterstrichen. Brauchen lange URLs mehr Platz, wird der Bereich höher (höchstens die halbe
  Bildschirmhöhe); der übrige Text scrollt darüber.
- Ablagepfad (Mad, 2026-12-08): Der Detailbereich zeigt ihn in einer eigenen Zeile („Ordner: …“)
  unter dem Titel. Die Ebenen trennt überall ` > ` statt `/` (Tabelle, Suche, Titel des
  Bearbeiten-Dialogs), weil der Pfad an einer Stelle entsteht (`load_bookmarks` in
  `src/bookmark_doctor/places.py`). Teil von Version 1.0.2.
- Code-Review des ganzen Pakets (2026-12-08, Mad hat es gewünscht; Claude, `/code-review`): zehn
  Befunde, neun behoben, jeder mit einem Test, der vorher fehlschlug. Mit PR #8 gemergt (Mad,
  2026-12-08); ein Reviewer mit frischem Kontext hat den Diff vorher gelesen, seine Punkte sind
  im PR behoben.
  - Eine URL, die httpx nicht lesen kann (z.B. `https://xn--a.com/`), ist jetzt „Fehler“; vorher
    brach die ganze Prüfung ab und speicherte nichts.
  - „geparkt“ wegen eines Worts aus `_PARKED_BODY` gilt nur noch für Seiten mit weniger als
    4096 Zeichen sichtbarem Text. Vorher reichte „Afternic“ irgendwo in einem langen Artikel.
    Die Grenze ist nicht an echten Seiten gemessen; die nächste volle Prüfung zeigt, ob die
    Zahl der geparkten Links gleich bleibt.
  - Der Schutz „Netzwerk gestört“ zählt `DEAD` nicht mehr mit. Vorher verwarf er eine Nachprüfung
    von 20 oder mehr Links, wenn über die Hälfte tot war.
  - Bearbeiten-Dialog: Was er zeigt, ist die ganze Planung. Ein Feld, das wieder den Wert des
    Lesezeichens hat, ist nicht mehr geplant; sind es alle, entfällt die Planung.
  - Profil-Sperre: Hält der eigene Prozess sie, öffnet `firefox_running` die Datei nicht mehr
    (das Schließen hob die Sperre auf), und ein zweites Schreiben im selben Prozess wird abgelehnt.
  - Kleiner: Fehlermeldung von `snapshot` in beiden Sprachen; die CLI meldet ein unbekanntes
    Profil und eine unlesbare Datenbank mit einer Zeile und Code 2; `backup_places` verträgt
    `#`, `?` und `%` im Profilpfad; nach dem letzten DNS-Versuch keine Pause mehr.
  - Zurückgezogen: „`snapshot` behält beim zweiten Versuch eine alte `-wal`-Kopie“. Nachgestellt
    mit einer echten WAL: SQLite löscht sie beim Schließen der Kopie selbst, der zweite Versuch
    las die neuen Daten. Nichts geändert.
- Kategorie „Themawechsel?“ (Mad, 2026-12-08, für Version 1.1.0, dort noch „Thema gewechselt?“;
  der Name war in der Leiste abgeschnitten): Ein Link, der geht, dessen Seitentitel aber kein
  Wort mit dem Titel des Lesezeichens teilt (Regeln in
  `src/bookmark_doctor/topic.py`). Gemessen an 1929 funktionierenden Seiten von Mads Profil: 22
  Treffer, davon 11 mit neuem Besitzer, Namen oder Thema (zwei Domains sind jetzt Online-Casinos),
  10 mit vagem Titel und 1 Botschutz-Seite (s.u.). Die Prüfung speichert dafür Seitentitel und
  `og:site_name` (neue Spalten in `checks`). Eine Kategorie „veraltet?“ gibt es nicht: An Mads
  Profil gemessen gab es dafür kein verlässliches Signal (Mad, 2026-12-08). Teil von Version 1.1.0, der neue Name ab 1.1.1.
  Mads erster voller Lauf mit 1.1.0 (2026-12-08) ergab ebenfalls 22 Treffer.
- Drei neue Botschutz-Texte in `CHALLENGE_PHRASES` (Mad, 2026-12-08, gefunden über „Thema
  gewechselt?“): „Dein Browser wird geprüft!“, „Making sure you're not a bot!“, „Verifying your
  request“. Über die gespeicherten Seiten nachgerechnet wechseln genau 6 Links von ok zu Botschutz,
  sonst ändert sich kein Urteil. Die Seite mit „Verifying your request“ bleibt ok: Sie ist 72 KB
  groß, und Texte zählen nur auf Seiten unter 16 KB (`_CHALLENGE_MAX`). Die Prüfung mit Firefox
  (`f`) hat diese Grenze nicht. Teil von Version 1.1.0.
- Startseiten bleiben Startseiten (Mad, 2026-12-08, für Version 1.2.0). Anlass: 33 Startseiten,
  die Claude für Mad auf die nackte Adresse gekürzt hatte, standen nach der nächsten Prüfung unter
  „umgezogen“ (`/` → `/de/`, `/de/de/home.html` …), und `u` hat die langen Adressen wieder
  übernommen. Jetzt gilt eine Startseite, die innerhalb ihrer Site weiterleitet, als ok; ändern
  sich dabei https oder `www.`, ist der Vorschlag die neue Startseite ohne Pfad. Nachgerechnet an
  den 281 gespeicherten „umgezogen“-Urteilen von Mads Profil: 36 werden ok, bei 23 wird der
  Vorschlag zur Startseite, 222 bleiben gleich. Die 32 betroffenen Startseiten (ohne
  eine, deren Host sich ändert) hat Claude am 2026-12-08 wieder auf die kurze Adresse
  vorgemerkt; Mad hat sie am 2026-12-08 geschrieben (nachgeprüft: alle 32 kurz, Tags erhalten).
  Teil von Version 1.2.0.
- Botschutz-Text im Titel zählt auf jeder Seite (Mad, 2026-12-08, für Version 1.2.0). Anlass:
  Eine Botschutz-Seite von 72 KB stand unter „ok“ und „Themawechsel?“, weil Texte nur auf Seiten
  unter 16 KB zählten. Über die 2152 gespeicherten Seiten nachgerechnet ändert sich genau dieses Urteil; von
  1718 Seiten mit 16 KB oder mehr hat nur diese einen solchen Titel. Auf großen Seiten zählen nur
  Texte, die allein Bot-Prüfungen verwenden (`BOT_CHECK_PHRASES`); „Access denied“ oder „security
  check“ stehen auch in normalen Artikeltiteln (Review, 2026-12-08). Der sichtbare Text zählt
  weiter nur auf kleinen Seiten. Teil von Version 1.2.0.
- Firefox 162 (2026-12-10, Mad fand den Fehler: `apply` verweigerte das Schreiben). Firefox 162
  hebt `places.sqlite` auf Schema 89; laut Firefox-Quellcode (`MigrateV89Up` in
  `toolkit/components/places/Database.cpp`) legt das nur einen Index in `favicons.sqlite` an.
  `scripts/firefox_oracle.py` lief auf einer Kopie von Mads Profil gegen Firefox 162: alle
  Prüfungen ok. Das Orakel brauchte dafür eine Änderung: Es suchte ein Lesezeichen ohne Tag, und
  Mads Profil hat keines mehr. Das Tool schreibt in jedes geprüfte Schema (`VERIFIED_SCHEMAS`:
  88 und 89; Mad, 2026-12-10), also auch in die Profile, die Firefox 162 noch nicht geöffnet hat.
  Mit PR #15 gemergt.
- Tags neu geordnet (Mad, 2026-12-10): Claude hat in Mads Profil 148 Tag-Änderungen vorgemerkt
  (ein Thema-Tag aufgeteilt, ein Art-Tag umbenannt). Mad hat sie am selben Abend mit `a`
  geschrieben (danach keine Vormerkung mehr, Sicherung angelegt).
- Firefox prüft auch „Fehler“-Links (Mad, 2026-12-10, mit PR #15 gemergt). Anlass: ein Link einer Behörde,
  der in Firefox geht und unter „Fehler“ stand. httpx und curl bekamen am selben Abend abwechselnd
  Verbindungsabbruch, 504, Timeout und selten 200; ein Firefox ohne Fenster lud die Seite. `f` und
  `firefox` nehmen jetzt Botschutz und Fehler (`SECOND_OPINION`). Eine Seite ohne sichtbaren Text
  wird nach ihrem Titel beurteilt, wenn er ein Wort mit dem Titel des Lesezeichens teilt. Das
  Review mit frischem Kontext fand: Firefox zeigt bei 5xx die Fehlerseite des Servers, und die galt
  als ok. Jetzt liest die Nachprüfung den HTTP-Status (`responseStatus`; in Firefox 162 an 200,
  404 und 503 nachgeprüft, auch nach Weiterleitung auf eine andere Domain): 401, 403, 429, 999 →
  Botschutz; 404/410 → „Seite weg?“; andere Fehler → „Fehler“. Ein zweites Review fand, dass
  auch eine 403-Seite des Servers als ok galt (vor diesem PR schon so); behoben. Bewusst so
  gelassen: Ein Firefox-Urteil „Fehler“ oder „Botschutz“ bleibt 30 Tage gegen eine normale Prüfung
  mit demselben Ergebnis stehen, weil seine Notiz sagt, dass auch Firefox scheiterte. An Mads
  Profil (2 „Fehler“-Links, Wegwerf-Datenbank, Stand nach dem zweiten Review): der
  Behörden-Link wird ok, beim anderen bekommt auch Firefox einen HTTP-Fehler. Botschutz-Links, die
  Firefox früher als ok sah, können bei der nächsten Nachprüfung zu „Botschutz“ wechseln, wenn
  Firefox eine 401/403/429/999-Seite bekommt; gemessen ist das nicht.
- Zustand bleibt nach Neustart (2026-12-10, mit PR #15 gemergt). Mad fand: `u` meldete „Kein Vorschlag“ für
  Such-Lesezeichen, die noch unter „umgezogen“ standen. Ursache: Der Zustandsordner hieß
  `<name>-<st_dev>-<st_ino>`, und btrfs vergibt `st_dev` bei jedem Neustart neu (Mads Rechner:
  48 vom 6. bis 9.12., sonst 49). So gab es zwei Ordner pro Profil; seit dem Neustart am 10.12.
  zeigte das Tool den Stand vom 5.12., ohne die 16 ignorierten Links und die Firefox-Urteile.
  Jetzt heißt der Ordner nach einem Hash des aufgelösten Profilpfads; `_merge_old_folders` in
  `store.py` vereinigt beim ersten Start alle alten Ordner des Profils (Verlauf, ignorierte Links,
  Sicherungen) und benennt sie in `….old` um. Vormerkungen kommen nur aus dem zuletzt benutzten
  Ordner, und keine, wenn dessen Datei beschädigt ist: Das Review fand, dass eine alte, nie mehr
  gesehene Vormerkung (z.B. „löschen“) sonst beim nächsten `a` liefe. Vier weitere Reviews fanden
  immer neue Fälle, in denen ein alter Ordner still übersprungen wurde (beschädigt, unlesbar,
  gesperrt, Journal nach Absturz, Platte voll, halb kopierte Datei). Darum gilt jetzt: nie still
  überspringen. Jedes Problem bricht mit `OldStateError` ab (Meldung mit Ordner und Grund), bevor
  der neue Ordner entsteht; der nächste Start versucht es wieder. Die alten Dateien werden unter
  einer Lesesperre kopiert und nur die Kopien geöffnet (SQLite rollt dort ein Journal nach
  Absturz zurück; dann ist keine Sperre möglich, und eine Änderung während der Kopie bricht
  ab).
  Die Store-Tests laufen auch unter Python 3.14 (dort meldet `is_file()` einen unlesbaren Ordner
  nicht mehr als Fehler; ein Review fand das). Eine Sperrdatei verhindert, dass zwei gleichzeitige Starts zusammenführen.
  Bewusst so gelassen: Zieht ein Profil an einen anderen Pfad um, beginnt sein Zustand leer
  (Firefox-Profile ziehen selten um; vorher überlebte der Zustand einen Umzug, aber keinen
  Neustart). Mit dem Endstand an einer Kopie von Mads Ordnern nachgeprüft: 9998 Prüfungen,
  16 ignorierte Links, keine Vormerkung; die alten Dateien blieben Byte für Byte gleich.
- Such-Lesezeichen ziehen mit um (Mad, 2026-12-10: gewünscht, wenn die neue Adresse das `%s`
  behält; mit PR #16 in Version 1.4.0 gemergt). Regel in `search.py`: Das Tool fragt mit dem
  Testwort `bookmarkdoctorprobe`; nur dieses Wort wird je in `%s` zurückübersetzt
  (`search.template_of`: so oft wie `%s`, Antwort ohne eigenes `%s`, Ergebnis selbst
  prüfbar). Bei 404/410 fragt es noch mit
  „wasser“ und „water“, nur um zu sehen, ob die Suche antwortet (ein Thesaurus antwortet 404 auf
  ein unbekanntes Wort); daraus entsteht nie ein Vorschlag. `f` fragt genauso. Ältere Ergebnisse
  einer Suche zählen nicht (`searched_with_a_word`). `scripts/firefox_oracle.py` zieht ein
  Such-Lesezeichen um: Firefox 162 behält `%s`, Schlüsselwort und Tags. An Mads 23
  Such-Lesezeichen (Wegwerf-Datenbank, 2026-12-10, Code nach dem Umbau): 14 ok, 2 umgezogen mit
  `%s`-Vorschlag, 7 Botschutz; Firefox zeigte davon 5 als ok, 2 sperren auch Firefox.
  Entscheidung (Mad, 2026-12-10): Zuerst übersetzte das Tool auch die Rückfallwörter zurück. Fünf
  Review-Runden fanden dabei immer neue Sonderfälle (Wort im Rechnernamen, in längeren Wörtern,
  neben `%XX`-Kodierungen); Mad fand das nicht vertrauenswürdig. Darum der Umbau auf die eine
  Regel oben; dafür bekommt eine Suche, die nur über ein Rückfallwort antwortet, keinen
  Umzugsvorschlag.
- Windows und macOS (Mad, 2026-12-11: „zumindest auch unter Windows“; macOS auf Claudes Empfehlung
  dazu, weil es Firefox' Sperre wie Linux nutzt). Veröffentlicht als 1.5.0 (PR #17, gemergt 2026-12-11; Tag und Release `v1.5.0`).
  Alles, was je nach System anders ist, steht in `src/bookmark_doctor/system.py`: Profilordner,
  Profilsperre (Windows: `parent.lock` ohne Freigabe geöffnet, nachgelesen in
  `toolkit/profile/nsProfileLock.cpp`), Firefox-Programm (Windows: Registry „App Paths“, die der
  Installer schreibt, `browser/installer/windows/nsis/installer.nsi`), eigene Ordner über
  `platformdirs` (Linux unverändert). Die CI (`.github/workflows/tests.yml`) läuft auf Linux,
  Windows und macOS, mit `tests/test_real_firefox.py` gegen den Firefox der Runner. Lokal
  (Flatpak-Firefox 162) liefen diese Tests und `scripts/firefox_oracle.py` grün.
  Rückmeldung zu 1.5.0 (Mad, 2026-12-16): läuft bei einem Anwender mit echtem Profil unter
  Windows 10 oder 11 einwandfrei.
  Offen dabei: Firefox aus dem Microsoft Store (Profilordner unbekannt, Mozilla nennt keinen);
  auf einem echten Mac hat es niemand ausprobiert, auch nicht das Öffnen von Links im laufenden
  Firefox (`o`, `b`).
- Code-Review des ganzen Pakets (Mad, 2026-12-11: Architektur, Trennung, Testbarkeit,
  Wartbarkeit; zwei Reviewer mit frischem Kontext). Alle Punkte sind in 1.5.0 (PR #17; Mad: „Alles in
  eine PR“). Umgesetzt: gemeinsame Regeln der beiden Prüfungen, Suche an einer Stelle, Regeln der
  TUI in `review.py`, Dialoge/Fußzeile/Farben als eigene Module, eine Funktion pro CLI-Befehl,
  Meldungen statt Abstürzen (unlesbare Lesezeichen, kaputte Einstellungen, Fehler des
  Betriebssystems), Tests des Schreibwegs. Zurückgezogen: Die Annahme, ein zweiter Versuch von
  `places.snapshot` nehme das WAL des gescheiterten mit, stimmt nicht; SQLite löscht es beim
  Schließen (nachgeprüft, Test `test_a_snapshot_retry_does_not_reuse_the_wal_of_the_failed_attempt`).
  So gelassen: Tests, die private Namen ersetzen; ruff C901 bleibt aus (sieben Funktionen knapp
  über 10, meist Regeltabellen wie `classify`).
- Panne 2026-12-11 (Claude): Ein neuer Test rief `monkeypatch.undo()` auf. Das nahm auch die
  Umleitung auf Testordner zurück, und ein Testlauf schrieb Mads echte
  `~/.config/bookmark-doctor/settings.json` neu (10:44): Sprache blieb, `skip_domains` und
  `allowed_params` sind leer. Am 2026-12-08 standen dort 4 Domains in `skip_domains`; eine Kopie
  gibt es nicht (keine `.bak`, `/home` ohne Snapshots). Seitdem zäunt `tests/conftest.py` die
  Ordner für den ganzen Lauf ein, und `tests/test_system.py` verbietet `monkeypatch.undo()`.
- Version 1.5.1 (Mad, 2026-12-16): keine Änderung am Programm. Der Test der Fußzeile las ihre Höhe
  manchmal zu früh und ließ die CI unter Windows scheitern (2026-12-11 auf `main`, 2026-12-15 auf
  `testing`); jetzt wartet er auf das Layout. Ob Tag und Release angelegt sind, zeigt
  `gh release view v1.5.1`.
- Version 1.4.0 (Mad, 2026-12-10): Nummer und CHANGELOG-Eintrag mit PR #16 gemergt. Der
  signierte Tag `v1.4.0` zeigt auf den Merge-Commit von PR #16; das Release ist angelegt.
- Version 1.3.0 (Mad, 2026-12-10): Nummer und CHANGELOG-Eintrag mit PR #15 gemergt. Der
  signierte Tag `v1.3.0` zeigt auf den Merge-Commit von PR #15; das Release ist angelegt.
- Version 1.2.0 (Mad, 2026-12-08): Nummer und CHANGELOG-Eintrag mit PR #14 gemergt. Der
  signierte Tag `v1.2.0` zeigt auf den Merge-Commit von PR #14; das Release ist angelegt.
- Version 1.1.1 (Mad, 2026-12-08): nur die Umbenennung in „Themawechsel?“. Mit PR #13 gemergt. Der
  signierte Tag `v1.1.1` zeigt auf den Merge-Commit von PR #13; das Release ist angelegt.
- Version 1.1.0 (Mad, 2026-12-08): Nummer und CHANGELOG-Eintrag mit PR #12 gemergt. Der
  signierte Tag `v1.1.0` zeigt auf den Merge-Commit von PR #12; das Release ist angelegt.
- Version 1.0.2 (Mad, 2026-12-08): Nummer und CHANGELOG-Eintrag mit PR #11 gemergt. Der
  signierte Tag `v1.0.2` zeigt auf den Merge-Commit von PR #11; das Release ist angelegt.
- Version 1.0.1 (Mad, 2026-12-08): Nummer und CHANGELOG-Eintrag mit PR #10 gemergt. Der
  signierte Tag `v1.0.1` zeigt auf den Merge-Commit von PR #10; das Release ist angelegt.
- Version 1.0.0 (Mad, 2026-12-08): Nummer in `pyproject.toml`, `bookmark-doctor --version` liest
  sie aus den Paketdaten, `CHANGELOG.md` neu (deutsch wie das README). Mit PR #9 gemergt. Der signierte
  Tag `v1.0.0` zeigt auf den Merge-Commit von PR #9 auf `main`; das Release auf GitHub ist
  angelegt (Mad hat beides freigegeben, 2026-12-08).

## Testprofil

Firefox-Profil `claude` (Flatpak), angelegt von Mad am 2026-12-08 zum schnellen
Testen. Claude hat es am 2026-12-08 befüllt: 43 Lesezeichen aus Mads Backup vom 2026-12-06, je
Kategorie drei (ok fünf, dazu ein doppeltes Paar), in Ordnern mit dem Namen der Kategorie.
Firefox selbst hat sie importiert (`browser.places.importBookmarksHTML`, Firefox ohne Fenster).
Die Prüf-Historie dieser Links ist aus Mads Zustand kopiert, die Kategorien stimmen also ohne
neue Prüfung. Es enthält echte Lesezeichen: nur lokal nutzen, nichts davon ins Repo.

## Offen

- Tracker-Vorschlag kann eine Suche zerstören (gefunden im Review 2026-12-10, älter als 1.4.0; Mad:
  unter Offen). Steht `%s` in einem Tracker-Parameter, z.B. `https://example.com/s?utm_term=%s&x=1`,
  schlägt `review._suggestion` über `strip_trackers` `https://example.com/s?x=1` vor (nachgeprüft
  mit `build_rows`); `u` würde die Suche ohne `%s` vormerken. Abhilfe: bei einem Such-Lesezeichen
  keinen Vorschlag ohne `%s`, oder Parameter mit `%s` nie als Tracker entfernen.
- Die Meldung „Verbindung fehlgeschlagen: “ zeigt keinen Grund, wenn die Ausnahme keinen Text hat
  (gesehen 2026-12-10).
- Nicht geprüft: ob `ada_url` bei IDN-Hosts und ungewöhnlichen Schemata dieselbe `href`
  liefert wie Firefox. Wenn nicht, legt ein URL-Wechsel eine zweite `moz_places`-Zeile für
  dieselbe Seite an (harmlos, aber unschön). Prüfbar mit einem Fall im Orakel-Skript.
- Intranet-Hosts unter einer öffentlichen Domain (z.B. ein Firmenrechner, der nur im VPN
  auflösbar ist) erscheinen als „tot“. Abhilfe: Domain mit `w` von der Prüfung ausnehmen.
- 18 Links eines Netzwerks mit Anmeldepflicht landen auf der Startseite; sie
  stehen unter „Seite weg?“, nicht unter „tot“.
- Architektur-Prüfung (2026-12-08, Mad hat sie gewünscht; Subagent mit frischem Kontext). Keine
  Import-Zyklen; `places`, `checker`, `firefox`, `review` und `store` sind sauber geschnitten.
  Umgebaut (Mad, 2026-12-08), mit PR #9 gemergt; ein Reviewer mit frischem Kontext
  hat alle TUI-Aktionen und CLI-Befehle alt gegen neu verglichen und keinen Unterschied im
  Verhalten gefunden, außer dem gewollten: Ein Bearbeiten, das die Planung nicht ändert, ist kein
  Rückgängig-Schritt mehr.
  - `session.py`: `Session` hält die Zeilen eines Profils und macht jeden Schritt, der Planung,
    ignorierte Links oder die Whitelist ändert, samt Rückgängig. Die TUI zeigt nur noch an und
    fragt; die CLI nutzt dieselbe `Session`. Tests ohne Oberfläche: `tests/test_session.py`.
  - `review.urls_to_check` wählt die Prüf-Kandidaten für CLI und TUI.
  - `tests/test_i18n.py` hält die Schlüssel `note.*` fest, die in der Datenbank stehen.
  Die drei kleinen Punkte sind umgesetzt (Mad, 2026-12-08), mit PR #10 gemergt:
  `check_and_record` nimmt seinen Checker als Parameter `open_checker`; `Store` hat `close` und
  geht mit `with` (so in `apply` der TUI); `host_of` und `within` liegen in `urls.py`. `undo.py`
  ist in `session.py` aufgegangen. Einziger Unterschied im Verhalten: Scheitert in `apply` der TUI
  schon das Öffnen des `Store`, kommt jetzt die Meldung „nichts geschrieben“. Bewusst so gelassen: Bei einem Profilwechsel bleibt der `Store`
  des alten Profils offen, weil eine noch laufende Prüfung ihre Ergebnisse dort speichert.
  So lassen: Sprache als globaler Zustand mit Neustart beim Wechsel; `checker.py` nicht teilen.
