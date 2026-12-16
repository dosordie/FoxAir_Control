# Modbus-Anschluss am Klemmfeld

Die FoxAir / PHNIX GL9 besitzt einen eigenen **externen Modbus-RTU-Anschluss** für Gebäudeautomation, Raspberry Pi, USB-RS485-Adapter, SPS oder andere Modbus-Master.

Dieser Anschluss ist unabhängig vom Display-Bus und vom internen Warmlink-/LTE-Bus.

## Anschluss

Am Klemmfeld des Außengeräts ist der externe Modbus mit folgenden Klemmen bezeichnet:

- **485_A2** = RS485 A
- **485_B2** = RS485 B

Die Position von JP5 am Mainboard und die Nummern am Benutzer-Klemmfeld zeigt die [Schaltplan-FAQ](schaltplan-und-komponenten.md#wo-ist-der-modbus-anschluss-am-mainboard).

Der Modbus-Master bzw. USB-RS485-Adapter wird direkt an diese beiden Klemmen angeschlossen.

> Vor Arbeiten am Klemmfeld die Wärmepumpe spannungsfrei schalten.

## Schnittstellenparameter

Für den Benutzer-Modbus werden bei der untersuchten GL9 verwendet:

- **9600 Baud**
- **8 Datenbits**
- **keine Parität**
- **1 Stopbit**
- Kurzform: **9600 8N1**
- **Modbus-Adresse / Unit ID: 1**

Eine zusätzliche Freigabe in der Wärmepumpe ist normalerweise nicht erforderlich.

## Lesen und Schreiben

Die Wärmepumpe verwendet normales **Modbus RTU**.

Typische Funktionen:

- **FC03** – Holding Register lesen
- **FC06** – einzelnes Register schreiben
- **FC16** – mehrere Register schreiben

Nicht jedes Register ist schreibbar. Vor Schreibzugriffen deshalb immer die Registerbeschreibung beachten.

## Welche Register gibt es?

Die aktuelle Registertabelle wird direkt in **FoxAir Control** gepflegt.

Im Hauptfenster **„FoxAir Main“** werden unter anderem angezeigt:

- Registernummer
- Name / Bedeutung
- aktueller Wert
- Einheit
- bekannte Wertebereiche
- Hinweise und bisherige Reverse-Engineering-Erkenntnisse

Die Registertabelle in FoxAir Control ist der empfohlene Bezugspunkt, da sie laufend mit neuen Erkenntnissen ergänzt wird.

[FoxAir Control auf GitHub](https://github.com/dosordie/FoxAir_Control)

Für eine Verbindung über den externen Klemmfeld-Modbus in FoxAir Control die Kommunikationsart **„Modbus Standard“** verwenden.

## Nicht mit anderen RS485-Anschlüssen verwechseln

An der FoxAir existieren mehrere serielle Verbindungen.

Für den normalen Benutzer-Modbus am Klemmfeld ist **485_A2 / 485_B2** vorgesehen.

Nicht verwechseln mit:

- dem **Display-/DWIN-Bus**
- dem **Warmlink-/LTE-DTU-Bus**
- anderen internen RS485-Verbindungen auf dem Mainboard

Diese Busse können andere Adressen, Baudraten oder Kommunikationsabläufe verwenden.

Im Display-Modbus-Modus heißt die bestehende Parameterabfrage
**„Display-Parameter synchronisieren“**. Sie verwendet Display-Steuerregister
und ist daher kein rein passiver Lesevorgang. Vollständiger Erfolg erfordert
alle sechs gültigen Pflichtpakete; fehlende Pakete und das optionale Paket 1541
werden getrennt angezeigt.

Die FoxAir-IDs 91099–91149 gehören zur virtuellen Unit-1-Telemetrie und können
nicht direkt per Modbus gelesen oder geschrieben werden. Details zu DWIN,
Kodierungen und Quellentrennung stehen im
[Register-Audit](../register_audit_2026-10-15.md#nachtrag-display-modbus-und-virtuelle-unit-1-telemetrie).

## Wenn keine Verbindung zustande kommt

Zuerst prüfen:

- wirklich **485_A2 / 485_B2** verwendet?
- **9600 8N1** eingestellt?
- **Unit ID 1** eingestellt?
- A und B korrekt angeschlossen?
- richtiger COM-Port bzw. RS485-Adapter gewählt?

Wenn keine Antwort kommt, kann testweise **A/B getauscht** werden. Unterschiedliche Hersteller bezeichnen RS485 A und B teilweise gegensätzlich.


## RS485-Gateway über LAN mit FoxAir Control Desktop

In den Verbindungseinstellungen von **Modbus Standart** schaltet die Checkbox
**Modbus TCP** zwischen zwei Gateway-Betriebsarten um. Für Modbus TCP ist Port
502 voreingestellt. Host, Port und Unit-ID lassen sich je Profil speichern.
Am externen Benutzer-Modbus ist Unit 1 üblich.

| Gateway-Modus | FoxAir Control Desktop | Home Assistant |
| --- | --- | --- |
| Modbus TCP ↔ RTU | **Modbus TCP** aktiviert, MBAP über LAN | `type: tcp` |
| Transparent / None | **Modbus TCP** deaktiviert, RTU über TCP/IP | `type: rtuovertcp` |

Das Logfenster gibt bei erkennbarer Telegrammstruktur einen Hinweis auf den
passenden Gateway-Modus. Zwei unabhängige Abfrager können sich auf demselben
RS485-Bus stören. Für dauerhaften gleichzeitigen Betrieb sind dokumentierte
Mehrmaster- oder Caching-Funktionen des Gateways relevant.
[Issue #211](https://github.com/dosordie/FoxAir_Control/issues/211) · [Waveshare](https://www.waveshare.com/wiki/RS485_TO_ETH_(C)) · [Home Assistant](https://www.home-assistant.io/integrations/modbus)

Unter **Programm-Einstellungen → Allgemein → Auto-Poll** lässt sich die
zyklische Abfrage einschalten und das Intervall von 5 bis 3600 Sekunden
einstellen. Der aktive Bus fragt je Zyklus zuerst 2001–2090 und nach der
Antwort oder dem Timeout 2091–2180 ab. Das gilt für Standard-Modbus (RTU und
natives Modbus TCP), Warmlink LTE und Display-Modbus. Während eines
Init-Laufs oder einer offenen Abfrage mit 90 Registern wartet der Poller.

**Modbus Warmlink LTE** verwendet sein eigenes Verbindungsprofil. Alte
Host-/Port- und COM-Einstellungen werden beim Einlesen übernommen. Automatische
LTE-Abfragen und der Init-Lauf verwenden die Mainboard-Adresse `0x63`.

## Diagnosewerte am Benutzer-Modbus

Bei der FoxAir Green 9 mit Firmware V3.4 oder V3.5 ist der Diagnoseblock **6001–6090** über den direkten Benutzer-Modbus lesbar. Wähle in FoxAir Control **Modbus Standard**. Suche im Offline Register-Browser nach dem gewünschten Register und wähle **ausgewähltes Register lesen**. Der [öffentliche Register-Browser](register-browser.md) erklärt die Werte und Bitbelegungen.

| Register | Wofür es hilfreich ist |
| --- | --- |
| **6012** | Betriebszustand mit Moduskonflikt. Der Wert 16 zeigt einen Konflikt, den auch Register 2110 meldet. |
| **6020** | Wasserdurchfluss in m³/h. `0x7FFF` bedeutet, dass die Messung fehlt. Ein Rohwert von 0 bleibt ein Durchflusswert von 0 m³/h. |
| **6023** | Verdichterfrequenz relativ zur Referenz. Schutz- und Begrenzungspfade können den Anzeigewert auf 100 % setzen. Für die tatsächliche Frequenz in Hz verwende **6022**. |
| **6039 / 6088** | Abtau-Aufschub und Informationen zur aktiven Service-Verarbeitung. |
| **6089** | Schutz- und Betriebsstatus. Bit 0 meldet eine Verriegelung. Ein gesetztes Bit 4 zeigt in den erfassten Betriebszuständen, dass das Gerät eingeschaltet ist und die Regelung den Verdichter gerade nicht anfordert. |

Eine Abfrage des Diagnoseblocks setzt intern ein Service-Sitzungssignal. Im normalen Betrieb wird dieses Signal von der Firmware zurückgesetzt. Während einer aktiven Service-Sitzung können wiederholte Abfragen den Beginn einer Abtauung verzögern. FoxAir Control liest die Diagnosewerte deshalb auf Abruf. Der normale Auto-Poll erfasst weiterhin die Statusregister 2001–2180.
