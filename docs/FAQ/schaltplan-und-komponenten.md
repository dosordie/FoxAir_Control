# FoxAir GreenLine – Schaltpläne, Bauteile und Anschlüsse

Die Explosionszeichnung zeigt, wo die Bauteile sitzen. Die Schaltpläne zeigen, an welchen Steckern und Klemmen sie angeschlossen sind. Die Bauteilpositionen und Anschlussbeispiele auf dieser Seite beziehen sich auf die einphasige **FoxAir GL‑9‑1**.

## Welcher Schaltplan passt zu meinem Gerät?

Das Typenschild nennt die genaue Modellbezeichnung. Im GreenLine-Handbuch sind **GL‑9‑1** und **GL‑15‑1** einphasig, **GL‑15‑3** und **GL‑22‑3** dreiphasig. Für die tatsächliche Verdrahtung gilt der modell- und revisionsspezifische Plan am Gerät oder im Herstellerhandbuch. [FoxAir-Installationshandbuch, Abschnitte 8 und 9](https://www.kontaktuj.pl/file/12523/_.pdf#page=20)

- [Schaltplan GL‑9‑1, einphasig · PNG](assets/schaltplan/foxair-gl9-schaltplan-1-phasig-de.png)
- [Schaltplan GreenLine, dreiphasige Ausführung · PNG](assets/schaltplan/foxair-greenline-schaltplan-3-phasig-de.png)
- [Mainboard PC4003 mit Klemmenbezeichnungen · PNG](assets/schaltplan/foxair-gl9-mainboard-pc4003-de.png)
- [Explosionszeichnung der GL‑9‑1 · PNG](assets/schaltplan/foxair-gl9-explosionszeichnung-de.png)

> Arbeiten an elektrischen Anschlüssen und im geöffneten Elektrofach gehören in die Hände einer Elektrofachkraft. Sie schaltet das Gerät vor der Arbeit spannungsfrei. [FoxAir-Installationshandbuch, Sicherheitshinweise](https://www.kontaktuj.pl/file/12523/_.pdf#page=4)

## Wo sitzt der Durchflussschalter?

Der Durchflussschalter sitzt im wasserführenden Teil des Außengeräts. In der Explosionszeichnung findest du ihn **rechts oben unter Position 3**. Die Positionsnummer zeigt auf das kleine Bauteil zwischen der Drosselspule (Pos. 2) und dem Anschlussstück für den Wasseraustritt (Pos. 4). So kannst du ihn in der Zeichnung der Teilenummer **20000-360005** zuordnen. [Explosionszeichnung](assets/schaltplan/foxair-gl9-explosionszeichnung-de.png)

![Explosionszeichnung der GL-9-1 mit Durchflussschalter an Position 3](assets/schaltplan/foxair-gl9-explosionszeichnung-de.png)

Im einphasigen Schaltplan steht **FS** für den Durchflussschalter. Der Kontakt ist an **AI/DI 14** und dem zugehörigen **GND** des PC4003-G eingezeichnet. Der Schalter meldet einen Schaltzustand. Der am Display angezeigte Durchfluss in m³/h stammt bei vielen GL9-Pumpenkonfigurationen aus der PWM-Rückmeldung und der hinterlegten Pumpenkennlinie. [Schaltplan GL‑9‑1](assets/schaltplan/foxair-gl9-schaltplan-1-phasig-de.png) · [Wie die FoxAir den Durchfluss berechnet](pwm_durchflusskennlinien.md)

Bei **E032** stehen der mechanische Durchflussschalter und der tatsächliche Wasserfluss im Vordergrund. **E035** betrifft den berechneten Durchfluss, **E030** den Durchfluss beim Abtauen. [Fehlermeldungen und Durchflussfehler](fehlermeldungen.md#die-durchflussfehler-im-detail)

## Welche Bauteile zeigt die Explosionszeichnung?

Die Positionsnummern beziehen sich auf die Explosionszeichnung oben. Die Tabelle enthält die für diese FAQ relevanten Teile mit ihren Teilenummern.

| Pos. | Bauteil | Teilenummer |
| --- | --- | --- |
| 3 | Durchflussschalter | 20000-360005 |
| 4 | Anschlussstück für den Wasseraustritt | 81500471 |
| 5 | Anschlussstück für den Wassereintritt | 81500469 |
| 6 | Wasserpumpe | 80400092 |
| 9 | Vierwegeventil | 20000-140485 |
| 14 | Elektronisches Expansionsventil (EEV) | 20000-140573 |
| 20 | Plattenwärmetauscher | 80601397 |
| 23 | Verdichter | 80100175 |
| 40 | Lamellenwärmetauscher | 80601206 |
| 44 | Elektrokasten | 80713463 |
| 45 | Hauptplatine | 82300314 |
| 46 | Schaltnetzteilmodul | 82600018 |
| 47 | Modul zur Ventilatordrehzahlregelung | 82300485 |
| 48 | Verdichter-Ansteuerplatine | 82300381 |
| 50 | Relais | 20000-360297 |
| 54 | Sicherung | 83100033 |
| 56 | DTU | 82300225 |

## Wo ist der Modbus-Anschluss am Mainboard?

In der Platinenzeichnung liegt der Anschlussblock **JP5 unten rechts**. Das mittlere RS‑485-Paar ist mit **485_A2** und **485_B2** beschriftet. Der einphasige Schaltplan führt dieses Paar zum Benutzer-Klemmfeld des Außengeräts. Dort findest du es auf **Klemme 13 (A2)** und **Klemme 14 (B2)**. Für den externen Benutzer-Modbus ist dieses Klemmenpaar vorgesehen. Display und WarmLink-DTU haben eigene Busverbindungen. [Mainboard-Zeichnung](assets/schaltplan/foxair-gl9-mainboard-pc4003-de.png) · [Schaltplan GL‑9‑1](assets/schaltplan/foxair-gl9-schaltplan-1-phasig-de.png) · [Modbus-Anschluss am Klemmfeld](modbus.md)

![PC4003-Mainboard mit Anschlussblock JP5 unten rechts](assets/schaltplan/foxair-gl9-mainboard-pc4003-de.png)

## Welches Relais macht was?

Im Schaltplan stehen **RO04**, **RO05** usw. an der Hauptplatine. Kennzeichnungen wie **K4** oder **K5** findest du in den zugehörigen Strompfaden. Manche Ausgänge werden erst mit der passenden Anlagenkonfiguration genutzt. Die vollständige Liste enthält auch die Rückmeldung in FoxAir Control. [Relaisausgänge und Modbus-Rückmeldung](relais_ausgaenge.md)

| Ausgang am Mainboard | Funktion im Plan bzw. in der GL9-Konfiguration |
| --- | --- |
| RO04 / K4 | Interne Hauptumwälzpumpe |
| RO05 / K5 | Externer Pumpenausgang, im Plan als Warmwasserpumpe bezeichnet. Welche Funktion er übernimmt, hängt von H40 ab. |
| RO06 | Vierwegeventil des Kältekreises, das unter anderem beim Abtauen umschaltet |
| RO07 / RO08 | Ansteuerung für Stufe 1 und 2 einer externen Elektro-Zusatzheizung |
| RO09 / K9 | Dreiwege-Umschaltventil zwischen Heizbetrieb und Warmwasserbereitung |
| RO10 / CH | Kurbelgehäuseheizung des Verdichters |
| RO11 / K11 | Kondensatwannenheizung |
| RO13 | Ansteuerung für den Elektroheizer im Warmwasserspeicher |

**H40** legt die Funktion des Pumpenausgangs **K5** fest. Je nach Einstellung arbeitet er als Ausgang für die Warmwasserpumpe, für die Warmwasser-Zirkulationspumpe oder als Ausschaltsignal beim Abtauen. [Relaisausgänge](relais_ausgaenge.md)

## Was bedeuten die wichtigsten Fühlerkürzel?

| Kürzel im Plan | Bedeutung |
| --- | --- |
| IT / OT | Fühler am Wassereintritt (Rücklauf) / Wasseraustritt (Vorlauf) |
| CT | Verdampferfühler am luftseitigen Lamellenwärmetauscher |
| AFT | Frostschutzfühler |
| ET / SUT | Heißgas- / Sauggastemperaturfühler |
| AT | Außentemperaturfühler |
| BT / TT | Pufferspeicherfühler / Speichertemperaturfühler |

[Schaltplan mit deutscher Legende](assets/schaltplan/foxair-gl9-schaltplan-1-phasig-de.png) · [Speicherfühler für Warmwasser und Puffer](speicherfuehler.md) · [Abtauen und Frostschutz](abtauen_frostschutz.md)
