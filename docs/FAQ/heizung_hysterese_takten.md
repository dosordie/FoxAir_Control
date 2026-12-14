# Warum taktet die FoxAir? – Heizungs-Hysterese R04/R05

Wenn die FoxAir ihre Solltemperatur erreicht, reduziert sie zunächst die Kompressorleistung. Erzeugt der Verdichter selbst bei seiner niedrigsten möglichen Leistung noch mehr Wärme, als das Haus gerade benötigt, steigt die Wassertemperatur weiter an und der Verdichter kann abschalten.

Sobald wieder Wärme benötigt wird, startet er erneut. Dieses Ein- und Ausschalten nennt man **Takten**.

## Was bedeuten R04 und R05?

Die FoxAir verwendet zwei getrennte Temperaturdifferenzen:

| Einstellung | Bedeutung |
| --- | --- |
| **R04 / Register 1160 – Heizung Einschaltdifferenz** | Wiedereinschaltdifferenz unterhalb der maßgeblichen Bezugstemperatur |
| **R05 / Register 1161 – Heizung Ausschaltdifferenz** | Ausschaltdifferenz oberhalb des wirksamen Heizsollwerts |

R04 und R05 sind Temperaturdifferenzen, keine Zeitangaben. Eine Differenz von 1 Kelvin (K) entspricht einer Temperaturänderung von 1 °C.

## Wann schaltet die Wärmepumpe ab?

Beispielsweise sind folgende Werte eingestellt:

- Heizsollwert: 38 °C (auch der wirksame Regelsollwert beträgt in diesem Beispiel 38 °C)
- R04: 2 K
- R05: 1 K
- H25: Vorlauftemperatur

Bei 39 °C Vorlauftemperatur (38 °C + 1 K) entsteht die Abschaltanforderung. Bleibt diese ausreichend lange bestehen und sind die weiteren Bedingungen erfüllt, beendet der Verdichter den Heiztakt.

Die Wärmepumpe bleibt dabei eingeschaltet. Lediglich der Verdichter macht eine Taktpause.

## Warum startet die Wärmepumpe später als erwartet?

Bei Vorlaufregelung (H25 = 0, normale Regelung mit T02) besitzt die FoxAir eine Besonderheit, die man anhand der Einstellparameter nicht unmittelbar erkennen kann.

Beim Erreichen der Abschalttemperatur merkt sich die Wärmepumpe zusätzlich die Rücklauftemperatur. Für den nächsten Heiztakt verwendet sie diese gespeicherte Temperatur als neuen Bezugspunkt für R04.

**Ein Beispiel:**

| Temperatur bzw. Einstellung | Wert |
| --- | ---: |
| Heizsollwert | 38 °C |
| R04 | 2 K |
| R05 | 1 K |
| Vorlauf beim Erreichen der Abschaltschwelle | 39 °C |
| Gespeicherter Rücklauf | 35 °C |

Eigentlich würde man erwarten, dass die Wärmepumpe bei 38 − 2 = **36 °C** wieder startet.

Tatsächlich wartet sie jedoch auf 35 − 2 = **33 °C**.

Erst wenn der **aktuelle Vorlauf** diese Temperatur erreicht oder unterschreitet, entsteht unter diesen Bedingungen wieder regulärer Heizbedarf. Weitere Freigaben können den tatsächlichen Start verzögern.

**R04 wird also weiterhin berücksichtigt. Es ändert sich lediglich die Bezugstemperatur, von der R04 abgezogen wird.**

Genau genommen wird die Rücklauftemperatur mehrfach gespeichert, solange die obere Abschaltschwelle erreicht oder überschritten ist. Entscheidend ist daher der zuletzt gespeicherte Rücklaufwert und nicht unbedingt die Temperatur beim tatsächlichen Stillstand des Verdichters.

## Welchen Einfluss hat die Spreizung?

Als Spreizung bezeichnet man den Temperaturunterschied zwischen Vorlauf und Rücklauf.

Je größer die Spreizung beim Erreichen der Abschalttemperatur ist, desto niedriger kann die Temperatur sein, bei der die Wärmepumpe wieder Heizbedarf erkennt.

Für unser Beispiel mit 38 °C wirksamem Sollwert, R04 = 2 K und R05 = 1 K ergibt sich, wenn die letzte Speicherung bei 39 °C Vorlauf erfolgt:

| Spreizung bei 39 °C Vorlauf | Gespeicherter Rücklauf | Wiedereinschaltschwelle |
| ---: | ---: | ---: |
| 1 K | 38 °C | 36 °C |
| 2 K | 37 °C | 35 °C |
| 3 K | 36 °C | 34 °C |
| 4 K | 35 °C | 33 °C |
| 5 K | 34 °C | 32 °C |

Es gibt also keine allgemeine, fest eingestellte Wiedereinschalthysterese von beispielsweise 5 K.

Die tatsächliche Wiedereinschaltschwelle hängt auch von den Temperaturen beim vorherigen Heiztakt ab. Bei einer Spreizung unterhalb von R05 kann sie sogar höher liegen als die normale Schwelle „Soll − R04“.

## Warum fällt dieses Verhalten nicht bei jeder Anlage auf?

Jede Heizungsanlage verhält sich etwas anders. Wasservolumen, Durchfluss, Heizflächen und Wärmeabnahme beeinflussen, wie schnell die Temperatur während einer Taktpause sinkt.

Bei einer Fußbodenheizung oder einem großen Pufferspeicher kann es beispielsweise länger dauern, bis die niedrigere Wiedereinschaltschwelle erreicht wird.

Bei geringer Spreizung oder schnellerer Abkühlung kann die Besonderheit dagegen kaum auffallen.

Auch regelmäßige Warmwasserbereitung oder veränderliche Heizsollwerte können dazu führen, dass der Effekt weniger deutlich sichtbar wird.

## Wann bezieht sich R04 wieder auf den Heizsollwert?

Unter bestimmten Bedingungen verwirft die Wärmepumpe die gespeicherte Rücklaufreferenz.

Das geschieht unter anderem:

- bei einer Änderung des berechneten Heizsollwerts um mehr als 1 K (ab 1,1 K) gegenüber dem zuletzt gemerkten Sollwert,
- bei der Umschaltung zwischen Heizen und Warmwasser,
- beim Wechsel zwischen Heizen und Kühlen,
- bei einer Änderung von H25,
- beim regulären Ausschalten oder Neustart der Wärmepumpe.

Anschließend wird zunächst wieder der wirksame Heizsollwert als Bezugspunkt verwendet. Nach dem nächsten temperaturbedingten Stopp kann erneut eine Rücklaufreferenz gespeichert werden. Zusätzliche Startanforderungen, beispielsweise nach einem Neustart, können die normale Schwelle übersteuern.

Eine normale Taktpause allein setzt die gespeicherte Referenz dagegen nicht zurück. Auch ein erneuter Verdichterstart löscht sie nicht.

## Gilt das auch bei Rücklauf- oder Pufferregelung?

Die beschriebene rücklaufbezogene Wiedereinschaltung betrifft die normale Vorlaufregelung mit H25 = 0.

| H25 | Regeltemperatur | Bezugspunkt für R04 |
| ---: | --- | --- |
| 0 – Vorlauf | Aktueller Vorlauf | Wirksamer Heizsollwert oder gespeicherter Rücklauf |
| 1 – Raum | Raumtemperatur und zusätzliche Wasserbedingungen | Separate Raum-/Wasserregelung |
| 2 – Puffer | Aktuelle Puffertemperatur | Wirksamer Heizsollwert |
| 3 – Rücklauf | Aktueller Rücklauf | Wirksamer Heizsollwert |

H25 sollte nicht allein deshalb verändert werden, um eine kürzere Taktpause zu erreichen. Damit verändert man die grundsätzliche Temperaturregelung der Wärmepumpe. Bei bestimmten Hydraulikmodulen (H30 = 1) wird auch bei H25 = 0 ein anderer Vorlauffühler verwendet.

## Warum startet oder stoppt der Verdichter nicht sofort?

Auch wenn eine Temperaturschwelle erreicht wurde, muss der Verdichter nicht unmittelbar starten oder abschalten.

Die Firmware besitzt zusätzliche zeitliche Bedingungen:

| Funktion | Ungefähre Dauer |
| --- | ---: |
| Prüfung einer dauerhaft bestehenden Ein- oder Ausschaltanforderung | 11–12 Sekunden |
| Mindestlaufzeit bei normaler Temperaturabschaltung | 2 Minuten |
| Mindeststillstandszeit vor einem erneuten Start | 3 Minuten |
| Erforderlicher Pumpenvorlauf | 60 Sekunden |

Diese Zeiten können teilweise parallel ablaufen und werden nicht einfach addiert. Läuft die Umwälzpumpe bereits, kann die entsprechende Bedingung beispielsweise schon erfüllt sein. Eine kurze Temperaturspitze muss deshalb noch keinen Stopp auslösen.

Zusätzliche Schutzfunktionen, Abtauung oder Warmwasserbereitung können das Verhalten ebenfalls beeinflussen. Die Mindestlaufzeit gilt nicht pauschal für Schutz- oder Fehlerabschaltungen.

Die Zeitangaben stammen aus der Firmwareanalyse von V3.5 und sind noch nicht vollständig durch gezielte Live-Messungen bestätigt.

## Was kann ich bei häufigem Takten oder zu langen Taktpausen prüfen?

Beobachte möglichst mehrere vollständige Heiztakte:

1. Welcher Heizsollwert ist tatsächlich wirksam?
2. Welche Regeltemperatur ist mit H25 ausgewählt?
3. Welche Werte sind für R04 und R05 eingestellt?
4. Wie hoch sind Vorlauf und Rücklauf beim Erreichen der Abschalttemperatur?
5. Bei welcher Temperatur startet der Verdichter wieder?
6. Läuft die Umwälzpumpe während der Taktpause dauerhaft oder nur in Intervallen?
7. Hat während der Pause eine Warmwasserbereitung oder Sollwertänderung stattgefunden?

Eine kleinere Einschaltdifferenz R04 kann einen früheren Wiederanlauf ermöglichen. Auch eine geringere tatsächliche Spreizung kann die Wiedereinschaltschwelle beeinflussen. Eine Änderung der Pumpen-Zielspreizung P11 verändert jedoch nicht unmittelbar die bereits gespeicherte Rücklaufreferenz.

Ein separater Parameter zur dauerhaften Deaktivierung der gespeicherten Rücklaufreferenz bei Vorlaufregelung ist bislang nicht bekannt.

### Tipp für FoxAir Control und Modbus

Der [wirksame Regelsollwert (Register 2013)](register-browser.md?r=2013) und der [berechnete Heizwassersollwert (Register 2017)](register-browser.md?r=2017) können im normalen Heizbetrieb unterschiedlich sein. Die Schaltschwellen richten sich nach 2013. Eine ausreichend große Änderung von 2017 kann die gespeicherte Rücklaufreferenz zurücksetzen. Vorlauf (2046), Rücklauf (2045) und Verdichterfrequenz (2072) helfen, den Temperaturverlauf nachzuvollziehen.

Im Registerbrowser findest du auch [R04 – Heizung Einschaltdifferenz](register-browser.md?r=1160), [R05 – Heizung Ausschaltdifferenz](register-browser.md?r=1161) und [H25 – Auswahl der Regeltemperatur](register-browser.md?r=1035).

Die intern gespeicherte Rücklaufreferenz lässt sich bislang nicht direkt über ein bekanntes Modbus-Register auslesen.

Mehr zur laufenden Leistungsregelung: [Auslauftemperatur und Kompressorfrequenz](auslauftemperatur_kompressorfrequenz.md). Weitere Hinweise zum Heizsollwert: [Heizungsregelung und Heizkurve](regelung_heizkurve.md).

Die beschriebene Regelungslogik ist in der Firmware nachgewiesen. Vergleichende Messungen an unterschiedlichen Heizungsanlagen stehen noch aus.
