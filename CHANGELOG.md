# Changelog

Alle nennenswerten Änderungen von Bookmark Doctor. Die Versionen folgen
[Semantic Versioning](https://semver.org/lang/de/).

## 1.0.0 – 2026-12-08

Erste Version mit Nummer. Was sie kann, steht im [README](README.md); kurz:

- Liest alle Firefox-Profile (nativ und Flatpak) und prüft die Links der Lesezeichen. Jeder Link
  bekommt eine Kategorie: ok, umgezogen, tot, geparkt, „Seite weg?“, Botschutz, Fehler, langsam,
  lokal, nur http, übersprungen.
- Ein toter Link gilt erst nach zwei Prüfungen im Abstand von mindestens 20 Stunden als bestätigt.
- Links mit Botschutz kann ein Firefox ohne Fenster nachprüfen (Taste `f`, Befehl `firefox`).
- Eigene Kategorien für Lesezeichen ohne Tag, doppelte Lesezeichen und URLs mit Tracker.
- Textoberfläche auf Englisch und Deutsch: bearbeiten mit Tag-Vorschlägen, Vorschläge übernehmen,
  löschen, ignorieren (Adresse oder Domain), Whitelist, Rückgängig mit `z`.
- Schreibt Änderungen in `places.sqlite` und behält dabei Tags und Schlüsselwort. Vorher legt es
  eine Sicherung an und hält Firefox' Profilsperre.
- Befehle ohne Oberfläche: `check`, `firefox`, `apply`, `profiles`, `categories`, `--version`.

Zuletzt behoben, nach einem Code-Review:

- Eine Adresse, die sich nicht lesen lässt, beendet die Prüfung nicht mehr.
- Ein langer Artikel, der einen Parking-Dienst nur erwähnt, gilt nicht mehr als geparkt.
- Eine Nachprüfung von Links, die fast alle tot sind, wird gespeichert statt verworfen.
- Im Bearbeiten-Dialog lässt sich ein geplantes Feld wieder auf den alten Wert setzen.
- Die Profilsperre bleibt bestehen, wenn während des Schreibens noch einmal `a` gedrückt wird.
