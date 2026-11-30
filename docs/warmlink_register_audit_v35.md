# WarmLink-Registeraudit V3.5 im Desktop

Grundlage ist die Mainboard-Firmware GL/BL V3.5 mit Softwarecode 82400644. Bei Abweichungen haben belegte Firmware- und Livebefunde Vorrang vor den Cloud-Metadaten. Die Prüfpositionen stützen sich auf die 15 verlinkten RE-Dokumente einschließlich Nachaudits und auf den veröffentlichten Cloud-Abgleich. [#214](https://github.com/dosordie/FoxAir_Control/issues/214) · [#212](https://github.com/dosordie/FoxAir_Control/issues/212)

## Registerdifferenzen

| Nr. | MAIN / Code | Ergebnis | Desktop-Semantik |
| --- | --- | --- | --- |
| 1 | 1387 DP1 | Umgesetzt | 0 aus, 1 Diagnose, 2 aktive Regelung. Standard 0. Diagnose und Regelung nutzen die ADC-Kanäle der L2/L3-Strommessung. |
| 2 | 1388 DP2 | Umgesetzt | Signed /10 K, −10 bis 10, Standard 2 K. Untergrenze Taupunkt plus DP2, nachgelagerte Begrenzung durch R09. |
| 3 | 1389 DP3 | Umgesetzt | Signed /10 K, 4 bis 25, Standard 4 K. Kühlstopp bei Raum minus lokalem T04 ab der Schwelle, Rücknahme bei 1 K weniger. |
| 4 | 1429 G06 | Umgesetzt | 0/1 erlaubt geplante Desinfektion bei Gerät AUS. G05 bleibt Hauptfreigabe. Der Zeitplan bestimmt den Start. |
| 5 | 1463 H101 / H51 | Bereits korrekt, Cloud-Alias ergänzt | H101 lokal erhalten, H51 als Cloudcode. Der wirksame AT-Fühler fällt bei Fehler auf T04 zurück. |
| 6 | 1464 R80 / 1465 R81 | Umgesetzt | R80 signed /10 °C, 2 bis 60, Standard 60 °C. R81 0 bis 250 Minuten mit Standard 0 (deaktiviert). Symmetrische Qualifizierung bei ≥ R80 und ≤ R80 minus 3 K. Warmwasser bleibt möglich. |
| 7 | 1466 Z22 | Umgesetzt | Signed /10 °C, 20 bis 80, Standard 30 °C. Rohwert 0 verwendet 30 °C. Bei H25=2 in Heizmodus 1/3 wirkt die Schwelle auf die Zonenpumpen. Sperre unter Z22 und unter Referenz minus R04/Z19. Freigabe oberhalb Z22 + 10 K oder ab Referenz. |
| 8 | 1467 Low Z23 | Umgesetzt | Zonenpumpe 1 Automatik / manuell EIN / manuell AUS (0/1/2). Z01-Freigabe und Frost-/Durchfluss-/Werkstestprioritäten berücksichtigt. |
| 9 | 1467 High Z24 | Umgesetzt | Dasselbe für Zone 2. Der manuelle Zweig hat Vorrang vor regulären Mischerfehler- und Positionsgates. Cloud-Grenze für das High Byte offen. |
| 10 | 1476 P17 | Umgesetzt | 5–60 s für stabile Stellung des elektrischen Ventilausgangs vor dem SET-Pfad der Pumpe. Standard und Ersatz für 0 sind 5 s. Die Verdichterstopps beim Seitenwechsel gelten unabhängig. |
| 11 | 1481 Low P18 | Umgesetzt | 0 Dauerbetrieb im Zeitfenster, 1 Intervall mit P03 Laufzeit und P02 Pause. Gerät EIN und H40=1. |
| 12 | 1481 High Z25 | Umgesetzt | 0/1 unterdrückt bei effektivem AUS die qualifizierte Zonenanforderung. Manuelle Pumpen und normale Verdichterfreigabe folgen eigenen Gates. |
| 13 | 1486 Low A46 | Umgesetzt | RAM-Override der A34-Vorheizwartezeit, Bootwert 0. Automatisches Löschen beim Verdichterstart unbelegt. Die Kurbelgehäuseheizung arbeitet separat. |
| 14 | 1486 High A47 | Umgesetzt | Sperre gewöhnlicher WW-Tankheizerpfade einschließlich Desinfektionsbeitrag. Werkstest und Engineering-Ausgabe haben Sonderpfade. |
| 15 | 1491 R84 | Umgesetzt | 0/1 überspringt die Auswahl des Heizwasser-Sollwertzeitprogramms. Betriebszeiten, Heizkurve und unabhängige Sollwertkorrekturen gelten weiterhin. |
| 16 | 1492 Low H54 | Umgesetzt | Ausgangsstatus PE12/PE13/PD14 ODER bei 0, sonst PC4. HYD61 TX 1003 Bit 15. Die physische CN17-Zuordnung ist offen. |
| 17 | 1492 High R85 | Umgesetzt | High /10, Desktop-Bereich 0–10. Positiver Boost für Heizwasser, begrenzt über R10/R11. Z01=1–3 nutzt lokale S-Zonen, Z01=4–6 externes signed 8055 mit Gate 1430. Heizkurve, gültige AT und Firmware-Cache bestimmen die Aktualisierung. |
| 18 | 2150 | Bewusst RAW | Reservierter Statusslot ohne belegten Producer, nur lesbar und ohne Einheit. |
| 19 | 2169 T99 | Bewusst RAW | PID-Kern vorhanden, regulärer Export hier unbelegt. T30 und T31 stehen an 2071/2072 in Hz. |
| 20 | 2068 T55 | Bewusst RAW | HYD61:2045 bei H30=3. Sensor, Einheit und Skalierung offen. Ohne passende H30-Information meldet Desktop den Wert als nicht verfügbar. |
| 21 | 2178 DP4 | Umgesetzt | Temperatur des lokalen Taupunktsensors, signed /10 °C. |
| 22 | 2179 DP5 | Umgesetzt | Signed DIGI5 /10 % rF. WarmLink TEMP ist der Transporttyp. Feuchte außerhalb 0–100 % rF wird als ungültig markiert. |
| 23 | 2180 DP6 | Umgesetzt | Berechneter Taupunkt vor DP2, signed /10 °C. Firmware rechnet mit ganzzahligen Eingängen. Zu geringe Feuchte kann einen Nullwert erzeugen. |
| 24 | 2160 | Umgesetzt | Raumtemperatur Zone 1, signed /10 °C. Analoge S- oder T-Thermostatquelle nach Z01. Sensor-/Kommunikationsbits berücksichtigen. |
| 25 | 2161 | Umgesetzt | Mischwasser-Isttemperatur Zone 2, signed /10 °C. Erfassung auch bei deaktivierter Zone möglich. Je nach Konfiguration lokaler oder HYD61-Fühler. |
| 26 | 2162 | Umgesetzt | Raumtemperatur Zone 2, signed /10 °C. Z01-, Sensor- und Kommunikationsabhängigkeit wie bei Zone 1 mit eigenen Bits. |
| 27 | 2163 | Umgesetzt | Modellierte Mischerposition 0–100 in ganzen Prozentpunkten. Laufzeitmodell mit Referenzfahrt. Mechanische Stellung und OEM-Anzeigerichtung können abweichen. |
| 28 | 2018 | Umgesetzt | Vollständiges Ausgangsbitfeld. Bit 0 O25, Bits 8/9 Zonenpumpen, Bit 10 O26, Bits 1/2 HYD61:2003 RX in der belegten Bitreihenfolge 15/14. |
| 29 | 2019 | Umgesetzt | Bit 1 reserviert, Bit 3 unbelegt, Bit 5 H40-Ausgang, Bit 11 Kurbelgehäuseheizung, Bits 13–15 Unit05 RX. Lokale ODR-Bits zeigen den Software-Ausgangszustand. |
| 30 | 2034 | Umgesetzt | Bits 10/11 inverse interne Zonenflags, Bits 12/13 logische SG-Zustände, Bit 14 HYD61/S11-Kandidat. Bits 7/8/15 unbelegt. S06 teilt lokal den ADC-Pfad mit H101. |

ERR04/2088 ergänzt Bit 5 (0x0020) für den DP3-Differenzstopp und Bit 6
(0x0040) für den Taupunktsensorfehler. Die bestehenden ERR02/2086-Definitionen
Bit 10 bis 15 (P105, P106, P107, E08g, E08h und E122) stimmen mit dem
Zonenaudit überein. Zugehörige Korrekturen betreffen H25, P02/P03, H40,
Z07–Z15, C13–C15 und T30/T31. Z08 verwendet 0 für Automatik und
1–100 für den manuellen Stellwert. C14 bleibt der I-Divisor, mit
Schreibuntergrenze 1. Für D17 und D18 zeigt Desktop die deutschen Texte
„Verdampfertemperatur für das Abtauende“ und „Verteilertemperatur für das
Abtauende“. [#213](https://github.com/dosordie/FoxAir_Control/issues/213)

## Cloud, Decoder und Schreibzugriff

- Lokal bleibt H37 auf 1046. WarmLink meldet dort H99. Die abweichende Cloud-Zuordnung H37 auf 1048 bleibt ohne Projektion oder Schreibfreigabe. SG04 behält Medium PV. A35 behält 0,5 °C Schrittweite. T09/2058 und T46/2130 bleiben lokal signed DIGI5 /10, mit Celsius in der Cloud.
- Für bestätigte Byte- und Einzelbitcodes kennt der Desktop-Resolver die Feldposition. Ein einzelner Cloud-Skalar wird separat angezeigt. Die bestehenden Cloud-Wortcodes für 2019 und 2034 behalten ihre getrennten Decoder. Die iOS-3.0.8-Sammelcodes `O25~O27` und `S01~S11` bleiben offene Zuordnungen. P17 bezeichnet im Parameterkatalog 1476 und im Android-Fehlerkatalog einen Sensorfehler.
- Der Desktop schreibt Bytefelder über direktes Standard-Modbus. Vor dem Schreibauftrag muss ein aktuelles Antwortwort desselben Teilnehmers vorliegen. Der Maskenschritt erhält das Nachbarbyte einschließlich ungewöhnlicher Altdaten. Registerdialog und Schreibpfad prüfen ENUM bzw. Grenzen. Ganze gepackte Wörter und Statuswerte werden in den normalen Schreibpfaden abgelehnt. Neue Cloud-Schreibfreigaben wurden nicht vergeben.
- Diagnosen berücksichtigen Konfiguration, Sensorfehler und Feuchte, soweit diese Informationen aus derselben Quelle verfügbar sind. Die lokale Haupttabelle gleicht diesen Kontext mit Werten desselben Teilnehmers in einem Zeitfenster von 120 Sekunden ab. Bei DP4–DP6 und 2160–2162 wird ein mehrdeutiger Nullwert als nicht verfügbar bezeichnet. Die Rohspalte bleibt für die Diagnose erhalten. H30=3 allein beweist keine frische HYD61-Antwort. Der CSV-Logger lässt den nicht als Messwert bestätigten T55-Kanal leer.
- `cloud/mapping_audit.py` prüft aktuelle Resolver-Ziele und kann explizite Metadaten je Adresse/Code mit dem Desktop-Katalog vergleichen. Grenzen, Einheit, ENUM-Schlüssel und ausdrücklich angegebene Bitpositionen werden getrennt bewertet. WarmLink liefert Engineering-Werte. Lokale Signedness und Skalierung folgen aus der Firmware bzw. bestätigten Modbus-Definitionen. Der statische Abgleich der 561 Abfragecodes ergibt 338 bestätigte Wortcode-Zuordnungen, 45 aus dem Timer-Schema abgeleitete Zuordnungen und 34 bestätigte Feldcodes. Die Prüfungen melden keine inkonsistenten Resolver-Ziele, Einheiten oder belegten Bereichskonflikte.

## Offene Punkte und Phase 2

- Das ursprüngliche HAR und die fünf vollständigen dekodierten Antworten mit 166 eindeutigen Paaren waren im verfügbaren Quellmaterial nicht enthalten. Geprüft wurden die in #212 veröffentlichten Adress- und Feldbefunde, die verlinkten RE-Nachaudits und die vorhandenen Desktop-Kataloge. Der vollständige Abgleich aller originalen ENUM-Listen, `bitaryList`-Einträge, Einheiten und pro Gerät gelieferten Grenzen bleibt offen. [#212](https://github.com/dosordie/FoxAir_Control/issues/212)
- Bei HYD61 offen sind die Reihenfolge der OEM-Namen O27/O28, die genaue Funktion des S11-Kandidaten, T55 als physische Messgröße und die Beobachtbarkeit alter Moduldaten. Offen bleiben außerdem die physische CN17-/DIN2-Zuordnung, Taupunktsensor-Bestückung, Zonen-/Mischerhardware sowie der Aliaswortlaut einzelner Cloud-Pumpenfelder ohne Originalmetadaten.
- Für Phase 2 den führenden Desktop-Katalog und die D17/D18-Texte in Register Browser und FoxAir Control Web übernehmen. Dort gepackte Felder, Rohwerte, Einheiten, Masken und Verfügbarkeitsanzeigen gegen die jeweilige UI prüfen. Die Veröffentlichung über den FAQ-Workflow erfolgt auf `main` nach gesonderter Abnahme.

## Betroffene Desktop-Pfade

| Bereich | Dateien |
| --- | --- |
| Registerdefinitionen und Hilfetexte | `data/foxair_phnix_registers.json`, `data/foxair_phnix_knowledge.json` |
| Lokale Anzeige, Schreibpfad und CSV | `core/foxair_phnix_core.py`, `foxair_phnix_control.py`, `dialogs/parameter_settings_dialog.py`, `core/csv_register_logger.py`, `core/csv_logger_controller.py` |
| WarmLink-Mapping und Desktop-Cloud-Anzeige | `cloud/register_resolver.py`, `cloud/warmlink_codes.py`, `cloud/metadata.py`, `cloud/mapping_audit.py`, `cloud/warmlink_value_translator.py`, `dialogs/cloud_dialog.py`, `dialogs/cloud_table_helpers.py` |
| SG-Cloud-Snapshot | `dialogs/sg_ready_editor_dialog.py` behält die Vollständigkeitsanzeige, wenn Live-Statusmeldungen eintreffen |
| Verifikation | `tests/test_warmlink_v35_register_audit.py` und vorhandene Register-, Cloud- und Transporttests |

## Desktop-Nachtrag zu Anzeige und Bedienung

- 2019 trägt wieder die Bezeichnung „Lastausgänge“. O04 ist der historische Anzeigename für Bit 3. Der untersuchte V3.5-Export belegt für dieses Bit keinen aktiven Ausgang. 2034 Bit 3 bleibt S04.
- Die Kennungen R200–R202 und R204–R207 dienen der lokalen Anzeige im Parameterblock R. Sie gehören zu 1212–1214 (Einlass, Auslass, Warmwasser), 1235 (Kennlinienoffset) und 1353–1355 (beide Räume und lokaler Außenfühler).
- Die Zirkulationstabs lesen und schreiben drei Zeitfenster über den Benutzer-Modbus oder Warmlink RAW. Register 1332 enthält zwei Tagesbytes. Der Editor bewahrt bei 1333 das obere Byte. Die Zuordnung der RTC-Tagesnummern zu Kalendernamen bleibt offen.
- Durchfluss-Offset 1022 liegt im Pumpenblock unter der lokalen Kennung P200. MAIN 1430 bleibt über seine Registeradresse dokumentiert, ohne Eintrag in der Parameterliste. Bei 1492 zeigt die Parameterliste die belegten Bytefeld-Codes H54 und R85. Die Anzeigenamen von 2137 und 2138 sind gekürzt.

### AT-Kurve der Zone 2

Der Desktop verwendet für beide Zonen denselben Diagrammaufbau mit sieben
vertikal verschiebbaren Stützpunkten. Über Standard- und LTE-Modbus können der
Modus sowie die lineare oder die 7-Punkt-Kurve nach dem Einlesen bearbeitet und
geschrieben werden. WarmLink Cloud liefert die verfügbaren Werte für die
Vorschau. Modus, Schreibwerte und lokales Readback laufen über MAIN.

| AT °C | MAIN | WarmLink-Wert für die Vorschau |
| ---: | ---: | --- |
| −20 | 1381 | `CP2-1` |
| −10 | 1382 | `CP2-2` |
| −5 | 1383 | `CP2-3` |
| 0 | 1079 | `Zone 2 Curve Offset` |
| +5 | 1384 | `CP2-5` |
| +10 | 1385 | `CP2-6` |
| +20 | 1386 | `CP2-7` |

V3.5 übernimmt 1381–1386 über `0x0806AC32`–`0x0806AC76`. Der Zone-2-Getter
`0x080898F8` setzt 1079 zwischen den dritten und vierten Wert und ruft dieselbe
Interpolation wie Zone 1 ab `0x08089670` auf. Zieltemperaturen haben signed
0,1 °C pro Schritt. Bei Z17 = 0 gilt der feste Sollwert 1076, bei 1 wird die
lineare Steigung 1078 verwendet, bei 2 die sieben Stützpunkte. Der berechnete
Mischwassersollwert 2165 ist die Laufzeitmarkierung im Diagramm. Die Vorschau
wendet die Grenzen R10 (1164) und Z15 (1135) an.
