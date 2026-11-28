# Hardware-Erkenntnisse: Brother PT-P900W / PT-P900Wc

Ergebnisse aus Tests am echten Gerät (PT-P900Wc, Firmware V0213). Grundlage ist die offizielle Brother-Referenz
*Software Developer's Manual – Raster Command Reference PT-P900/P900W/P950NW/P910BT*, Version 1.02.

## Identität

- Der **PT-P900Wc** meldet sich protokollseitig als **PT-P900W**: SNMP `hrDeviceDescr` = „Brother PT-P900W“, Raster-Status
  Modellcode `0x6F`. Damit gilt die Raster-Referenz der P900-Serie vollständig.
- Fehler in der Doku: Dort steht für den PT-P900W „"o" (69h)“. ASCII „o“ ist aber `6Fh`, und genau diesen Wert meldet das Gerät.
- In der Web-Oberfläche steht die Emulation auf „P-touch Template“. Das stört nicht, denn jeder Auftrag schaltet per
  `ESC i a 01` in den Rastermodus. Druckereinstellungen müssen nicht geändert werden.

## Status: per SNMP statt über TCP 9100

- `ESC i S` über TCP 9100 bleibt **ohne Antwort**. Das passt zur Doku (Kap. 5.6): Netzwerkdruck ist einseitig.
- Derselbe 32-Byte-Statusblock steht per **SNMP v2c** (Community `public`) unter
  `1.3.6.1.4.1.2435.3.3.9.1.6.1.0` bereit. Beispiel mit eingelegtem 12-mm-Flexible-ID-Band:

```
80 20 42 30 6f 30 04 00 00 00 0c 14 00 00 00 00 00 00 00 00 00 00 00 00 90 08 00 00 00 00 00 00
```

| Byte | Wert | Bedeutung |
|---|---|---|
| 4 | 6F | Modell PT-P900W |
| 6 | 04 | Netzteil |
| 7/8/9 | 00 | keine Fehler |
| 10 | 0C | Bandbreite 12 mm |
| 11 | 14 | Flexible-ID-Band |
| 24 | 90 | Bandfarbe Weiß (Flex. ID) |
| 25 | 08 | Schriftfarbe Schwarz |
| 19 | 00 | Phase: bereit (01 = druckt) |

Weitere nützliche OIDs: `hrPrinterStatus` (1.3.6.1.2.1.25.3.5.1.1.1: 3 = idle, 4 = printing),
`prtInputMediaName` (1.3.6.1.2.1.43.8.2.1.12.1.1, z. B. „12mm(0.47")“), Seriennummer
(1.3.6.1.4.1.2435.2.3.9.4.2.1.5.5.1.0), Firmware (1.3.6.1.4.1.2435.2.4.3.99.3.1.6.1.2.5).

Die Auflösung lässt sich nicht abfragen. Laut Doku: 360 × 360 dpi, optional 360 × 720 dpi (nur laminierte Bänder),
Druckkopf mit 560 Pins, 70 Bytes pro Rasterzeile.

## Pin-Zuordnung (per Kalibrierdruck bestimmt)

Die Bibliotheken `nbuchwitz/ptouch` und `masatomizuta/py-brotherlabel` setzen das Bild um **16 Pins** unterschiedlich.
Ein Kalibrierstreifen mit mehreren gegeneinander versetzten Feldern hat das geklärt: Mittig auf dem Band liegt das Bild
nur, wenn Bildzeile 0 auf dem Pin liegt, den Tabelle 2.3.5 als **„right margin“** angibt (12 mm: Pin 213, nicht 197).
Das MSB von Byte 0 ist Pin 0. Der Unterschied „right − left“ beträgt bei allen Bandbreiten genau 16, die Korrektur gilt
also allgemein. `py-brotherlabel` verwendet dieselbe Zuordnung.

Beim ersten Testdruck fiel das nicht auf, weil das Etikett rundum 16 Punkte Sicherheitsabstand hatte. Sichtbar wurde
es erst bei Inhalten, die bis an den Rand reichen: oben weniger Rand als unten.

Für Abweichungen einzelner Kassetten gibt es zusätzlich eine Feinjustierung (Einstellung „Vertikaler Versatz“,
`POST /api/printer/calibrate` druckt den Kalibrierstreifen).

## Kompression

PackBits gemäß Doku, einschließlich der leicht zu übersehenden Regel: Wird eine komprimierte Zeile länger als
70 Bytes, muss sie als ein einziger Literalblock gesendet werden (`45h` + 70 Bytes = 71 Bytes).

## Ablauf eines Auftrags

`200 × NUL` · `ESC @` · pro Seite: `ESC i a 01` · `ESC i z` (mit `PI_WIDTH`, damit der Drucker eine falsche Kassette
ablehnt statt Band zu verschwenden) · `ESC i M 40` (Autoschnitt) · `ESC i A 01` · `ESC i K` (Halbschnitt / kein
Kettendruck / Hochauflösung) · `ESC i d` (Rand) · `M 02` · `G`/`Z`-Zeilen · `0C` bzw. `1A` (letzte Seite).

## Physisch bestätigt

- Testdruck #001 (Phase 1): Text auf 12 mm, korrekte Lage, nicht gespiegelt, automatischer Schnitt
- Testdruck #002 (Phase 2): kompletter Weg über REST-API, Warteschlange und Renderer mit Symbol, zwei Schriften und QR-Code.
  Der Duplikatschutz (gleiche `request_id`) wurde am echten System geprüft.
- Kalibrierstreifen und Kontrolletikett: Nach der Korrektur der Pin-Zuordnung ist auf einem 12-mm-Band oben und unten
  gleich viel Rand.

## Mehrfachdruck, Schnitt, Bandsparmodus, Auflösung (Hardwaretests 2026-11-28)

Getestet mit einer No-Name-Kassette (12 mm, gold/weiß), die sich als „Flexible ID, weiß/schwarz“ meldet.

| Funktion | Ergebnis |
|---|---|
| Mehrere Etiketten in einem Auftrag (Seriendruck, Exemplare) | ✅ |
| Vollschnitt (`ESC i M` 40h) | ✅ jedes Etikett einzeln |
| Vollschnitt + Halbschnitt (`ESC i K` 0Ch) | ✅ einzeln geschnitten, jeweils mit vorgeschnittener Abziehlasche |
| Nur Halbschnitt (Autoschnitt aus) | ✅ zusammenhängender Streifen, Halbschnitt zwischen den Etiketten, am Ende ganz geschnitten |
| Bandsparmodus (Kettendruck, `ESC i K` ohne Bit 3) | ✅ letztes Etikett bleibt im Gerät und kommt mit dem nächsten Auftrag heraus, ohne neuen Vorlauf |
| Hohe Auflösung 360 × 720 dpi | ⚠️ mit diesem Band vom Drucker abgelehnt (erweiterter Fehler 1Dh), weil hohe Auflösung laut Doku nur auf laminiertem TZe-Band geht. Mit laminiertem Brother-Band **noch ungetestet**. |

### Wichtige Erkenntnisse

- **`PI_RECOVER` (ESC i z, Bit 7) führt zu Doppeldrucken.** Mit gesetztem Flag hat der Drucker Aufträge mehrfach
  ausgegeben, wenn er sie für gestört hielt. Das Flag ist deshalb standardmäßig aus.
- **Keine Statusabfragen während des Drucks.** Die Brother-Doku schreibt das vor, und auch SNMP-Abfragen während des
  Drucks haben Fehler ausgelöst. Label Studio wartet die geschätzte Druckdauer ohne Abfragen ab.
- **„Kommunikationsfehler“ nach Halbschnitt-Aufträgen ist harmlos.** Nach längeren Aufträgen mit Halbschnitt setzt
  der Drucker dieses Bit, obwohl alles korrekt gedruckt ist und die LED grün bleibt. Das gilt auch, wenn während des
  Drucks keine Abfragen stattfinden und der Auftrag formal einwandfrei ist (geprüft mit einem unabhängigen Parser).
  Label Studio wertet es als Hinweis, nicht als Fehler.
- **Fehler 1Dh (hohe Auflösung) blockiert das Gerät.** Oberste LED und Ein/Aus-Taste blinken orange. Ein
  Software-Reset (Invalidate + Initialize) löscht den Fehler nicht, ein kurzer Druck auf die Ein/Aus-Taste schon.
  Danach werden wartende Etiketten (auch ein im Bandsparmodus zurückgehaltenes) normal ausgegeben. Label Studio
  lehnt hohe Auflösung deshalb vorab ab, wenn das Band nicht als laminiert (Medientyp 01h) gemeldet wird.
- **Die TCP-Verbindung bleibt bis zum Druckende offen.** Das ist robuster, auch hinter dem Netzwerk-Proxy von Docker Desktop.
