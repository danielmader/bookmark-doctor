# Status

Stand 2026-12-05.

## Fertig

- Lesen aller Profile (nativ + Flatpak, gleiche Dateien werden zusammengefasst), Profilauswahl.
- Link-Prüfung mit Kategorien, Verlauf und Bestätigung toter Links über zwei Läufe.
- DNS-Drosselung: Ein ungedrosselter erster Lauf hat am 2026-12-05 das Ratenlimit des
  Pi-hole ausgelöst (der Resolver antwortete `REFUSED`, DNS am ganzen Rechner ca. 1 min weg).
  Seitdem: 3 neue Hosts/s, Pause bei `EAI_AGAIN`.
- TUI: prüfen, Kategorien stapelweise im Browser öffnen, bearbeiten (Tags, Wayback,
  Vorschlag), löschen, ignorieren, anwenden.
- Schreibweg nach Firefox-Quellcode; geprüft mit `scripts/firefox_oracle.py` gegen
  Firefox 161 (Schema 88): URL-Wechsel mit Tags und Schlüsselwort, Tag setzen, Löschen
  mit Tombstone, Konsistenz. Ein unabhängiger Review gegen den Firefox-Quellcode fand
  am 2026-12-05 acht Abweichungen in Randfällen (Tag-Schreibweise, Tag-Ordner mit gleichem
  Namen in anderer Schreibweise, Längengrenzen, unnötige Sync-Zähler, Frecency-Trigger);
  alle behoben und als Tests in `tests/test_places.py` festgehalten.

## Offen

- **Sync-Upload nicht beobachtet.** Die Zähler stehen wie bei Firefox selbst, aber ein
  echter Sync-Lauf nach `apply` wurde noch nicht geprüft. Vorschlag: erste echte Anwendung
  mit 1–2 Änderungen, dann auf einem zweiten Gerät nachsehen.
- Nicht geprüft: ob `ada_url` bei IDN-Hosts und ungewöhnlichen Schemata dieselbe `href`
  liefert wie Firefox. Wenn nicht, legt ein URL-Wechsel eine zweite `moz_places`-Zeile für
  dieselbe Seite an (harmlos, aber unschön). Prüfbar mit einem Fall im Orakel-Skript.
- Erkennung von Botschutz und geparkten Domains beruht auf Textmustern; nach den ersten
  echten Läufen nachschärfen.
- Keine Lizenz festgelegt. `places.py` und `placesfn.py` enthalten aus Firefox übernommenen
  Code (MPL-2.0).
