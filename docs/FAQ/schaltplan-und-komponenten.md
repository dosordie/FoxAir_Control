# FoxAir GreenLine – Schaltpläne, Bauteile und Anschlüsse

Die Explosionszeichnung zeigt, wo die Bauteile sitzen. Die Schaltpläne zeigen, an welchen Steckern und Klemmen sie angeschlossen sind. Die Bauteilpositionen und Anschlussbeispiele auf dieser Seite beziehen sich auf die einphasige **FoxAir GL‑9‑1**.

## Welcher Schaltplan passt zu meinem Gerät?

Das Typenschild nennt die genaue Modellbezeichnung. Im GreenLine-Handbuch sind **GL‑9‑1** und **GL‑15‑1** einphasig, **GL‑15‑3** und **GL‑22‑3** dreiphasig. Für die tatsächliche Verdrahtung gilt der modell- und revisionsspezifische Plan am Gerät oder im Herstellerhandbuch. [FoxAir-Installationshandbuch, Abschnitte 8 und 9](https://www.kontaktuj.pl/file/12523/_.pdf#page=20)

- [Schaltplan GreenLine, dreiphasige Ausführung · PNG](assets/schaltplan/foxair-greenline-schaltplan-3-phasig-de.png)
- [Mainboard PC4003 mit Klemmenbezeichnungen · PNG](assets/schaltplan/foxair-gl9-mainboard-pc4003-de.png)

> Arbeiten an elektrischen Anschlüssen und im geöffneten Elektrofach gehören in die Hände einer Elektrofachkraft. Sie schaltet das Gerät vor der Arbeit spannungsfrei. [FoxAir-Installationshandbuch, Sicherheitshinweise](https://www.kontaktuj.pl/file/12523/_.pdf#page=4)

## Schaltplan und Explosionszeichnung der GL‑9‑1

### Einphasiger Schaltplan

[![Einphasiger Schaltplan der FoxAir GL-9-1 mit deutscher Legende](assets/schaltplan/foxair-gl9-schaltplan-1-phasig-de.png){ width="680" loading="lazy" }](assets/schaltplan/foxair-gl9-schaltplan-1-phasig-de.png)

### Explosionszeichnung

[![Explosionszeichnung der GL-9-1 mit nummerierten Bauteilen](assets/schaltplan/foxair-gl9-explosionszeichnung-de.png){ width="680" loading="lazy" }](assets/schaltplan/foxair-gl9-explosionszeichnung-de.png)

## Wo sitzt der Durchflussschalter?

Der Durchflussschalter sitzt im wasserführenden Teil des Außengeräts. In der Explosionszeichnung findest du ihn **rechts oben unter Position 3**. Die Positionsnummer zeigt auf das kleine Bauteil zwischen der Drosselspule (Pos. 2) und dem Anschlussstück für den Wasseraustritt (Pos. 4). So kannst du ihn in der Zeichnung der Teilenummer **20000-360005** zuordnen. [Explosionszeichnung](assets/schaltplan/foxair-gl9-explosionszeichnung-de.png)

Im einphasigen Schaltplan steht **FS** für den Durchflussschalter. Der Kontakt ist an **AI/DI 14** und dem zugehörigen **GND** des PC4003-G eingezeichnet. Der Schalter meldet einen Schaltzustand. Der am Display angezeigte Durchfluss in m³/h stammt bei vielen GL9-Pumpenkonfigurationen aus der PWM-Rückmeldung und der hinterlegten Pumpenkennlinie. [Schaltplan GL‑9‑1](assets/schaltplan/foxair-gl9-schaltplan-1-phasig-de.png) · [Wie die FoxAir den Durchfluss berechnet](pwm_durchflusskennlinien.md)

Bei **E032** stehen der mechanische Durchflussschalter und der tatsächliche Wasserfluss im Vordergrund. **E035** betrifft den berechneten Durchfluss, **E030** den Durchfluss beim Abtauen. [Fehlermeldungen und Durchflussfehler](fehlermeldungen.md#die-durchflussfehler-im-detail)

## Welche Bauteile zeigt die Explosionszeichnung?

Die Positionsnummern entsprechen der Explosionszeichnung. Die Nummern 37 und 39 sind in der Vorlage unbelegt.

<div class="foxair-parts-grid">
  <table class="foxair-parts-table">
    <caption>Positionen 1–29</caption>
    <thead>
      <tr><th scope="col">Pos.</th><th scope="col">Bauteil</th><th scope="col">Teilenummer</th></tr>
    </thead>
    <tbody>
      <tr><th scope="row">1</th><td>Wasserdichte Kabeldurchführung</td><td>2001-2238</td></tr>
      <tr><th scope="row">2</th><td>Drosselspule</td><td>82500015</td></tr>
      <tr><th scope="row">3</th><td>Durchflussschalter</td><td>20000-360005</td></tr>
      <tr><th scope="row">4</th><td>Anschlussstück für den Wasseraustritt</td><td>81500471</td></tr>
      <tr><th scope="row">5</th><td>Anschlussstück für den Wassereintritt</td><td>81500469</td></tr>
      <tr><th scope="row">6</th><td>Wasserpumpe</td><td>80400092</td></tr>
      <tr><th scope="row">7</th><td>Anschlussstück für die Wasserpumpe</td><td>81500470</td></tr>
      <tr><th scope="row">8</th><td>Rechtes hinteres Seitenteil</td><td>80718910</td></tr>
      <tr><th scope="row">9</th><td>Vierwegeventil</td><td>20000-140485</td></tr>
      <tr><th scope="row">10</th><td>Filter</td><td>2004-1444</td></tr>
      <tr><th scope="row">11</th><td>Absperrventil</td><td>81000043</td></tr>
      <tr><th scope="row">12</th><td>Druckschalter</td><td>83000187</td></tr>
      <tr><th scope="row">13</th><td>Druckschalter</td><td>83000201</td></tr>
      <tr><th scope="row">14</th><td>Elektronisches Expansionsventil (EEV)</td><td>20000-140573</td></tr>
      <tr><th scope="row">15</th><td>T-Stück</td><td>2000-1460</td></tr>
      <tr><th scope="row">16</th><td>T-Stück</td><td>304030-00000002</td></tr>
      <tr><th scope="row">17</th><td>Griff</td><td>32018-220009</td></tr>
      <tr><th scope="row">18</th><td>Rechtes Seitenteil</td><td>80718911</td></tr>
      <tr><th scope="row">19</th><td>Halter für das Seitenteil</td><td>80711967</td></tr>
      <tr><th scope="row">20</th><td>Plattenwärmetauscher</td><td>80601397</td></tr>
      <tr><th scope="row">21</th><td>Halter für den Plattenwärmetauscher</td><td>80711960</td></tr>
      <tr><th scope="row">22</th><td>Halter für die Wasserpumpe</td><td>80718912</td></tr>
      <tr><th scope="row">23</th><td>Verdichter</td><td>80100175</td></tr>
      <tr><th scope="row">24</th><td>Schwingungsdämpfende Füße</td><td>20000-260005</td></tr>
      <tr><th scope="row">25</th><td>Aufhängungsträger</td><td>80712312</td></tr>
      <tr><th scope="row">26</th><td>Grundrahmen</td><td>80711959</td></tr>
      <tr><th scope="row">27</th><td>Verdichterabdeckung</td><td>80711973</td></tr>
      <tr><th scope="row">28</th><td>Verdichterabdeckung</td><td>80711974</td></tr>
      <tr><th scope="row">29</th><td>Verdichterabdeckung</td><td>80711976</td></tr>
    </tbody>
  </table>
  <table class="foxair-parts-table">
    <caption>Positionen 30–59</caption>
    <thead>
      <tr><th scope="col">Pos.</th><th scope="col">Bauteil</th><th scope="col">Teilenummer</th></tr>
    </thead>
    <tbody>
      <tr><th scope="row">30</th><td>Luftleitblech</td><td>80711966</td></tr>
      <tr><th scope="row">31</th><td>Frontrahmen</td><td>80901247</td></tr>
      <tr><th scope="row">32</th><td>Ventilatorgitter</td><td>80708055</td></tr>
      <tr><th scope="row">33</th><td>Ventilatormotor</td><td>80200153</td></tr>
      <tr><th scope="row">34</th><td>Ventilatorflügel</td><td>20000-270073</td></tr>
      <tr><th scope="row">35</th><td>Mittlere Trennwand</td><td>80711970</td></tr>
      <tr><th scope="row">36</th><td>Motorhalterung</td><td>80711971</td></tr>
      <tr><th scope="row">38</th><td>Stützsäulen-Baugruppe</td><td>80712510</td></tr>
      <tr><th scope="row">40</th><td>Lamellenwärmetauscher</td><td>80601206</td></tr>
      <tr><th scope="row">41</th><td>Oberer Querträger</td><td>80711962</td></tr>
      <tr><th scope="row">42</th><td>Obere Abdeckung</td><td>80901248</td></tr>
      <tr><th scope="row">43</th><td>Abdeckung des Elektrokastens</td><td>80713464</td></tr>
      <tr><th scope="row">44</th><td>Elektrokasten</td><td>80713463</td></tr>
      <tr><th scope="row">45</th><td>Hauptplatine</td><td>82300314</td></tr>
      <tr><th scope="row">46</th><td>Schaltnetzteilmodul</td><td>82600018</td></tr>
      <tr><th scope="row">47</th><td>Modul zur Ventilatordrehzahlregelung</td><td>82300485</td></tr>
      <tr><th scope="row">48</th><td>Verdichter-Ansteuerplatine</td><td>82300381</td></tr>
      <tr><th scope="row">49</th><td>BHB21</td><td>20000-430215</td></tr>
      <tr><th scope="row">50</th><td>Relais</td><td>20000-360297</td></tr>
      <tr><th scope="row">51</th><td>Kunststoffsockel</td><td>80900483</td></tr>
      <tr><th scope="row">52</th><td>Filter für den Inverterantrieb</td><td>82300074</td></tr>
      <tr><th scope="row">53</th><td>Sicherungsklemme</td><td>20000-390077</td></tr>
      <tr><th scope="row">54</th><td>Sicherung</td><td>83100033</td></tr>
      <tr><th scope="row">55</th><td>2-polige Klemmleiste</td><td>2000-3909</td></tr>
      <tr><th scope="row">56</th><td>DTU</td><td>82300225</td></tr>
      <tr><th scope="row">57</th><td>Kabel für 5-polige Klemmleiste</td><td>82800045</td></tr>
      <tr><th scope="row">58</th><td>Klemme</td><td>20000-220310</td></tr>
      <tr><th scope="row">59</th><td>Kabelklemme</td><td>20000-220316</td></tr>
    </tbody>
  </table>
</div>

## Wo ist der Modbus-Anschluss am Mainboard?

In der Platinenzeichnung liegt der Anschlussblock **JP5 unten rechts**. Das mittlere RS‑485-Paar ist mit **485_A2** und **485_B2** beschriftet. Der einphasige Schaltplan führt dieses Paar zum Benutzer-Klemmfeld des Außengeräts. Dort findest du es auf **Klemme 13 (A2)** und **Klemme 14 (B2)**. Für den externen Benutzer-Modbus ist dieses Klemmenpaar vorgesehen. Display und WarmLink-DTU haben eigene Busverbindungen. [Mainboard-Zeichnung](assets/schaltplan/foxair-gl9-mainboard-pc4003-de.png) · [Schaltplan GL‑9‑1](assets/schaltplan/foxair-gl9-schaltplan-1-phasig-de.png) · [Modbus-Anschluss am Klemmfeld](modbus.md)

![PC4003-Mainboard mit Anschlussblock JP5 unten rechts](assets/schaltplan/foxair-gl9-mainboard-pc4003-de.png)

## Welches Relais macht was?

Im Schaltplan stehen **RO04**, **RO05** usw. an der Hauptplatine. Kennzeichnungen wie **K4** oder **K5** findest du in den zugehörigen Strompfaden. Manche Ausgänge werden erst mit der passenden Anlagenkonfiguration genutzt. Die Modbus-Rückmeldungen zu den Ausgängen stehen im ausführlichen Relaisartikel. [Relaisausgänge und Modbus-Rückmeldung](relais_ausgaenge.md)

| Ausgang am Mainboard | Funktion |
| --- | --- |
| RO01 | Alarm / Sammelstörung |
| RO02 | Mischventil Zone 2 – Richtung 1 |
| RO03 | Mischventil Zone 2 – Richtung 2 |
| RO04 / K4 | Haupt-/Wasserumwälzpumpe |
| RO05 / K5 | Externer Pumpenausgang (über H40 konfigurierbar) |
| RO06 | 4-Wege-Ventil |
| RO07 | Elektroheizung Stufe 1 |
| RO08 | Elektroheizung Stufe 2 |
| RO09 / K9 | 3-Wege-Ventil Warmwasser |
| RO10 / CH | Kurbelgehäuse-/Kompressorheizung |
| RO11 / K11 | Kondensatwannenheizung |
| RO12 | 3-Wege-Ventil Kühlung |
| RO13 | Elektroheizer Warmwasserspeicher |
| RO14 | Pumpe Zone 1 |
| RO15 | Pumpe Zone 2 |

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
