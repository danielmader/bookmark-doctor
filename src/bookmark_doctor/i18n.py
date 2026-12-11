"""All user-facing text, in English and German, and the language in use.

Category names: English all lower case; German adjectives lower case, nouns capitalised.
"""

import json
from collections.abc import Iterable
from dataclasses import dataclass

LANGUAGES = ("en", "de")
DEFAULT = "en"

TEXTS: dict[str, dict[str, str]] = {
    # -- categories and link status --
    "group.work": {"en": "work", "de": "Arbeit"},
    "group.status": {"en": "link status", "de": "Link-Status"},
    "group.care": {"en": "tidy up", "de": "Pflege"},
    "cat.problems": {"en": "problems", "de": "Probleme"},
    "cat.dead": {"en": "dead", "de": "tot"},
    "cat.parked": {"en": "parked", "de": "geparkt"},
    "cat.soft404": {"en": "page gone?", "de": "Seite weg?"},
    "cat.redirect": {"en": "moved", "de": "umgezogen"},
    "cat.http_only": {"en": "http only", "de": "nur http"},
    "cat.error": {"en": "error", "de": "Fehler"},
    "cat.timeout": {"en": "slow", "de": "langsam"},
    "cat.blocked": {"en": "blocked", "de": "Botschutz"},
    "cat.local": {"en": "local", "de": "lokal"},
    "cat.skipped": {"en": "skipped", "de": "übersprungen"},
    "cat.ok": {"en": "ok", "de": "ok"},
    "cat.topic": {"en": "topic changed?", "de": "Themawechsel?"},
    "cat.tracker": {"en": "tracker", "de": "mit Tracker"},
    "cat.untagged": {"en": "untagged", "de": "ohne Tag"},
    "cat.duplicate": {"en": "duplicate", "de": "doppelt"},
    "cat.unchecked": {"en": "unchecked", "de": "ungeprüft"},
    "cat.pending": {"en": "planned", "de": "vorgemerkt"},
    "cat.ignored": {"en": "ignored", "de": "ignoriert"},
    "cat.all": {"en": "all", "de": "alle"},
    "row.ignored": {"en": "{label} (ignored)", "de": "{label} (ignoriert)"},
    "row.delete": {"en": "delete", "de": "löschen"},
    "row.change": {"en": "change: {parts}", "de": "ändern: {parts}"},
    "help.cat.problems": {
        "en": "Everything that needs a look: link problems, changed topics, trackers, missing tags, duplicates.",
        "de": "Alles, was einen Blick braucht: Link-Probleme, gewechselte Themen, Tracker, fehlende Tags, Doppelte.",
    },
    "help.cat.pending": {
        "en": "Changes planned with e, u or d. a writes them to Firefox.",
        "de": "Mit e, u oder d vorgemerkte Änderungen. a schreibt sie in Firefox.",
    },
    "help.cat.all": {"en": "Every bookmark.", "de": "Alle Lesezeichen."},
    "help.cat.dead": {
        "en": "The page is gone for sure: the domain does not exist, or the server answers 404 or 410.",
        "de": "Die Seite ist sicher weg: Die Domain existiert nicht, oder der Server antwortet 404 oder 410.",
    },
    "help.cat.parked": {
        "en": "The domain is parked or for sale; the old content is gone.",
        "de": "Die Domain ist geparkt oder steht zum Verkauf; der alte Inhalt ist weg.",
    },
    "help.cat.soft404": {
        "en": "The server answers, but the page says 'not found' or sends you to the home page. "
        "Often a login wall: look in the browser.",
        "de": "Der Server antwortet, aber die Seite meldet 'nicht gefunden' oder leitet auf die Startseite um. "
        "Oft eine Anmeldung: im Browser ansehen.",
    },
    "help.cat.redirect": {
        "en": "The page moved for good (301/308), or only to https or www. u takes the new address.",
        "de": "Die Seite ist dauerhaft umgezogen (301/308) oder nur auf https oder www. u übernimmt die neue Adresse.",
    },
    "help.cat.http_only": {
        "en": "https fails, but http works. u takes the http address.",
        "de": "https geht nicht, http schon. u übernimmt die http-Adresse.",
    },
    "help.cat.error": {
        "en": "Server error (5xx or another 4xx), failed connection or certificate problem. "
        "Often temporary: check again later. Some servers fail only for programs: f lets a headless Firefox look.",
        "de": "Serverfehler (5xx oder anderer 4xx), Verbindungsfehler oder Zertifikatsproblem. "
        "Oft vorübergehend: später neu prüfen. Manche Server versagen nur bei Programmen: f lässt einen "
        "Firefox ohne Fenster nachsehen.",
    },
    "help.cat.timeout": {"en": "No answer within 40 seconds.", "de": "Keine Antwort innerhalb von 40 Sekunden."},
    "help.cat.blocked": {
        "en": "The site turns away programs (403, 429, captcha, Cloudflare) or wants a login (401). The page probably exists: f lets a headless Firefox look.",
        "de": "Die Seite weist Programme ab (403, 429, Captcha, Cloudflare) oder verlangt eine Anmeldung (401). Sie existiert wahrscheinlich: f lässt einen Firefox ohne Fenster nachsehen.",
    },
    "help.cat.local": {
        "en": "A device or server in the home network or intranet. Not reachable from here does not mean dead.",
        "de": "Ein Gerät oder Server im Heimnetz oder Intranet. Von hier nicht erreichbar heißt nicht tot.",
    },
    "help.cat.skipped": {
        "en": "Not a web link (for example place: or javascript:), or a search bookmark with %s before the path (host name, port, login) or with both %s and %S. Not checked.",
        "de": "Kein Weblink (z.B. place: oder javascript:) oder ein Such-Lesezeichen mit %s vor dem Pfad (Rechnername, Port, Anmeldung) oder mit %s und %S. Wird nicht geprüft.",
    },
    "help.cat.ok": {"en": "The link works.", "de": "Der Link funktioniert."},
    "help.cat.unchecked": {"en": "Not checked yet. c checks the list, C all.", "de": "Noch nicht geprüft. c prüft die Liste, C alle."},
    "help.cat.ignored": {
        "en": "Ignored with i (the address or the whole domain), or the domain is on the whitelist (w). "
        "Not a problem; C and check leave it out. i on an ignored row takes it back.",
        "de": "Mit i ignoriert (die Adresse oder die ganze Domain) oder Domain auf der Whitelist (w). "
        "Kein Problem; C und check lassen es aus. i auf einer ignorierten Zeile nimmt das zurück.",
    },
    "help.cat.topic": {
        "en": "The link works, but the page title shares no word with the bookmark title: the site may have a new "
        "owner or topic. Often the title is only vague. o opens it; e gives the bookmark a title that fits; "
        "i ignores the link.",
        "de": "Der Link geht, aber der Seitentitel hat kein Wort mit dem Titel des Lesezeichens gemeinsam: Die Site "
        "hat vielleicht einen neuen Besitzer oder ein neues Thema. Oft ist der Titel nur vage. o öffnet sie; e gibt "
        "dem Lesezeichen einen passenden Titel; i ignoriert den Link.",
    },
    "help.cat.tracker": {
        "en": "The URL carries tracking parameters (utm_…, fbclid, gclid …). u removes them; w allows them on this domain.",
        "de": "Die URL enthält Tracking-Parameter (utm_…, fbclid, gclid …). u entfernt sie; w erlaubt sie auf dieser Domain.",
    },
    "help.cat.untagged": {"en": "Bookmark without a tag. e adds tags.", "de": "Lesezeichen ohne Tag. e fügt Tags hinzu."},
    "help.cat.duplicate": {
        "en": "The same URL is bookmarked more than once.",
        "de": "Dieselbe URL ist mehrfach als Lesezeichen gespeichert.",
    },
    "help.title": {"en": "Help", "de": "Hilfe"},
    "help.categories": {"en": "Categories", "de": "Kategorien"},
    "help.keys": {"en": "Keys", "de": "Tasten"},
    "help.symbols": {"en": "Signs in the status column", "de": "Zeichen in der Status-Spalte"},
    "help.symbol_confirmed": {
        "en": "dead in two checks at least 20 hours apart",
        "de": "tot bei zwei Prüfungen im Abstand von mindestens 20 Stunden",
    },
    "help.symbol_streak": {"en": "the same result 3 checks in a row", "de": "3 Prüfungen hintereinander dasselbe Ergebnis"},
    "help.symbol_planned": {
        "en": "planned change (yellow) or deletion (red, title struck through)",
        "de": "vorgemerkte Änderung (gelb) oder Löschung (rot, Titel durchgestrichen)",
    },
    "help.symbol_care": {
        "en": "The narrow column after the status shows the tidy-up symbols {symbols} of the row.",
        "de": "Die schmale Spalte nach dem Status zeigt die Pflege-Symbole {symbols} der Zeile.",
    },
    "help.symbol_marked": {
        "en": "marked row (space); another category or a search clears the marks",
        "de": "markierte Zeile (Leertaste); eine andere Kategorie oder Suche hebt die Markierung auf",
    },
    "help.close": {"en": "Esc or ? closes the help.", "de": "Esc oder ? schließt die Hilfe."},
    "fmt.time": {"en": "%m/%d %H:%M", "de": "%d.%m. %H:%M"},
    # -- details of a check --
    "note.http": {"en": "HTTP {code}", "de": "HTTP {code}"},
    "note.http_refused": {"en": "HTTP {code}: access denied", "de": "HTTP {code}: Zugriff verweigert"},
    "note.firefox_ok": {"en": "Firefox shows the page: {title}", "de": "Firefox zeigt die Seite: {title}"},
    "note.firefox_blocked": {"en": "Firefox is stopped too: {title}", "de": "auch Firefox wird aufgehalten: {title}"},
    "note.firefox_not_found": {
        "en": "Firefox shows a 'not found' page: {title}", "de": "Firefox zeigt „nicht gefunden“: {title}",
    },
    "note.firefox_to_home": {
        "en": "Firefox lands on the home page: {url}", "de": "Firefox landet auf der Startseite: {url}",
    },
    "note.firefox_refused": {
        "en": "Firefox is turned away too (HTTP {code})", "de": "auch Firefox wird abgewiesen (HTTP {code})",
    },
    "note.firefox_http_error": {"en": "Firefox gets HTTP {code} too", "de": "auch Firefox bekommt HTTP {code}"},
    "note.firefox_login": {"en": "Firefox shows a login page: {title}", "de": "Firefox zeigt eine Anmeldeseite: {title}"},
    "note.firefox_parked": {
        "en": "Firefox shows a parked domain: {title}", "de": "Firefox zeigt eine geparkte Domain: {title}",
    },
    "note.login": {"en": "HTTP 401: login required", "de": "HTTP 401: Anmeldung nötig"},
    "note.http_bot": {"en": "HTTP {code}: {marker}", "de": "HTTP {code}: {marker}"},
    "note.parked": {"en": "domain parked or for sale ({marker})", "de": "Domain geparkt/verkauft ({marker})"},
    "note.soft404_title": {"en": "page says 'not found'", "de": "Seite meldet 'nicht gefunden'"},
    "note.to_home": {"en": "redirected to the home page: {url}", "de": "auf Startseite umgeleitet: {url}"},
    "note.moved": {"en": "moved to {url}", "de": "umgezogen nach {url}"},
    "note.home_forwards": {
        "en": "home page, forwards to {url}; the bookmark keeps the home page",
        "de": "Startseite, leitet weiter nach {url}; das Lesezeichen behält die Startseite",
    },
    "note.temp_redirect": {"en": "temporarily redirected to {url}", "de": "vorübergehend weitergeleitet nach {url}"},
    "note.not_web": {"en": "not an http(s) link", "de": "kein http(s)-Link"},
    "note.search_template": {
        "en": "search bookmark that is not checked: %s stands before the path (host name, port, login), or %s and %S are mixed",
        "de": "Such-Lesezeichen, nicht geprüft: %s steht vor dem Pfad (Rechnername, Port, Anmeldung), oder %s und %S sind gemischt",
    },
    "note.search_probe": {
        "en": "search bookmark: checked with the search word {word}",
        "de": "Such-Lesezeichen: mit dem Suchwort {word} geprüft",
    },
    "note.search_answers": {
        "en": "the site finds nothing for the test word (HTTP {code}), but answers a search for {word}",
        "de": "die Seite findet zum Testwort nichts (HTTP {code}), beantwortet aber eine Suche nach {word}",
    },
    "note.search_lost": {
        "en": "the search leads to {url}; the tool cannot carry %s over to that address",
        "de": "die Suche führt nach {url}; das Tool kann %s nicht in diese Adresse übertragen",
    },
    "note.dns_trouble": {"en": "DNS trouble (temporary)", "de": "DNS gestört (vorübergehend)"},
    "note.no_answer": {"en": "no answer within {seconds} s", "de": "keine Antwort in {seconds} s"},
    "note.unresolvable": {"en": "name cannot be resolved: {host}", "de": "Name nicht auflösbar: {host}"},
    "note.no_domain": {"en": "domain does not exist ({host})", "de": "Domain existiert nicht ({host})"},
    "note.connect_failed": {"en": "connection failed: {error}", "de": "Verbindung fehlgeschlagen: {error}"},
    "note.http_error": {"en": "{error}", "de": "{error}"},
    "note.cert_chain": {
        "en": "certificate chain incomplete (Firefox completes it)",
        "de": "Zertifikatskette unvollständig (Firefox ergänzt sie)",
    },
    "note.cert_local": {"en": "certificate: {reason} (local device)", "de": "Zertifikat: {reason} (lokales Gerät)"},
    "note.cert_warns": {
        "en": "certificate: {reason} – page reachable, browser warns",
        "de": "Zertifikat: {reason} – Seite erreichbar, Browser warnt",
    },
    "note.cert": {"en": "certificate: {reason}", "de": "Zertifikat: {reason}"},
    "note.http_only": {"en": "https fails, http works", "de": "https geht nicht, http schon"},
    # -- errors outside the TUI --
    "err.no_firefox": {
        "en": "No Firefox found: neither an installed Firefox, the Flatpak org.mozilla.firefox nor a 'firefox'"
        " command on PATH.",
        "de": "Kein Firefox gefunden: weder ein installierter Firefox noch das Flatpak org.mozilla.firefox noch"
        " ein Befehl 'firefox' im PATH.",
    },
    "err.firefox_start": {
        "en": "Firefox did not start or did not answer: {error}",
        "de": "Firefox ist nicht gestartet oder antwortet nicht: {error}",
    },
    "err.firefox_lost": {
        "en": "The connection to Firefox broke: {error}",
        "de": "Die Verbindung zu Firefox ist abgebrochen: {error}",
    },
    "err.offline": {
        "en": "No internet connection – nothing checked.",
        "de": "Keine Internetverbindung – nichts geprüft.",
    },
    "err.network": {
        "en": "{failing} of {total} links failed – more likely a network problem. Results discarded.",
        "de": "{failing} von {total} Links fehlgeschlagen – eher ein Netzproblem. Ergebnisse verworfen.",
    },
    "err.settings": {
        "en": "{path} cannot be read ({error}); using the defaults.",
        "de": "{path} ist nicht lesbar ({error}); verwende die Standardwerte.",
    },
    "err.settings_write": {
        "en": "{path} cannot be saved ({error}); the language holds for this run only.",
        "de": "{path} lässt sich nicht speichern ({error}); die Sprache gilt nur für diesen Lauf.",
    },
    "err.settings_not_saved": {
        "en": "{path} cannot be saved ({error}); nothing changed.",
        "de": "{path} lässt sich nicht speichern ({error}); nichts geändert.",
    },
    "err.no_profiles": {
        "en": "No Firefox profile with places.sqlite found.",
        "de": "Kein Firefox-Profil mit places.sqlite gefunden.",
    },
    "err.profile_not_found": {"en": "Profile {name} not found.", "de": "Profil {name} nicht gefunden."},
    "ui.confirm_new_check": {
        "en": "A check is still running. Stop it and start the new one? A plain check loses what it found so far;"
              " a check in Firefox keeps it.",
        "de": "Eine Prüfung läuft noch. Abbrechen und die neue starten? Eine normale Prüfung verliert, was sie"
              " bisher gefunden hat; eine Prüfung in Firefox behält es.",
    },
    "err.places_unreadable": {
        "en": "Could not read the bookmarks from places.sqlite: {error}",
        "de": "Konnte die Lesezeichen nicht aus places.sqlite lesen: {error}",
    },
    "err.snapshot": {
        "en": "Could not read a clean copy of places.sqlite.",
        "de": "Konnte keine saubere Kopie von places.sqlite lesen.",
    },
    "err.write_running": {
        "en": "A write to this profile is already running.",
        "de": "In dieses Profil wird gerade schon geschrieben.",
    },
    "err.old_state": {
        "en": "Cannot take over the state of an older version in {folder} ({error}). Close programs "
        "that use it, or repair or move the folder, then start again; nothing was changed.",
        "de": "Der Zustand einer älteren Version in {folder} lässt sich nicht übernehmen ({error}). "
        "Programme schließen, die ihn benutzen, oder den Ordner reparieren oder verschieben, dann neu "
        "starten; geändert wurde nichts.",
    },
    "err.firefox_running": {
        "en": "Firefox is still running with this profile. Please close Firefox.",
        "de": "Firefox läuft noch mit diesem Profil. Bitte Firefox schließen.",
    },
    "err.schema": {
        "en": "places.sqlite has schema {schema}, verified are only {verified}. "
        "Run scripts/firefox_oracle.py first, then add the schema to VERIFIED_SCHEMAS.",
        "de": "places.sqlite hat Schema {schema}, geprüft sind nur {verified}. "
        "Erst scripts/firefox_oracle.py laufen lassen, dann das Schema in VERIFIED_SCHEMAS eintragen.",
    },
    "err.consistency": {
        "en": "Consistency check failed, nothing written: {problems}",
        "de": "Konsistenzprüfung fehlgeschlagen, nichts geschrieben: {problems}",
    },
    "err.foreign_count": {"en": "foreign_count {found} ≠ {expected} for {url}", "de": "foreign_count {found} ≠ {expected} für {url}"},
    "err.url_hash": {"en": "wrong url_hash for {url}", "de": "url_hash falsch für {url}"},
    "err.origin": {"en": "origin missing for {url}", "de": "origin fehlt für {url}"},
    "err.quick_check": {"en": "PRAGMA quick_check reports errors", "de": "PRAGMA quick_check meldet Fehler"},
    "err.positions": {"en": "positions in folder {parent} not consecutive", "de": "Positionen im Ordner {parent} nicht fortlaufend"},
    "err.bookmark_not_found": {"en": "Bookmark {guid} not found", "de": "Lesezeichen {guid} nicht gefunden"},
    "err.not_a_bookmark": {"en": "{guid} is not a bookmark", "de": "{guid} ist kein Lesezeichen"},
    "err.folder_not_empty": {"en": "Non-empty folders are not deleted.", "de": "Nicht-leere Ordner werden nicht gelöscht."},
    "err.tag_too_long": {"en": "Tag longer than {limit} characters: {tag}…", "de": "Tag länger als {limit} Zeichen: {tag}…"},
    "err.invalid_url": {"en": "not a valid URL: {url}", "de": "keine gültige URL: {url}"},
    # -- Firefox root folders --
    "root.menu": {"en": "Menu", "de": "Menü"},
    "root.toolbar": {"en": "Toolbar", "de": "Symbolleiste"},
    "root.unfiled": {"en": "Other Bookmarks", "de": "Weitere Lesezeichen"},
    "root.mobile": {"en": "Mobile", "de": "Mobil"},
    "root.tags": {"en": "Tags", "de": "Tags"},
    # -- profiles --
    "profile.default": {"en": "default", "de": "Standard"},
    "profile.path": {"en": "path", "de": "Pfad"},
    "profile.running": {"en": "– running", "de": "– läuft"},
    # -- command line --
    "cli.description": {"en": "Check and repair Firefox bookmarks.", "de": "Firefox-Lesezeichen prüfen und reparieren."},
    "cli.profile": {
        "en": "profile name or path (without: choose in the TUI)",
        "de": "Profilname oder Pfad (ohne: Auswahl in der TUI)",
    },
    "cli.lang": {
        "en": "language: en or de (saved for next time; default en)",
        "de": "Sprache: en oder de (wird gespeichert; Standard en)",
    },
    "cli.version": {"en": "show the version and exit", "de": "Version anzeigen und beenden"},
    "cli.tui": {"en": "start the user interface (default)", "de": "Oberfläche starten (Standard)"},
    "cli.check": {
        "en": "check all links without the user interface (e.g. from a timer)",
        "de": "alle Links prüfen, ohne Oberfläche (z.B. für einen Timer)",
    },
    "cli.firefox": {
        "en": "open the links with bot protection or error in a headless Firefox and judge what it shows",
        "de": "Links mit Botschutz oder Fehler in einem Firefox ohne Fenster öffnen und danach einordnen",
    },
    "cli.firefox_checking": {
        "en": "Profile {name}: a headless Firefox opens {links} links with bot protection or error …",
        "de": "Profil {name}: ein Firefox ohne Fenster öffnet {links} Links mit Botschutz oder Fehler …",
    },
    "cli.problems_only": {
        "en": "check again only links that had a problem",
        "de": "nur bisher auffällige Links erneut prüfen",
    },
    "cli.apply": {
        "en": "write planned changes (Firefox must be closed)",
        "de": "vorgemerkte Änderungen schreiben (Firefox muss geschlossen sein)",
    },
    "cli.categories": {"en": "explain the categories", "de": "Kategorien erklären"},
    "cli.profiles": {"en": "list the profiles found", "de": "gefundene Profile anzeigen"},
    "cli.checking": {
        "en": "Profile {name}: checking {links} links ({bookmarks} bookmarks) …",
        "de": "Profil {name}: prüfe {links} Links ({bookmarks} Lesezeichen) …",
    },
    "cli.applied": {
        "en": "{applied} written, {gone} no longer there, {invalid} invalid. Backup: {backup}",
        "de": "{applied} geschrieben, {gone} nicht mehr vorhanden, {invalid} ungültig. Backup: {backup}",
    },
    # -- TUI: keys --
    "key.quit": {"en": "Quit", "de": "Beenden"},
    "key.cancel": {"en": "Cancel", "de": "Abbrechen"},
    "key.yes": {"en": "Yes", "de": "Ja"},
    "key.save": {"en": "Save", "de": "Speichern"},
    "key.check_visible": {"en": "Check", "de": "Prüfen"},
    "key.check_all": {"en": "Check all", "de": "Alle prüfen"},
    "key.check_selected": {"en": "Recheck", "de": "Neu prüfen"},
    "key.check_firefox": {"en": "Check in Firefox", "de": "In Firefox prüfen"},
    "key.open": {"en": "Open", "de": "Öffnen"},
    "key.open_batch": {"en": "Open next {n}", "de": "Nächste {n} öffnen"},
    "key.mark": {"en": "Mark", "de": "Markieren"},
    "key.mark_all": {"en": "Mark all", "de": "Alle markieren"},
    "key.edit": {"en": "Edit", "de": "Bearbeiten"},
    "key.suggestion": {"en": "Use suggestion", "de": "Vorschlag"},
    "key.delete": {"en": "Delete", "de": "Löschen"},
    "key.ignore": {"en": "Ignore", "de": "Ignorieren"},
    "key.unignore": {"en": "Unignore", "de": "Wieder beachten"},
    "key.undo": {"en": "Undo", "de": "Rückgängig"},
    "key.unqueue": {"en": "Drop change", "de": "Änderung verwerfen"},
    "key.apply": {"en": "Apply", "de": "Anwenden"},
    "key.profile": {"en": "Profile", "de": "Profil"},
    "key.search": {"en": "Search", "de": "Suchen"},
    "key.whitelist": {"en": "Whitelist", "de": "Whitelist"},
    "key.help": {"en": "Help", "de": "Hilfe"},
    "key.language": {"en": "Deutsch", "de": "English"},
    # -- TUI: screens --
    "ui.pick_profile": {"en": "Which Firefox profile should be checked?", "de": "Welches Firefox-Profil soll geprüft werden?"},
    "ui.no": {"en": "No", "de": "Nein"},
    "ui.edit_title": {"en": "Edit bookmark – {folder}", "de": "Lesezeichen bearbeiten – {folder}"},
    "ui.title": {"en": "Title", "de": "Titel"},
    "ui.url": {"en": "URL", "de": "URL"},
    "ui.tags": {"en": "Tags", "de": "Tags"},
    "ui.tags_hint": {
        "en": "Tags (comma-separated; while typing, ↓ picks an existing tag)",
        "de": "Tags (mit Komma getrennt; beim Tippen wählt ↓ einen vorhandenen Tag)",
    },
    "ui.page_title": {"en": "Page title: {title}", "de": "Seitentitel: {title}"},
    "ui.folder": {"en": "Folder", "de": "Ordner"},
    "ui.status": {"en": "Status", "de": "Status"},
    "ui.use_suggestion": {"en": "Use suggestion", "de": "Vorschlag übernehmen"},
    "ui.wayback": {"en": "Wayback archive", "de": "Wayback-Archiv"},
    "ui.check_url": {"en": "Check URL", "de": "URL prüfen"},
    "ui.in_browser": {"en": "In browser", "de": "Im Browser"},
    "ui.not_checked": {"en": "Not checked yet.", "de": "Noch nicht geprüft."},
    "ui.status_line": {"en": "Status: {status}  {detail}", "de": "Status: {status}  {detail}"},
    "ui.suggestion": {"en": "Suggestion: {url}", "de": "Vorschlag: {url}"},
    "ui.suggestion_label": {"en": "Suggestion:", "de": "Vorschlag:"},
    "ui.wayback_asking": {"en": "Asking the Wayback archive …", "de": "Frage das Wayback-Archiv …"},
    "ui.wayback_down": {"en": "Wayback archive not reachable: {error}", "de": "Wayback-Archiv nicht erreichbar: {error}"},
    "ui.wayback_used": {"en": "Archived copy inserted: {url}", "de": "Archivkopie eingesetzt: {url}"},
    "ui.wayback_none": {"en": "No archived copy found.", "de": "Keine Archivkopie gefunden."},
    "ui.checking": {"en": "Checking …", "de": "Prüfe …"},
    "ui.search": {"en": "Search title, URL, folder, tags … (/)", "de": "Suchen in Titel, URL, Ordner, Tags … (/)"},
    "ui.keyword": {"en": "Keyword: {keyword}", "de": "Schlüsselwort: {keyword}"},
    "ui.address": {"en": "Address:", "de": "Adresse:"},
    "ui.lands_on": {"en": "Lands on:", "de": "Landet auf:"},
    "ui.history": {"en": "History: {entries}", "de": "Verlauf: {entries}"},
    "ui.planned": {"en": "Planned: {change}", "de": "Geplant: {change}"},
    "ui.no_profile": {"en": "No Firefox profile found.", "de": "Kein Firefox-Profil gefunden."},
    "ui.opened": {"en": "{n} link(s) opened in the browser.", "de": "{n} Link(s) im Browser geöffnet."},
    "ui.batch_opened": {"en": "Tabs {first}–{last} of {total} opened. ", "de": "Tabs {first}–{last} von {total} geöffnet. "},
    "ui.batch_more": {"en": "Press b again for the next ones.", "de": "Nochmal b für die nächsten."},
    "ui.batch_done": {"en": "That was all of them.", "de": "Das waren alle."},
    "ui.check_start": {"en": "Checking {n} links …", "de": "Prüfe {n} Links …"},
    "ui.firefox_start": {
        "en": "A headless Firefox opens {n} links, one after another …",
        "de": "Ein Firefox ohne Fenster öffnet {n} Links, einen nach dem anderen …",
    },
    "ui.firefox_none": {
        "en": "No link with bot protection or error in this list.",
        "de": "Kein Link mit Botschutz oder Fehler in dieser Liste.",
    },
    "ui.check_done": {"en": "Done: {n} checked, {problems} with problems.", "de": "Fertig: {n} geprüft, {problems} auffällig."},
    "ui.queued": {
        "en": "Change planned. Press a to apply (Firefox must be closed).",
        "de": "Änderung vorgemerkt. Mit a anwenden (Firefox muss dafür zu sein).",
    },
    "ui.no_suggestion": {"en": "No suggestion for the selection.", "de": "Kein Vorschlag für die Auswahl."},
    "ui.urls_queued": {"en": "{n} new URL(s) planned.", "de": "{n} neue URL(s) vorgemerkt."},
    "ui.confirm_delete": {"en": "Plan to delete {n} bookmark(s)?", "de": "{n} Lesezeichen zum Löschen vormerken?"},
    "ui.and_more": {"en": "… and {n} more", "de": "… und {n} weitere"},
    "ui.ignored": {"en": "{n} link(s) ignored.", "de": "{n} Link(s) ignoriert."},
    "ui.unignored": {"en": "{n} link(s) no longer ignored.", "de": "{n} Link(s) nicht mehr ignoriert."},
    "ui.ignore_title": {"en": "Ignore {n} link(s)", "de": "{n} Link(s) ignorieren"},
    "ui.ignore_hint": {
        "en": "The address: only this link, in this profile. The domain: every link of the domain, "
        "in every profile (it goes on the whitelist). Ignored links are not checked; z takes it back.",
        "de": "Die Adresse: nur dieser Link, in diesem Profil. Die Domain: jeder Link der Domain, "
        "in allen Profilen (sie kommt auf die Whitelist). Ignorierte Links werden nicht geprüft; z nimmt es zurück.",
    },
    "ui.ignore_address": {"en": "Only the address(es) ({n})", "de": "Nur die Adresse(n) ({n})"},
    "ui.ignore_domain": {"en": "The whole domain: {hosts}", "de": "Die ganze Domain: {hosts}"},
    "ui.undone": {"en": "Undone: {step}", "de": "Rückgängig gemacht: {step}"},
    "ui.domain_skipped": {
        "en": "Domain ignored (on the whitelist): not checked (i or w changes it)",
        "de": "Domain ignoriert (auf der Whitelist): wird nicht geprüft (i oder w ändert das)",
    },
    "ui.whitelist_title": {"en": "Whitelist – {hosts}", "de": "Whitelist – {hosts}"},
    "ui.whitelist_hint": {
        "en": "Applies to every profile. The list is kept in settings.json.",
        "de": "Gilt für alle Profile. Die Liste steht in settings.json.",
    },
    "ui.whitelist_allow": {
        "en": "Allow these tracker parameters on this domain",
        "de": "Diese Tracker-Parameter auf dieser Domain erlauben",
    },
    "ui.whitelist_skip_button": {"en": "Do not check this domain any more", "de": "Diese Domain nicht mehr prüfen"},
    "ui.whitelist_unskip_button": {"en": "Check this domain again", "de": "Diese Domain wieder prüfen"},
    "ui.whitelist_allow_params": {"en": "Parameters allowed on {hosts}.", "de": "Parameter auf {hosts} erlaubt."},
    "ui.whitelist_skip": {"en": "{hosts} will not be checked any more.", "de": "{hosts} wird nicht mehr geprüft."},
    "ui.whitelist_unskip": {"en": "{hosts} will be checked again.", "de": "{hosts} wird wieder geprüft."},
    "ui.nothing_queued": {"en": "No changes planned.", "de": "Keine Änderungen vorgemerkt."},
    "ui.nothing_to_drop": {
        "en": "No change planned for this row (or the marked rows).",
        "de": "Für diese Zeile (oder die markierten) ist keine Änderung vorgemerkt.",
    },
    "ui.close_firefox": {
        "en": "Firefox is still running with this profile. Please close Firefox, then press a.",
        "de": "Firefox läuft noch mit diesem Profil. Bitte Firefox schließen und dann a drücken.",
    },
    "ui.confirm_apply": {
        "en": "Write {n} changes to Firefox?\n({deletes} delete, {updates} change)\n\n"
        "places.sqlite is backed up first. Firefox Sync takes the changes at the next start.",
        "de": "{n} Änderungen in Firefox schreiben?\n({deletes} löschen, {updates} ändern)\n\n"
        "Vorher wird places.sqlite gesichert. Firefox Sync übernimmt die Änderungen beim nächsten Start.",
    },
    "ui.nothing_written": {"en": "Nothing written: {error}", "de": "Nichts geschrieben: {error}"},
    "ui.written": {"en": "{n} changes written. Backup in {backup}", "de": "{n} Änderungen geschrieben. Backup in {backup}"},
    "ui.gone": {"en": "{n} bookmark(s) no longer existed.", "de": "{n} Lesezeichen gab es nicht mehr."},
    "ui.invalid": {"en": "Invalid (stays planned): {items}", "de": "Ungültig (bleibt vorgemerkt): {items}"},
}

_current = DEFAULT


def language() -> str:
    return _current


def set_language(lang: str) -> None:
    global _current
    if lang not in LANGUAGES:
        raise ValueError(f"language must be one of {', '.join(LANGUAGES)}, not {lang!r}")
    _current = lang


def t(key: str, /, **args: object) -> str:
    """The text for `key` in the current language, with its placeholders filled in."""
    return TEXTS[key][_current].format(**args)


@dataclass(frozen=True)
class Msg:
    """A text kept as key and arguments, so it can be shown in whichever language is current."""

    key: str
    args: tuple[tuple[str, str], ...] = ()

    def render(self) -> str:
        return t(self.key, **dict(self.args))


def msg(key: str, /, **args: object) -> Msg:
    if key not in TEXTS:
        raise KeyError(key)
    return Msg(key, tuple((name, str(value)) for name, value in args.items()))


def render(notes: Iterable[Msg]) -> str:
    return "; ".join(n.render() for n in notes)


def notes_to_json(notes: Iterable[Msg]) -> str:
    return json.dumps([[n.key, dict(n.args)] for n in notes], ensure_ascii=False)


def notes_from_json(text: str) -> tuple[Msg, ...]:
    """Raises ValueError for text that is not a list of known messages."""
    notes = tuple(Msg(key, tuple(args.items())) for key, args in json.loads(text))
    unknown = [n.key for n in notes if n.key not in TEXTS]
    if unknown:
        raise ValueError(f"unknown message keys: {unknown}")
    return notes
