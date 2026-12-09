# Garmin Wrapped

Ein interaktiver, dunkler Jahresrückblick aus deinen Garmin-Daten, erzeugt als einzelne HTML-Datei.
Die Daten kommen über die offizielle **Garmin Personal API**. Alle Texte werden aus deinen berechneten Zahlen
erzeugt. Fehlende Metriken werden weggelassen, nichts wird erfunden.

## Inhalt des Berichts

Kapitel mit Sportmix, Jahresverlauf, Fitness (Läufe, Effizienz, VO₂max, Fitness-Alter), Belastung (Training Effect,
Herzfrequenzzonen), Mustern (u. a. Cardiac Drift) und Erholung (Schlaf, Body Battery, Stress) sowie Rekorden.
Am Ende steht, welche Abschnitte mit Daten gefüllt werden konnten.

Der Bericht passt sich an deine Sportarten an: Laufen, Golf, Rad, Schwimmen, Wandern, Gehen, Kraft, Yoga, Rudern,
Wintersport, Racket-Sportarten und Cardio haben eigene Gruppen. Für die ein oder zwei häufigsten Nicht-Lauf-Sportarten
(ab 5 Einheiten) gibt es ein eigenes Kapitel. Lauf-Auswertungen (Effizienz, Drift, Zonen) erscheinen nur bei mindestens
3 Läufen ab 5 km. Kapitel ohne Daten werden ausgeblendet und die Nummerierung passt sich an.

## Screenshots

Die Bilder zeigen einen Beispielbericht mit anonymisierten und verrauschten Demo-Daten, keine echten Trainingsdaten.

**Übersicht und Sportmix**

![Übersicht und Sportmix](docs/screenshots/01-uebersicht.jpg)

**Jahresverlauf und Hauptsport**

![Jahresverlauf und Hauptsport](docs/screenshots/02-jahr-hauptsport.jpg)

**Fitness und Effizienz**

![Fitness und Effizienz](docs/screenshots/03-fitness.jpg)

**Belastung und Intensität**

![Belastung und Intensität](docs/screenshots/04-belastung.jpg)

**Versteckte Muster**

![Versteckte Muster](docs/screenshots/05-muster.jpg)

**Regeneration und Alltag**

![Regeneration und Alltag](docs/screenshots/06-erholung.jpg)

**Sportler-Profil und Empfehlungen**

![Sportler-Profil und Empfehlungen](docs/screenshots/07-profil-empfehlungen.jpg)

## Voraussetzungen

- Python 3.12 oder neuer
- Ein Personal-API-Key von Garmin

## Installation

```bash
# Installiert python packages
./01_install.sh
```

## Key bereitstellen

Entweder als Umgebungsvariable:

```bash
export GARMIN_PERSONAL_API_KEY='...'
```

oder in der Datei `~/.config/garmin/connect-personal-api-key`. Der Key gehört nie ins Repository.
Aus Cloud-IPs kann der Token-Endpunkt mit 500 antworten, starte das Skript dann aus dem Heimnetz.

## Benutzung

```bash
python3 garmin_wrapped.py --year 2026 --name "Vorname Nachname" --language de
```

| Option | Bedeutung |
| --- | --- |
| `--year` | Jahr des Rückblicks |
| `--name` | Name im Titel |
| `--language de\|en` | Sprache des Berichts (Standard `de`) |
| `--offline` | nur Cache lesen, keine API-Aufrufe |
| `--refresh` | Cache ignorieren und neu laden |
| `--probe` | je einen Beispieldatensatz holen und Feldnamen zeigen (Fehlersuche) |
| `--plan-start`, `--plan-end` | optionale Trainingsplan-Phase (`YYYY-MM-DD`) für "Plan gegen frei" |
| `--drift-min-km`, `--drift-max` | Mindestlänge und maximale Anzahl Läufe für Cardiac Drift |

Alternativ mit `run.sh`: `cp config.example.sh config.sh`, Key eintragen, dann `./run.sh` oder `./run.sh --offline`.

Das Ergebnis ist `garmin_wrapped_<Jahr>.html`. Die Rohdaten liegen als JSON in `garmin_cache/`, sodass sich der
Bericht beliebig oft ohne neue API-Abfragen erzeugen lässt.

## Hinweise

- `wrapped_template.html` muss im selben Ordner wie `garmin_wrapped.py` liegen.
- Cardiac Drift wird aus den Runden der Original-FIT-Datei berechnet (Drift = (EF1 − EF2) / EF1, erste Runde als
  Einlaufen ausgeschlossen). Läufe mit über 5 % schnellerer zweiter Hälfte gelten als gesteigert und erhalten keinen Drift.
- VO₂max und Fitness-Alter nutzen nicht dokumentierte Endpunkte und können sich ändern.
- Cache und erzeugte Berichte enthalten persönliche Gesundheitsdaten und sind per `.gitignore` ausgeschlossen.
- Garmin-Logo und Markenschriftzüge sind bewusst nicht enthalten. Dieses Projekt steht in keiner Verbindung zu Garmin.

## Lizenz

MIT, siehe [LICENSE](LICENSE).
