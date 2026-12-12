# Automatische Regelung der Umwälzpumpe

Ab Mainboard-Firmware **V3.3** kann die FoxAir die Drehzahl der Hauptumwälzpumpe (UP) automatisch anpassen.

Ziel ist, die Pumpe nicht dauerhaft mit unnötig hoher Drehzahl laufen zu lassen.

**P10 = 0 bedeutet aber nicht, dass die Pumpe sofort herunterregelt.** Die Wärmepumpe muss zunächst mehrere Bedingungen erfüllen. In bestimmten Situationen sind 100 % Pumpenleistung ausdrücklich vorgesehen.

## Voraussetzungen

- passende Mainboard-Firmware, mindestens V3.3
- Umwälzpumpe muss am vorgesehenen PWM-Ausgang **P1-DO** angeschlossen sein
- **H31 – Pump Type** muss zum eingebauten Pumpentyp passen (bei vielen GL9: Shimge APM25 9-130)
- **P10 – Speed of Circulation Pump** muss auf **0 %** stehen
- **A40 – Nenn-Wasserdurchfluss** muss passend eingestellt und größer als 0 sein

Ein fester Wert bei **P10 größer 0** deaktiviert die automatische Drehzahlregelung. Die automatische Anhebung auf 100 % beim Abtauen gilt dann nicht: Die Pumpe behält im normalen Pumpenbetrieb ihre feste Vorgabe. Das gilt auch für die weiter unten beschriebenen 100-%-Anforderungen der Pumpenautomatik. Bei fester Drehzahl muss deshalb auch beim Abtauen ausreichend Wasserdurchfluss gewährleistet sein. Die feste Vorgabe bedeutet nicht, dass die Pumpe unabhängig vom Betriebszustand immer eingeschaltet bleibt.

## Wann beginnt die Regelung?

Nach dem Kompressorstart läuft die Pumpe zunächst mit **100 %**. Bevor die Automatik die Drehzahl reduzieren darf, muss der erkannte Wasserdurchfluss etwa **10 Minuten lang mindestens 120 % von A40** erreichen. Auch die übrigen Freigabebedingungen müssen erfüllt sein.

Danach verwendet die Regelung eine Mindestdurchflussgrenze:

| Einstellung | Mindestdurchfluss der Automatik |
| --- | --- |
| **D22 = 0** | ungefähr 80 % von A40 |
| **D22 größer 0** | der eingestellte D22-Wert in m³/h |

**Beispiel:** Bei A40 = 1,0 m³/h muss die Anlage für die Freigabe etwa 1,2 m³/h erreichen. Mit D22 = 0 darf die Automatik bei ungefähr 0,8 m³/h die Pumpendrehzahl nicht weiter absenken.

Die Mindestgrenze ist kein fest eingeregelter Durchfluss. Die Pumpe darf ihre Leistung weiterhin erhöhen. A40 und D22 nicht verändern, nur um die Automatik früher freizugeben.

## Warum läuft meine Umwälzpumpe trotz P10 = 0 mit 100 %?

Die folgenden Bedingungen beziehen sich auf **P10 = 0 (Automatikbetrieb)**. Neben der Startphase gibt es mehrere Situationen, in denen die FoxAir die automatische Absenkung bewusst unterbricht.

| Situation | Was passiert? |
| --- | --- |
| **Abtauen** | Für den Abtauvorgang wird volle Pumpenleistung angefordert. |
| **Warmwasserbereitung** | Während der aktiven Warmwasserbereitung läuft die Hauptumwälzpumpe mit 100 %. |
| **Desinfektion (Legionellenschaltung)** | Während dieses Sonderbetriebs werden ebenfalls 100 % angefordert. |
| **Aktiver Heizstab** | Die elektrische Zusatzheizung hat Vorrang vor der automatischen Pumpenabsenkung. |
| **Aktiver Frostschutz** | Die Frostschutzfunktion kann volle Pumpenleistung anfordern. |
| **A40 = 0 oder kein gültiger Durchfluss** | Ohne gültige Durchflussgrundlage darf die Pumpe nicht automatisch absenken. |
| **Ungültige Wasserfühler oder unplausible Spreizung** | Ohne zuverlässige Temperaturwerte ist eine sichere Spreizungsregelung nicht möglich. |
| **Aktive Schutzbegrenzungen** | Bestimmte Schutzfunktionen, z. B. zu große Wasserspreizung, Niederdruck- oder Heißgastemperaturbegrenzung, erzwingen ebenfalls 100 %. |

Die Tabelle beschreibt die wichtigsten bekannten Ursachen bei aktivem Pumpenbetrieb. Die Firmware besitzt weitere interne Freigabebedingungen.

### Welche Schutzbegrenzungen führen zu 100 % Pumpenleistung?

Drei Schutzfunktionen können die normale Pumpenregelung übersteuern:

| Schutzfunktion | Was wird überwacht? | Anzeige in Register 2139 |
| --- | --- | --- |
| **Zu große Wasserspreizung (A24)** | Temperaturunterschied zwischen Vor- und Rücklauf | Bit 1 |
| **Niederdruckbegrenzung (A38)** | Druck im Kältekreislauf auf der Niederdruckseite | Bit 4 |
| **Heißgastemperaturbegrenzung** | Temperatur des Kältemittels am Verdichteraustritt (T12) | Bit 6 |

Bei diesen Schutzfunktionen ist für die V3.3 die Anforderung von 100 % Pumpenleistung nachgewiesen. Nicht jede andere Frequenzbegrenzung führt automatisch zu voller Pumpenleistung. Die Schutzfunktionen sind in FoxAir Control über den Status **2139** erkennbar, auch wenn die Wärmepumpe noch keine Störung meldet.

#### Ab wann ist die Wasserspreizung zu groß?

Für den Schutz ist **A24 (Register 1044)** entscheidend. Dieser Wert ist nicht mit der gewünschten Spreizung **P11** zu verwechseln.

Die untersuchte V3.5 reagiert in dem betreffenden Schutzregler bereits **unterhalb des eingestellten A24-Werts**:

| Schutzschwelle | Beispiel bei A24 = 10 K |
| --- | --- |
| Spreizung größer als A24 minus 5 K: erste Schutzstufe | **über 5 K** |
| Spreizung größer als A24 minus 3 K: zweite Schutzstufe | **über 7 K** |
| Spreizung höchstens A24 minus 6 K: Schutz wird zurückgenommen | **4 K oder weniger** |

**Beispiel:** Bei 35 °C Rücklauf und 41 °C Vorlauf beträgt die Spreizung 6 K. Steht A24 auf 10 K, kann damit bereits die erste Schutzstufe aktiv sein. Die Steuerung muss nicht erst warten, bis die Spreizung 10 K erreicht.

Die unterschiedlichen Ein- und Ausschaltschwellen verhindern, dass der Schutz bei kleinen Temperaturschwankungen ständig ein- und ausschaltet. Die Werte gelten bei gültigen Wasserfühlern und aktivem Schutzregler im untersuchten V3.5-Code. A24 = 10 K ist ein Rechenbeispiel, keine allgemeine Werkseinstellung für alle Modelle. Die einzelnen Pumpen-Freigaben sind für V3.5 noch nicht vollständig gegengeprüft.

Bei häufig aktivem Spreizungsschutz zuerst den tatsächlichen Wasserdurchfluss prüfen, beispielsweise auf geschlossene Ventile, einen zugesetzten Schmutzfänger oder Luft im Heizkreis. **A24 nicht einfach erhöhen, um die Schutzfunktion zu umgehen.**

Mehr dazu: [Schutzbedingte Frequenzbegrenzungen](auslauftemperatur_kompressorfrequenz.md).

### Was passiert nach dem Abtauen oder der Warmwasserbereitung?

Viele der oben genannten Sonder- und Schutzfunktionen setzen nicht nur die Pumpenvorgabe auf 100 %, sondern **setzen gleichzeitig die bereits erreichte Freigabe der Pumpenautomatik zurück**.

Das bedeutet: Auch wenn die Wärmepumpe wieder normal heizt, muss sie die etwa **10 Minuten mit ausreichend hohem Durchfluss erneut erreichen**. Die Pumpe kann daher nach dem Abtauen, der Warmwasserbereitung oder einer Schutzbegrenzung noch längere Zeit mit 100 % laufen.

### Was bedeutet ein ungültiger Durchfluss oder Wasserfühler?

Die Wärmepumpe benötigt plausible Werte der beiden Wasserfühler **T01 (Einlass)** und **T02 (Auslass)**. Erkennt die Steuerung einen Fehler an einem dieser beiden Temperaturkanäle, sperrt sie die automatische Pumpenabsenkung. Beide Temperaturen sollten in FoxAir Control plausibel angezeigt werden.

Bei vielen FoxAir-Geräten wird der Wasserdurchfluss aus der **PWM-Rückmeldung der Pumpe** berechnet. Deshalb kann Wasser fließen, obwohl die Wärmepumpe keinen gültigen Durchfluss erkennt. Mögliche Ursachen sind ein falsch eingestellter H31, eine fehlende oder unplausible Pumpenrückmeldung oder eine Störung der Pumpe.

Mehr dazu: [PWM-Rückmeldung und Wasserdurchfluss](pwm_durchflusskennlinien.md).

### Was ist eine falsche Richtung der Wasserspreizung?

Beim normalen **Heizen** sollte das aus der Wärmepumpe kommende Wasser (T02) wärmer sein als das einströmende Wasser (T01). Beim normalen **Kühlen** ist es umgekehrt.

Passt die Richtung der Temperaturdifferenz in einem entsprechenden Regelzustand etwa **30 Sekunden lang** nicht zur Betriebsart, sperrt die Firmware die automatische Absenkung und fordert 100 % an. Kurzzeitige Temperaturwechsel beim Start oder bei Betriebswechseln sind davon zu unterscheiden.

Bei dauerhaft unplausiblen Temperaturen deshalb die Wasserfühler und die Hydraulik prüfen, statt die Schutzparameter zu verändern.

## Wie arbeitet die Pumpenregelung?

### P11 – gewünschte Spreizung

**P11 – Target Temp. Diff. for Pump Speed Control** gibt die gewünschte Wasserspreizung vor.

Die Regelung vergleicht die tatsächliche Spreizung zwischen Einlass- und Auslasswassertemperatur mit P11:

- Spreizung zu groß → Pumpendrehzahl erhöhen
- Spreizung zu klein → Pumpendrehzahl reduzieren

Innerhalb von ungefähr **±1 K** erfolgt keine Korrektur aufgrund der Spreizung. Ab einer Abweichung von ungefähr **3 K** wird doppelt so stark korrigiert.

Die automatische Pumpenregelung verwendet direkt die beiden Wassertemperaturen. Die Spreizungsberechnung ist damit nach aktuellem Reverse-Engineering-Stand unabhängig davon, ob die Wärmepumpe beispielsweise nach Auslass- oder Puffertemperatur regelt.

### P12 – Geschwindigkeit der Anpassung

**P12 – Pump Speed Adjust Range for Each Period** bestimmt die Änderung der Pumpenvorgabe je normalem Regelschritt (etwa einmal pro Minute).

**Beispiel:** Bei P12 = 2 beträgt der normale Schritt 2 Prozentpunkte, bei großer Abweichung der Spreizung 4 Prozentpunkte.

Auch die **Kompressor-Sollfrequenz** beeinflusst die Pumpenregelung. Steigt oder fällt diese um ungefähr **6 Hz oder mehr**, kann die Automatik die Pumpenvorgabe zusätzlich um P12 erhöhen bzw. senken. Damit reagiert die Pumpe bereits auf eine Änderung der angeforderten Verdichterleistung und nicht erst auf die veränderte Spreizung.

Für die normale Inbetriebnahme sollte P12 zunächst nicht unnötig verändert werden. Der beobachtete Originalwert ist **2**.

### Warum erreicht die Pumpe im normalen Automatikbetrieb nicht 100 %?

Der normale automatische Regelbereich liegt in der untersuchten Firmware bei etwa **16 bis 92 %**. Das sind Grenzen der Pumpenvorgabe, keine garantierten tatsächlichen Drehzahlen.

Sind die Freigabebedingungen erfüllt, regelt die Pumpe innerhalb dieses Bereichs. Eine Vorgabe von **100 %** stammt dagegen normalerweise aus der Startphase, einer noch nicht erfüllten Freigabebedingung oder einem Sonder-/Schutzbetrieb.

## Was sollte ich prüfen, wenn die Pumpe nicht regelt?

1. Ist die PWM-Leitung auf **P1-DO** angeschlossen? Siehe [Umwälzpumpe am Mainboard umklemmen](up_umklemmen.md).
2. Ist **H31** passend eingestellt und steht **P10 auf 0 %**?
3. Ist A40 größer als 0 und erreicht der angezeigte Durchfluss mindestens **120 % von A40** für etwa 10 Minuten?
4. Läuft die Wärmepumpe durchgehend im normalen Heiz- oder Kühlbetrieb, ohne einen der oben genannten Sonderzustände?
5. Sind die beiden Wassertemperaturen und die Durchflussanzeige plausibel? Sind P11 und P12 sinnvoll eingestellt?

In FoxAir Control helfen dabei folgende Werte:

| Register / Wert | Bedeutung |
| --- | --- |
| **2115** | Angeforderte Pumpenleistung in % |
| **2116** | PWM-Rückmeldung der Pumpe (nicht die angeforderte Leistung) |
| **2077** | Von der Wärmepumpe erkannter Wasserdurchfluss |
| **T01 / T02** | Einlass- und Auslasstemperatur |
| **2012** | Betriebszustand (z. B. 2 = Abtauen, 3 = Desinfektion, 4 = Warmwasser) |
| **2139** | Schutz-/Frequenzbegrenzungsstatus: insbesondere Bit 1, 4 und 6 können die Pumpenautomatik übersteuern |

Wenn 2115 bereits weniger als 100 % anzeigt, die Pumpe aber weiterhin mit voller Drehzahl läuft, sollte insbesondere die PWM-Anbindung geprüft werden. Zeigt 2115 dagegen dauerhaft 100 %, fordert die Steuerung selbst volle Pumpenleistung an.

Mehr dazu: [Wasserdurchfluss und Pumpenbetriebsarten](wasserdurchfluss_pumpe.md) und [Schutzbedingte Frequenzbegrenzungen](auslauftemperatur_kompressorfrequenz.md).

Die detaillierten Regelwerte und Freigabebedingungen wurden anhand der **Mainboard-Firmware V3.3 (82400644)** rekonstruiert. Für V3.4/V3.5 ist bisher keine grundlegende Änderung des P10/P11/P12-Regelalgorithmus nachgewiesen; nicht jede einzelne Bedingung wurde dort nochmals vollständig geprüft.
