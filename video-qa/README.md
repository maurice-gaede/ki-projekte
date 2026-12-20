# Video-QA: automatische Qualitätsprüfung für Kurzvideos

**Problem:** KI-produzierte Videos hatten immer wieder Fehler, die erst beim Anschauen auffielen: Ton zu schnell, Untertitel über dem Gesicht, zu dunkle Szenen, zu lange Einstellungen. Die Selbstbewertung der KI war regelmäßig zu optimistisch.

**Lösung:** Ein Python-Skript, das jedes fertige Video vor der Freigabe misst und eine Ampel ausgibt. Jeder Fehler, den ich manuell gefunden habe, wurde zu einer festen Regel und, wo möglich, zu einer automatischen Prüfung.

**Was es prüft (Auszug):** Länge, Auflösung und Farbraum, Lautheit (LUFS, True Peak), Helligkeit und Sättigung im Vergleich zu einer Referenzanalyse, Schnittfrequenz, minimale und maximale Einstellungslänge, Wiederholungen, Anteil der Hauptfigur im Bild. Ausgabe: `report.md`, `report.json`, ein Kontaktbogen mit Safe-Zones und ein Bild pro Einstellung.

```bash
python3 studio_qa.py video.mp4 ausgabeordner
```

Benötigt: Python 3, numpy, Pillow, ffmpeg.

**Grenzen:** Die Prüfung ersetzt nicht das Anschauen. Identität der Figur, Lippensynchronität und Wirkung der Pointe prüfe ich weiterhin selbst, mit einer festen 12-Punkte-Bewertung.
