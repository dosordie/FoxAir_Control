# Umwälzpumpe am Mainboard umklemmen

Bei der hier gezeigten FoxAir GL‑9‑1 liegt die PWM-Steuerleitung der Hauptumwälzpumpe ab Werk auf **GND/Masse**. Dadurch läuft die Pumpe praktisch mit **100 %** und kann vom Mainboard nicht in der Drehzahl geregelt werden.

Für eine regelbare Umwälzpumpe muss diese Steuerleitung auf den vorgesehenen PWM-Ausgang des Mainboards umgeklemmt werden.

## Was muss umgeklemmt werden?

Bei der bebilderten GL‑9‑1 ist der **braune Draht** die PWM-Steuerleitung. Im Schaltplan trägt diese Leitung die Referenznummer **29**. Nur diese eindeutig zugeordnete Leitung wechselt von **GND** auf **P1-DO**. Der blaue Masseleiter bleibt auf **GND**. [GL‑9‑1-Schaltplan und Mainboard](schaltplan-und-komponenten.md) · [Praxisbericht zur braunen Ader im Photovoltaikforum](https://www.photovoltaikforum.com/thread/242531-foxair-w%C3%A4rmepumpen-erfahrungen-meinungen-tipps/?pageNo=13#post4387201)

### Braune und nummerierte graue Adern { #graue-oder-nummerierte-adern }

Neben der Ausführung mit brauner PWM-Ader gibt es Geräte mit grauen Leitungen und aufgedruckten Nummern. Bei Ausführungen mit grauen Leitungen können ab Werk zwei davon auf Masse liegen. Vor dem Umklemmen muss eine Elektrofachkraft die PWM-Steuerleitung anhand des Plans zum konkreten Gerät und der Belegung am Pumpenstecker eindeutig identifizieren. Die Lage in der Klemmenreihe, die Farbe oder die Nummer allein reichen dafür nicht aus. [Diskussion zur GL‑9 mit grauen Leitungen](https://www.photovoltaikforum.com/thread/242531-foxair-w%C3%A4rmepumpen-erfahrungen-meinungen-tipps/?postID=4904323#post4904323)

| Ader | Gerät und Befund |
| --- | --- |
| **Braun, ohne Nummernaufdruck** | Bei der abgebildeten **GL‑9‑1** reagierte die Pumpe nach dem Umklemmen auf P1-DO auf die Drehzahlvorgabe. [Praxisbericht](https://www.photovoltaikforum.com/thread/242531-foxair-w%C3%A4rmepumpen-erfahrungen-meinungen-tipps/?postID=4387201#post4387201) |
| **Grau, Aufdruck 31** | Bei einer **BL‑8‑1** mit grauen Adern reagierte die Pumpe nach dem Umklemmen auf P1-DO auf manuelle Änderungen von P10. [Modell und Adernummer](https://www.photovoltaikforum.com/thread/242531-foxair-w%C3%A4rmepumpen-erfahrungen-meinungen-tipps/?postID=4960302#post4960302) · [Bestätigung des P10-Tests](https://www.photovoltaikforum.com/thread/242531-foxair-w%C3%A4rmepumpen-erfahrungen-meinungen-tipps/?postID=4960735#post4960735) |
| **30** | Bei einem weiteren Gerät wurde die Nummer 30 gemeldet. Die genaue Geräteausführung und ein Funktionstest der Zuordnung bleiben im Beitrag offen. [Beobachtung aus dem Forum](https://www.photovoltaikforum.com/thread/242531-foxair-w%C3%A4rmepumpen-erfahrungen-meinungen-tipps/?postID=4960427#post4960427) |

Das Foto zeigt die braune PWM-Ader der GL‑9‑1 nach dem Umklemmen.

![PWM-Anschluss der Umwälzpumpe](../images/UP_PWM_umklemmen.jpg)

[Bild in voller Größe öffnen](../images/UP_PWM_umklemmen.jpg)

## Zugang zum Mainboard

Um an die Anschlüsse zu kommen:

1. Wärmepumpe **vollständig spannungsfrei schalten**.
2. Den **oberen Deckel der Wärmepumpe** abnehmen.
3. Darunter die **Abdeckung des Elektronikgehäuses** öffnen.
4. Erst danach am Mainboard umklemmen.

> **Achtung – hohe Spannung:** Im Elektronikbereich der Wärmepumpe befinden sich netzspannungsführende Teile. Vor dem Öffnen unbedingt die Stromversorgung abschalten, gegen Wiedereinschalten sichern und Spannungsfreiheit prüfen. Nicht unter Spannung arbeiten.

## Nach dem Umklemmen

Nach dem Umklemmen kann die Pumpendrehzahl vom Mainboard vorgegeben werden.

Je nach Firmware:

- **V1.2 / V1.3:** feste Drehzahlvorgabe über **P10**
- **ab V3.3:** automatische Pumpenregelung möglich; dafür **P10 = 0 %**

Zusätzlich muss **H31** passend zum verwendeten Pumpentyp eingestellt sein.

Mehr dazu:

- [Automatische Regelung der Umwälzpumpe](automatische_up_regelung.md)
- [Relaisausgänge RO01–RO15 am Mainboard](relais_ausgaenge.md)


[FoxAir Wärmepumpen – Erfahrungen, Meinungen & Tipps](https://www.photovoltaikforum.com/thread/242531-foxair-w%C3%A4rmepumpen-erfahrungen-meinungen-tipps/?pageNo=13)

> Änderungen an der Verdrahtung erfolgen auf eigenes Risiko. Wer die Anschlüsse nicht eindeutig identifizieren kann, sollte die Arbeiten von einer Elektrofachkraft durchführen lassen.
