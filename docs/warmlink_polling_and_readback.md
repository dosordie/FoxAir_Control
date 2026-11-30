# WarmLink: responsives Cloud-Polling und Warmlink-FC03

Ausgangspunkt ist der `work`-Stand nach PR #161 und #162 (`f5359e9`). Die dortigen
Unit-/Range-Regeln, Cloud-Single-Reads und Cloud-/Modbus-Skalierungen bleiben
bestehen.

## Befund zur GUI

Die HTTP-Abfragen liefen bereits außerhalb des GUI-Threads. Im GUI-Thread
lagen jedoch Passwort-/Token-Keyring-Aufrufe, Token-Speicherung nach Polls,
Settings-Speicherung beim Overlay sowie komplette Neubauten von Daten-,
Compare- und Finder-Ansichten. Der Daten-Refresh erzeugte für jede Zeile neue
Items und maß alle Spalten erneut aus. Dazu kam eine Neuberechnung der
Namensspaltenbreite für jede neue Cloud-Zeile im Hauptfenster.

Das sind im Quellcode belegte Blockierungsquellen. Der Windows-„keine
Rückmeldung“-Fall wurde hier nicht auf einem Windows-System reproduziert.
Die 20–25 Sekunden für den bisherigen Vollpoll sind außerdem Netzwerkzeit;
sie müssen die GUI nicht blockieren.

Jetzt laden Worker die Zugangsdaten. Keyring-Schreib-/Löschaufgaben laufen
seriell in einem separaten Executor; ihre Ergebnisse erreichen die GUI über
Qt-Signale. Die UI verwendet nur Zugangsdaten aus dem Arbeitsspeicher.
Wiederholte unveränderte Token werden nicht erneut gespeichert.

Teilupdates ändern vorhandene Items, lassen statische Zeilen und deren
Zeitstempel stehen und bauen keine vollständige Tabelle neu auf. Größere
Daten-/Overlay-Updates werden in Batches von maximal 40 Zeilen mit Qt-Timern
verarbeitet. Die Datenansicht misst Spalten nur bei Strukturänderungen aus;
die Haupttabelle verwendet gespeicherte manuelle Breiten. Der Poll speichert
keine Settings mehr.
Compare/Finder werden als dirty markiert und erst bei sichtbarem Tab bzw.
expliziter Aktion aktualisiert. Compare-Items werden ebenfalls wiederverwendet.

## Initialscan und Livepoll

Die Klassifikation verwendet `resolve_cloud_register()` und ausschließlich
bestätigte Mappings des aktuellen lokalen Registerbestands:

| Gruppe | Regel | Aktualisierung |
| --- | --- | --- |
| Live | bestätigtes Register 2000–2999 | zyklisch, standardmäßig alle 30 s |
| Statisch | bestätigtes Register 1000–1999 | initial, Einzelread, Schreib-Readback oder manuelles Nachladen |
| Other | kein bestätigtes Mapping oder Register außerhalb dieser Gruppen | initial; danach gecacht |

Explizit autorisierte Ausnahme: Die zehn Cloud-Live-Wörter `Fault1` bis
`Fault10` werden ebenfalls zyklisch gelesen. Ihre Modbus-Mapping-Confidence
bleibt **candidate**. Es gibt keine Klassifikation anhand eines Code-Präfixes.
Raw-Fault-Werte benötigen keine Fault-History-Abfrage.

Der aktuelle Katalog enthält **420 Kandidaten**: **214 statisch**, **58 live**
(48 bestätigte Registermappings plus zehn Raw-Fault-Wörter) und **148 other**.
Das sind Katalogzahlen. Wie viele davon das konkrete Gerät unterstützt,
entscheidet erst seine Cloud-Antwort. Danach meldet das Log die tatsächlichen
Zahlen und cached `supported_codes`, `live_codes`, `static_codes`, `other_codes`.
Nicht unterstützte Kandidaten werden bei Folgepolls nicht erneut getestet.

Die 48 bestätigten Livecodes sind:

```text
O01~023 O15 O17 S01~S10
T01 T02 T03 T04 T05 T06 T07 T08 T09 T10 T11 T12 T15
T27 T28 T29 T30 T31 T32 T33 T34 T35 T36 T37 T38 T39 T40
T41 T42 T43 T44 T46 T47 T48
SG Status, ModeState, code_version, MainBoard Version, InputCurrent1,
2029, 2030, 2031, 2014, 2146
```

Dazu kommen `Fault1` bis `Fault10`, soweit vom Gerät unterstützt.

Ein Livepoll liefert nur seine aktualisierten Codes. `CloudSession.merge()`
und die Dialog-UI erhalten alle anderen Werte samt letztem Abrufzeitpunkt.
Fehlende Werte ersetzen keinen letzten gültigen Wert, sondern markieren ihn
als stale. Metadaten bleiben Teil der jeweiligen Zeile; Unit-/Range-Prioritäten
aus PR #161 gelten weiter. Ein Fehler im Livepoll markiert die betroffenen
Livewerte veraltet, ohne statische Grenzen oder Werte neu zu erfinden.

Das Liveintervall ist im Dialog von **10 bis 3600 s** einstellbar. Bestehende
zulässige Einstellungen bleiben erhalten. Es gibt keinen zyklischen Vollpoll
der Konfigurationsgruppe. `getDeviceStatus` läuft beim Initial-/Livepoll;
Konfigurationsnachladen ruft weder Status noch House-/Device-Discovery ab.
Fault-History wird nicht automatisch bei jedem Poll angefordert.

### App-Heartbeat für echte Live-Aktualisierung

Am **05.10.2026** wurde nach dem Reverse Engineering von WarmLink Android
3.0.5 (`DeviceDetail416Activity`, GL9/Softwarefamilie 644) an einer realen
FoxAir GL9 experimentell bestätigt:

```text
app_heartbeat=23205
→ Mainboard-Traffic
→ FC16 ab 1191 (63 10 04 A7 …)
→ vollständiger FC16-Liveblock 2001–2090 (63 10 07 D1 00 5A B4 …)
```

Der dedizierte API-Aufruf `send_app_heartbeat(device_code)` sendet über die
bestehende CRM-Verbindung exakt `POST app/device/control` mit:

```json
{
  "param": [
    {
      "deviceCode": "<deviceCode>",
      "protocolCode": "app_heartbeat",
      "value": "23205"
    }
  ]
}
```

Dieser Payload enthält **kein `appId`** und verwendet nicht den allgemeinen
Cloud-Schreibpfad. Authentifizierung und Token-Erneuerung laufen unverändert
über `WarmLinkCloudApi.post()` in derselben API-Instanz.

Ein `READING_LIVE`-Zyklus einer gescannten Session sendet einmal den Heartbeat,
wartet nach Erfolg `WARMLINK_APP_HEARTBEAT_SETTLE_S = 1.0` Sekunden und liest
anschließend ausschließlich `session.live_codes`. Das gilt auch für **Jetzt
abrufen**, wenn die Session bereits gescannt ist. Die Wartezeit läuft im Worker
und wartet auf dessen Stop-Event; Stop beendet sie sofort. Ein statischer
Reload-Wake verkürzt diese Settle-Zeit nicht. Fortschritt, Merge, Overlay,
Historie und der Countdown verwenden weiterhin den bestehenden Pollpfad.

Initialscan, reines Konfigurationsnachladen, Discovery-only, Gerätecode-
Validierung, API-Debugger und Einzelread-/Schreib-Readback-Worker senden keinen
automatischen Heartbeat. Die Live-/Static-/Other-Klassifikation bleibt erhalten.
Ein normaler IoT-/Cloudfehler des Heartbeats wird einmal knapp geloggt; der
Live-Read läuft ohne Settle-Zeit trotzdem weiter. Authentifizierungsfehler
verwenden die bestehende Session-Invalidierung und Retry-Behandlung.
Erfolgreiche Heartbeats erzeugen keine zusätzliche Logzeile pro Zyklus.

Ein vorgelagerter Request `63 03 00 06 00 01 6C 49` ist als Zusammenhang
wahrscheinlich, wurde beim isolierten Heartbeat-Test aber **nicht direkt
mitgeschnitten**. Der bestätigte Ablauf oben behauptet diesen Zwischenschritt
daher nicht als beobachtet. Die Hardwarebeobachtung stammt aus dem gemeldeten
GL9-Test; die Implementierung wurde hier mit API-/Worker-Mocks geprüft.

## Session und Bedienung

`MainWindow.cloud_session` hält den Pollingzustand unabhängig vom Dialog. Ein neu
geöffneter Dialog übernimmt die entdeckten Geräte, die Auswahl, Code-Gruppen
und gecachten Zeilen sofort. Das Öffnen löst weder Discovery noch Registerscan
aus. Zusätzlich werden nur die vollständigen gemergten Geräte-Metadaten unter
`warmlink_cloud.cached_devices` gespeichert, gebunden an
`cached_devices_username`. Beim Programmneustart wird dieser Cache sofort
angezeigt und die gespeicherte Auswahl wiederhergestellt. Werte, Code-Gruppen,
Pollingzustand und Session-Validierung werden nicht persistiert.

Passwort und Token bleiben im bestehenden asynchronen Keyring-System;
Authentifizierungsgeheimnisse werden auch aus verschachtelten Gerätefeldern
entfernt. Der Zugangsdaten-Cache im Hauptfenster bleibt im Arbeitsspeicher.
Ein Gerätecache bestätigt keine Anmeldung: Erst die normalen authentifizierten
API-Aufrufe validieren die neue Session.

Stop/Start mit gleichem Account verwendet die Device-Liste und den Wertcache
weiter. Beim Neustart kann der Gerätecache auch ohne Token verwendet werden;
der erste Werteabruf führt dann den regulären Login aus. Token bleiben in der
laufenden Session nutzbar, auch ohne aktivierte Keyring-Speicherung.

Discovery findet ohne passenden Gerätecache, nach Accountwechsel, bei einem
echten Geräte-/Zugriffsfehler oder ausdrücklich über **Geräte neu suchen**
statt. Gerätewahl aus dem Cache sowie Passwort-/Token-Erneuerung erfordern
keine erneute Gerätesuche. Ein Accountwechsel verwirft die bisherige Auswahl,
angezeigte Cloudwerte und den Gerätecache. Erfolgreiche neue Discovery ersetzt
den persistenten Cache. Die manuelle Geräteverwaltung entfällt; alte
`known_device_codes`-Settings bleiben lesbar, dienen der GUI aber nicht mehr
als Gerätequelle. Der Button verwendet `discovery_only=True`: nur Token/Login,
`get_devices`, `get_houses`, `get_house_devices`, Merge und Geräteauswahl.
Es folgen weder `getDataByCode` noch Status oder Fault-History. Die bestehende
Auswahl und ihr Cache bleiben erhalten, soweit das Gerät weiterhin verfügbar
ist; bei einem neuen Gerät wird der alte Wertcache verworfen. Erst **Jetzt
abrufen** oder **Polling starten** liest Werte. Gerätesuche bleibt bei
laufendem Polling gesperrt.

Ein erneuerter Login invalidiert den Konfigurationssnapshot; der nächste
Werteabruf führt einen Initialscan aus. Discovery-only selbst liest dabei
keine Register. Ein vorübergehender Poll-Timeout
verwirft die Discovery nicht. Gerätedaten verschiedener Sessions werden nicht
vermischt; alte Cloud-only-Zeilen werden beim Quellenwechsel entfernt, lokale
Modbus-Werte bleiben erhalten.

**Konfigurationswerte neu laden** verwendet nur die unterstützten statischen
Codes. Während Polling läuft, weckt der Button den Worker für diesen Abruf.
Einzelreads und Cloud-Schreib-Readbacks aktualisieren außerdem den Dialogcache
und das Overlay; eine parallele spätere Live-Snapshot-Mitteilung setzt einen
neueren statischen Wert nicht zurück.

Die nicht modale Fortschrittsleiste zeigt technische Startphasen
`CONNECTING`, `LOADING_TOKEN`, `DISCOVERING`, anschließend
`READING_INITIAL`/`READING_STATIC`/`READING_LIVE`. Login ist unbestimmt,
House-Fortschritt und Code-Batches zeigen Zähler. Nach dem Initialscan wird
die Zahl unterstützter Werte angezeigt. Stop wird über Thread-Events
angefordert; nach dem laufenden OS-/HTTP-Aufruf folgt kein weiterer Batch.
Es gibt keine Sleeps oder `processEvents()` im Cloud-GUI-Pollpfad.
Ausblenden lässt Polling im Hintergrund weiterlaufen.

Der Hauptbutton wird zentral über `set_cloud_ui_state()` gestaltet:

| Zustand | Darstellung |
| --- | --- |
| DISCONNECTED | grau |
| CONNECTING | orange; Aufbau/erneuter Abruf |
| CONNECTED | grün |
| POLLING | grün mit zusätzlichem Aktivindikator |
| ERROR | rot bei tatsächlichem Verbindungs-/Authentifizierungsfehler |

Der Tooltip zeigt Verbindungsstatus, Polling, Gerätename und letzten
erfolgreichen Abruf. Device-Code, Seriennummer und andere IDs erscheinen
nicht. Ein einzelner temporärer Poll-Timeout setzt CONNECTING/Retry; ein
folgender Erfolg setzt wieder POLLING. Stop lässt eine gültige Verbindung
als CONNECTED bestehen. Hauptfenster-Schließen wartet per Signal auf das
Ende des Cloud-Pollworkers, ohne den GUI-Thread synchron zu blockieren.

## Cloud-Historie in der Haupttabelle

Alle 15 Haupttabellenspalten lassen sich am Header mit der Maus verbreitern
oder verkleinern; die Reihenfolge bleibt fest. Ihre Breiten werden unter
`main_table_column_widths` nach Headernamen in `foxair_phnix_settings.json`
gespeichert, 400 ms nach der letzten Änderung und beim normalen Schließen.
Ungültige oder fehlende Breiten verwenden Defaults; die Mindestbreite beträgt
40 px. **Name** startet mit 280 px, **Cloud Wert** mit 150 px, **Cloud vorher**
mit 130 px, **Cloud Code** mit 110 px und **Cloud Abruf** mit 130 px.
Liveupdates verändern keine Spaltenbreiten. Lange Texte werden rechts gekürzt;
die Cloudwert- und Historienzellen enthalten den vollständigen Text im Tooltip.
Zeilen bleiben ohne Word-Wrap in ihrer bisherigen kompakten Höhe.

Die Spalten heißen **Cloud Wert**, **Cloud vorher**, **Cloud Code**, **Cloud
Abruf**. `cloud_previous_value_by_reg` speichert den vorherigen formatierten
Cloudwert, beispielsweise `55 °C`, ohne daraus einen Modbus-Rohwert `550` zu
erzeugen. Die erste Beobachtung zeigt `--`; identische Werte erhalten die
bisherige Historie. `cloud_values_equal()` vergleicht die gelieferten Werte
unabhängig von Metadaten; auch `8.4` und `"8.40"` gelten als identisch.

Nur eine tatsächliche Änderung nach der ersten Beobachtung ruft die vorhandene
`flash_register_row()`-Animation auf. Zeitstempel, Stale-Status sowie Unit-,
Range- und Typ-Metadaten lösen keinen Flash aus. Der dauerhafte Cloud-Change-State
liegt separat in `cloud_change_highlights`; lokale
`register_change_highlights`, `last_values` und `previous_value_texts` werden
dadurch nicht verändert.

Cloud-only-Zeilen verwenden zusätzlich **Letzter Wert** für denselben
Cloud-Anzeigewert. Sobald ein echter lokaler Wert vorhanden ist, gehört diese
Spalte ausschließlich zur lokalen Historie. **Cloud vorher** bleibt unabhängig
davon verfügbar. Livepoll, statisches Nachladen, Einzelread und beide
Cloud-Schreib-Readback-Pfade verwenden denselben Overlay-/Historiepfad.

## Geräteübersicht

`deviceList` bleibt führend; House-Datensätze ergänzen nur fehlende, `None`-
oder leere Felder. Bestehendes `false` und `0` werden nicht überschrieben.
Doppelte Geräte aus House-Area-/Room-Listen ergänzen sich ebenfalls.

Es gibt eine einzige Tabelle mit einer Zeile pro Gerät. Vorne stehen
`deviceNickName`, `deviceName`, `model`, `custModel`, `deviceStatus`, `isFault`,
`dtuSoftwareVer`, `dtuSignalIntensity`, `isShared`, `houseName`, `houseRoleType`
und `discoverySource`; danach folgen alle tatsächlich gelieferten übrigen Keys
alphabetisch. Auch bisher unbekannte House-Gerätefelder bleiben erhalten.
Fehlende oder leere Angaben erscheinen als `—`; `false` und `0` bleiben sichtbar.

Device-Code, Device-ID, SN, ICCID, Produkt- und House-/Room-/Area-IDs werden
vollständig angezeigt. Die separate Detailtabelle und **IDs anzeigen** entfallen.
Passwort, Token und andere Authentifizierungsgeheimnisse werden weder angezeigt
noch im Gerätecache gespeichert. Log-/Debug-Maskierung bleibt separat bestehen.

## Parametereinstellungen und Cloud-Schreiben

`MainWindow.register_value_sources()` liest die bestehenden lokalen Register,
letzten lokalen Rohwerte und das Cloud-Overlay zentral und quellengetrennt.
Die Parametertabelle zeigt lokale Werte einschließlich App-/Value-Mapping wie
bisher; die zusätzliche Spalte **Cloud** zeigt den übersetzten Cloudwert.
Ohne lokalen Wert steht der Cloudwert auch unter **aktueller Wert**, während
**Rohwert (lokal)** leer (`--`) bleibt. Cloudwerte werden nicht zurück in
Modbus-Rohwerte skaliert.

`apply_cloud_rows_to_main()` benachrichtigt offene Parametereinstellungen über
`update_from_cloud_register(reg_no)`. Initialscan, Livepoll, statisches Nachladen,
Einzelread und Schreib-Readback aktualisieren die betroffene sichtbare Zeile
sofort, auch bei sortierter Tabelle. WP-Steuerung, Timer und SG-Editor erhalten
Cloud-only lädt der Parameterdialog nur auflösbare Codes des sichtbaren Blocks
über die vorhandene Snapshot-Queue. Er erzeugt keine lokalen Blockreads oder
Display-Snapshots und keinen vollständigen Cloud-Katalogscan.

Normale **Cloud schreiben**-Aktionen senden nach der bestehenden Werteingabe/
-auswahl direkt. Der zusätzliche Bestätigungsdialog entfällt. Allowlist,
Wertevalidierung, Firmware-Capture-Sperre, Sperre paralleler Schreibbefehle,
Fehlerbehandlung und automatischer Readback bleiben erhalten. Schreibtest und
Wertefinder wurden entfernt; der generische API-Debugger bleibt verfügbar.

## Alle bekannten Register lesen

Der Hauptfenster-Button bevorzugt eine aktive lokale Verbindung: Standard-
Modbus und Warmlink verwenden weiterhin ihre bisherigen Init-Controller;
Modbus Display verwendet weiterhin den Display-Reboot-Fake-Snapshot.
Auch bei gleichzeitig verbundenem Cloudgerät bleibt dieser lokale Pfad führend.

Ohne lokale Verbindung, aber mit gültiger Cloud-Verbindung und ausgewähltem
Gerät, fordert der Button alle `WARMLINK_644_DISCOVERY_CODES` an: Live, Static,
Other, Raw-Fault-Wörter und bisher nicht unterstützte Kandidaten. Bei laufendem
Polling wird derselbe Worker per `request_full_scan()` geweckt; bei gestopptem
Polling startet ein einmaliger Vollscan mit derselben Session/API-Architektur.
Es wird keine zusätzliche Discovery angefordert. Die Cloud-Leiste zeigt
`INITIAL_SCAN` und Batch-Fortschritt; HTTP läuft weiter außerhalb der GUI.

Der Vollscan klassifiziert anhand seiner frischen Antwort erneut. Ein zuvor
gültiger, nun fehlender Wert bleibt als stale im Wertcache, gilt aber nicht
weiterhin als aktuell unterstützt. Danach läuft Polling wieder mit den
aktualisierten Gruppen. Unit-/Range-Prioritäten und Skalierungen bleiben
unverändert. Ohne gültige Verbindung wird nur ein Status ins Log geschrieben;
Firmware-Capture sperrt auch diesen aktiven Cloudscan.

## Countdown im Hauptfenster

`WarmLinkCloudWorker.timing_updated` liefert unveränderliche
`CloudTimingState`-Snapshots. Zustände sind `INITIAL_SCAN`, `POLL_RUNNING`,
`STATIC_RELOAD`, `DISCOVERY`, `POLL_WAIT`, `RETRY` und `IDLE`; dazu kommen die
Startphasen. Ein Snapshot enthält Batch-Zähler, `polling_active` und für
Wartezeiten eine monotone `deadline` mit `duration`.

Nach Initial-/Livepoll einschließlich Statusabfrage beginnt das volle
eingestellte Intervall, z. B. `next_poll_at = monotonic() + 30`. Ein statischer
Reload weckt den Worker, ohne den zuvor geplanten Livepolltermin zu verschieben.
Retry verwendet die tatsächliche Backoff-Deadline des Workers.

Die schmale Hauptfenster-Leiste verwendet die Gestaltung der vorhandenen
Init-Leseleiste. Ein 250-ms-Qt-Timer zeigt Restzeit und herunterlaufenden Balken;
er führt keine Requests aus und verändert den Zeitplan nicht. HTTP-/House-
Batches zeigen ihren Fortschritt, unbekannte Fortschritte laufen unbestimmt.
Bei `IDLE` wird die Leiste ausgeblendet und der Anzeigetimer gestoppt. Der
Cloudbutton behält seine bisherigen Verbindungszustände.

## Warmlink-FC03 und Quickwrite

Bisher wurden Pending-Einträge schon beim Enqueue angelegt. `ReaderWorker`
konnte mehrere FC03-Requests aus der gemeinsamen Queue senden. Eine
FC03-Antwort enthält keine Startadresse; gleicher Slave und gleiche Wortzahl
reichten deshalb zur Zuordnung irgendeines offenen Pending-Reads.
Ein identischer alter Pending-Eintrag unterdrückte zudem legitime Readbacks.
Die Timeout-Uhr lief schon während der Wartezeit in der Sendewarteschlange.

Für `warmlink_raw` verwenden Hauptfenster, Quickwrite, manuelles
Lesen/Schreiben, Dialoge, Hintergrundpoll und Init nun den zentralen
`WarmlinkRequestScheduler`:

1. Genau ein Read darf in-flight sein. Weitere Reads bleiben im Scheduler.
2. `ReaderWorker.read_sent` startet die **Timeout-Uhr erst nach dem TX** (normale Reads 5 s, automatische Readbacks 12 s).
3. Nur der aktive, tatsächlich gesendete Request wird über Slave und
   ByteCount zugeordnet; seine bekannte Startadresse wird normal dekodiert.
4. Antwort oder Timeout beendet den Request. Der nächste Dispatch erfolgt
   über einen Qt-Timer, nach Abschluss der aktuellen Frame-Verarbeitung.
5. Nach einem Timeout bleibt die gesendete FC03-Anforderung **ungeklärt**.
   Trifft ihre späte Antwort innerhalb von **2 s** ein, wird sie verworfen;
   danach gilt eine **500-ms-Ruhephase** vor dem nächsten Read.
   Bleibt die Antwort aus, startet für **Warmlink RAW über TCP** eine kontrollierte
   Neuverbindung. Bis dahin bleibt jede weitere FC03-Anforderung gesperrt.
   Die alte TX-Queue wird gesperrt und verworfen, der alte Socket geschlossen.
   Erst nach `QThread.finished` wird ein neuer Worker mit leerem Parser und neuer
   Verbindungsgeneration gestartet. Alte Frames, TX-/Fehlersignale und
   Verbindungsstatusmeldungen können die neue Sitzung nicht mehr beeinflussen.
   Nach erfolgreichem Verbindungsaufbau wird der Scheduler zurückgesetzt;
   wartende Reads behalten ihre Prioritäten und laufen nach 500 ms Ruhe weiter.
6. Disconnect/Firmware-Capture cancelt den Scheduler; Sendefehler lassen
   keinen Request ohne Deadline dauerhaft aktiv.

Priorität: **Readback → manueller Einzelread/Quickwrite → Dialogread →
Hintergrundpoll → Init**. Ein laufender Read wird nicht abgebrochen. Nach
seiner Antwort kommt der priorisierte Readback vor den weiteren
Hintergrundreads. Queued identische alte Reads werden ersetzt; eine ältere
in-flight-Anfrage bleibt bis zu ihrer Antwort/ihrem Timeout aktiv, danach
folgt der frische Readback. Legacy-Pending-Einträge können den neuen Read
nicht unterdrücken oder seine Antwort übernehmen.

Nach adressgenauem FC16-ACK erzeugt Quickwrite einen Readback mit der benannten
Konstante `WARMLINK_READBACK_DELAY_MS = 800`. Der Scheduler reserviert den
nächsten Read-Slot während dieser Pause. R02 bleibt ein gewöhnlicher
Registerfall: Cloud 55 bedeutet 55 °C; lokal 550 ebenfalls 55 °C;
Cloud-Write 52 sendet `"52"`, Modbus-Write 52 sendet 520.

Die Wertverarbeitung bleibt im bestehenden Framepfad: `latest_regs`, Tabelle,
Decoder und offene Dialoge erhalten den dekodierten Wert. Die Standard- und
Display-Modbus-Pending-/Snapshot-Pfade bleiben erhalten. Der besondere
Register-4-MQTT-Trigger wird im Warmlink-Scheduler transportiert, erwartet
aber weiterhin keine normale Read-Response.

## Validierung

`tests/test_cloud_polling.py` prüft Gruppen, Teilupdates, Session-Wiederverwendung,
Rediscovery, manuelles Nachladen, Token-Erneuerung, Batch-Fortschritt,
Qt-Heartbeat bei langsamem Keyring, nicht modale Progresszustände, zentrale
Buttonzustände, inkrementelle Items und Quellenwechsel.

`tests/test_cloud_history_discovery_countdown.py` prüft getrennte Historien,
Cloud-only- und lokale Zeilen, identische Werte/Metadaten, alle Readback-Pfade,
tatsächliches Schließen und Neuöffnen des Dialogs, Discovery-only ohne Wert-/
Statusaufrufe, Device-Merge, fehlende Shared-Felder, Maskierung, Worker-Deadlines,
statisches Nachladen sowie Countdown ohne zusätzliche API-Aufrufe.

`tests/test_cloud_app_heartbeat.py` prüft den exakten appId-freien Payload,
POST-/Relogin-Wiederverwendung, Heartbeat→Settle→Live-Read, einen Heartbeat je
Livezyklus, isolierte andere Worker/Abfragemodi, Fehler-Fallback, Tokenwechsel
und reaktionsfähigen Stop während der echten Settle-Zeit.

`tests/test_warmlink_request_scheduler.py` verwendet echte FC03-/FC16-Frames,
den echten `ReaderWorker`-Sendepfad und die normale Hauptfenster-Dekodierung.
Prüffälle: zwei qty=1-Reads, richtige Adresszuordnung, Readback-Priorität,
Stale-Pending, 800-ms-Pause, tatsächlicher TX als Timeoutbeginn, späte Antwort
während Timeout-Ruhephase, Sendefehler, Quickwrite-Einzelread,
Write→ACK→FC03 sowie unveränderter Standard-Modbus-Pfad.

Der lokale Benchmark ist ohne Cloud-/Busverkehr reproduzierbar:

```bash
python tools/benchmark_cloud_tables.py --baseline 915da1b
```

Bei 420 Zeilen, fünf Läufen und 58 geänderten Livecodes ergab er hier im
Median **686 ms** für den früheren vollständigen Daten-Refresh und **56 ms**
für das neue Live-Update; der größte einzelne neue GUI-Batch lag im Median
bei **48 ms**. Gemessen wird die Datenansicht, nicht die gesamte Windows-GUI
oder Cloud-Latenz. Die Zahlen sind keine plattformübergreifende Zeitgarantie.

Ein realer Windows-/Wärmepumpentest dieser Implementierung steht noch aus.
Die Heartbeat-Hardwarebeobachtung oben stammt aus dem gemeldeten GL9-Test.
Mock-/Protokolltests
belegen die Read-/ACK-Zuordnung und Skalierung, nicht die tatsächliche
Antwortlatenz eines konkreten LTE-Modems.

Abschlussprüfung: `python -m pytest -q` — **433 bestanden**;
`python -m compileall -q .` und `git diff --check` erfolgreich.
Im ersten Gesamtlauf fiel ein unveränderter FC03-Timertest an seiner
530-ms-Wartegrenze aus; er bestand isoliert und der zweite vollständige Lauf
war grün. Scheduler und seine Tests wurden für den Heartbeat nicht geändert.
Der Metadaten-Audit meldet weiterhin keine belegten Unit-/Range-Konflikte.

## CSV Logger für Register 2001–2090

Der [CSV Logger](csv_logger.md) verwendet denselben `WarmLinkCloudWorker`.
`request_logger_snapshot()` stellt einen zyklusgebundenen, abbrechbaren Wunsch
in dessen Queue. Der Worker verarbeitet ihn seriell mit dem vorhandenen
API-Objekt: App-Heartbeat `23205`, bestehende interruptible Settle-Zeit und
`getDataByCode` für bestätigte Mappings des Liveblocks. Ein Logger-Wake erhält
den bestehenden normalen Polltermin. Er startet weder eine parallele
HTTP-Schleife noch Discovery oder einen 420-Code-Initialscan. Ohne laufenden
Worker verwendet der Cloud-Dialog einen einmaligen Auftrag desselben Workers,
mit der vorhandenen Session-/Token-/Keyring-Logik.

`logger_snapshot(cycle_id, rows, error)` liefert die **frische, ungemergte**
Antwort. Der CSV-Controller verwendet diese vor jedem Cache-Merge; der normale
Cloud-Dialog darf anschließend denselben Abruf ins Overlay übernehmen.
Zurückgehaltene stale Werte, Single-Reads und reguläre Pollantworten werden
nicht als neue CSV-Messung verwendet. Nur die aktuell laufende Generation
wird angenommen; verspätete/abgebrochene Aufträge werden verworfen.

Logger-Stop setzt nur das Cancel-Event dieses Wunsches. Normales Polling und
die Hauptverbindung bleiben bestehen. Stop des Cloudworkers beendet anstehende
Loggerwünsche mit einem Ergebnis statt sie unbegrenzt offen zu lassen; ein
weiterlaufender Logger kann beim nächsten Intervall erneut den zentralen
Worker verwenden. HTTP-Aufrufe laufen aus, Qt-Timer und CSV-Bedienung bleiben
responsiv.

## V0.3.3: bestätigte Fault-Reihenfolge und WarmLink-3.0.5-Kurve

Die praktisch an derselben GL9 bestätigte Reihenfolge ersetzt die frühere
verschobene Kandidaten-Zuordnung: **Fault1 → MAIN 2081, Fault2 → 2082, …,
Fault10 → 2090**. Alle zehn Hints und Resolver-Aliasse sind `confirmed`, bleiben
aber read-only. BINARY-Bitstrings und dezimale JSON-Zahlen werden als unsigned
16-Bit-Fehlerwörter übersetzt. Der Cloud-CSV-Logger erhält dadurch zehn weitere
Registerplätze (50 statt 40); fehlende/stale/cached Antworten bleiben leer.
Die älteren Abschnitte zur Kandidaten-Zuordnung beschreiben den damaligen Stand.

WarmLink Android **3.0.5 / Family 416 / Softwarecode 644** liest zusätzlich
`CP1-1`…`CP1-7` und `CP2-1`…`CP2-7`. Die 14 Codes sind Bestandteil des
Family-644-Fullscans. Für Zone 1 ist die Temperaturstruktur bestätigt:

| AT °C | Cloudcode | MAIN |
| ---: | --- | ---: |
| -20 | `CP1-1` | 1250 |
| -10 | `CP1-2` | 1251 |
| -5 | `CP1-3` | 1252 |
| 0 | `compensate_offset` | 1235 |
| +5 | `CP1-5` | 1253 |
| +10 | `CP1-6` | 1254 |
| +20 | `CP1-7` | 1255 |

`CP1-4` wird abgefragt, ist aber nicht der Mittelpunkt und bekommt keine
lokale Projektion. Zone 2 nutzt `Zone 2 Curve Offset` als 0-°C-Punkt;
`CP2-4` und alle weiteren CP2-Punkte bleiben ohne unbestätigte MAIN-Zuordnung.
Bestehende lineare Codes H36, compensate_slope/offset und R10/R11 bleiben erhalten.

Der AT-Dialog liest gezielt über dieselbe abbrechbare Snapshot-Queue wie CSV,
mit separatem Zweck und Antwortsignal. Ein Request enthält nur die benötigten
14 Codes; kein Discovery-/Initialscan und kein zusätzlicher Dauerworker.
Der bestehende API-/Token-/Keyringpfad und der normale Polltermin bleiben erhalten.
Das gezielte Lesen nutzt den vorhandenen Heartbeat-/Settlepfad, damit die mit
abgefragten T04/2014-Livewerte frisch angefordert werden. `protocalCodes` und
der dedizierte Heartbeat ohne `appId` bleiben unverändert.

`register_value_sources()` stellt zusätzlich den bereits übersetzten numerischen
Cloud-Engineeringwert bereit. Der AT-Dialog bevorzugt echte lokale Werte;
Cloud-only-Tabellenzeilen behalten ihre Cloud-Provenienz und werden nicht als
lokale Wörter ausgewertet. Neue Cloud-Overlays aktualisieren den offenen Dialog.
Cloud-only sind die sieben bestätigten AT-Punkte, lineare Kurve und H36 regulär
schreibbar, ohne experimentelle Freigabe oder zusätzliche Cloud-Rückfrage. Direkte Aufrufe
der Schreibhandler können keinen lokalen Write auslösen. Lokale Schreibpläne,
Interpolation, Display-Lesewege und bestehende Parameter-Cloud-Writes bleiben erhalten.

## Gemeinsamer Steuertransport für WP und AT

Normale Bedienfenster verwenden einen Schreibbutton pro Aktion. Die reine
Entscheidung in `core/control_transport.py` gibt aktiver lokaler Verbindung
**immer Vorrang**: Standard-Modbus, Warmlink-Modbus oder Display-Modbus →
sonst WarmLink Cloud → sonst nicht verfügbar. Ein fehlender/ungeeigneter
lokaler Pfad führt zu einer Meldung, niemals zu einem Cloud-Fallback.
Auch ein übernehmender DisplayWorker gilt als aktiver lokaler Transport.

`MainWindow.control_context()`, `control_can_read/write()`,
`control_write_register(s)()`, `control_read_blocks()` und
`control_request_snapshot()` verbinden diese Regel mit den vorhandenen
I/O-Pfaden. Lokal bleiben `send_read_request()`/`send_register_write()` und
deren Scheduler, Validierung und Displaylogik erhalten. Cloud verwendet
weiterhin die zentralen bestätigten Codes, `WarmLinkCloudCommandWorker` und
die bestehende `CloudSnapshotRequest`-Queue. Es gibt keine zusätzliche
Login-/Pollingarchitektur. Spätere Steuerdialoge sollen diese Dispatcher
ebenfalls verwenden; SG Ready verwendet den Dispatcher ebenfalls; Timer-/Silent-Timer-Editoren bleiben bei ihren vorhandenen Pfaden.

Cloud-Schreibbarkeit wird **pro Register und Aktion** geprüft:

| Aktion | Cloud-only |
| --- | --- |
| WP Ein/Aus (1011 / Power), Modus (1012 / Mode) | bestätigt schreibbar |
| WP WW-/Heiz-/Kühlsollwert (1157–1159 / R01–R03) | bestätigt schreibbar; Engineeringtemperatur |
| Silent-Anforderung (1016 Bit 1) | `hanControl`, gezieltes Ein/Aus mit frischem Ausgangswort |
| AT H36-Modus (1236) | bestätigt schreibbar |
| AT Linear (1234 und 1235) | bestätigt; geänderte Werte gemeinsam |
| AT 7-Punkt-Kurve | alle sieben Punkte bestätigt; geänderte Werte als Batch |
| SG01–SG08 | Lesen und Schreiben bestätigt; SG01 als separate Sicherheitsbarriere |
| SG Status / 8801 | Status read-only; 8801 ohne Cloud-Schreibpfad |

### Manuelle Silent-Anforderung über `hanControl`

Die WarmLink-App sendet im Mute-Mitschnitt die case-sensitive Kennung
`hanControl`. Der Desktop ordnet sie MAIN 1016 zu und liest sie im Initialscan,
im Live-Poll und über **WP-Steuerung → Werte lesen**. Der Payload für den
Schreibzugriff ist ein 16-stelliger BINARY-String mit dem niederwertigsten Bit
rechts. Die im Mitschnitt beobachteten Wörter waren `0000000000000010`
und `0000000000000000`. Bei der Abfrage akzeptiert der Desktop auch einen
unsigned JSON-Ganzzahlwert von 0 bis 65535.

Der vorhandene Silent-Schalter ändert ausschließlich **Bit 1**. Im Cloud-Modus
hält der CommandWorker die Account-Sperre über Ausgangslesung, den einzelnen
POST an `app/device/control?lang=de` und das anschließende Readback. Er
prüft das vollständige zurückgelesene Wort. Bei unverändertem Zielzustand
genügt der Sitzungswert aus der frischen Abfrage. Fehlt das Ausgangswort, ist es
ungültig oder würde der POST ein bereits gesetztes Aktionsbit auslösen,
bricht der Worker ab. Bit 0 steht im lokalen Mapping für manuelles Abtauen,
Bit 2 für manuelles Heizen. Beide bleiben ohne Cloud-Schreibpfad. Andere
Bits behalten bei einem POST ihren gelesenen Zustand. Readback-Versuche
lösen keinen weiteren Schreibrequest aus.

1016 Bit 1 ist eine manuelle Anforderung. H22 (1030) schaltet die Funktion
frei. Der Silent-Timer ist eine separate Anforderungsquelle und MAIN 2108
meldet den gebildeten Lüfter-Stummschaltstatus lokal. V3.5 nimmt die
manuelle Anforderung nach nominell acht Stunden zurück. 1016 ist vom
Backup/Restore ausgeschlossen. Der zeitgleiche Cloud-/Modbus-Abgleich
am Gerät steht aus. [Issue #216](https://github.com/dosordie/FoxAir_Control/issues/216)

### Nutzung im Web-Katalog

Der bestehende Web-Exporter übernimmt `hanControl` mit `register=1016`,
`confidence=confirmed` und `write_allowed=false` aus dem Desktop-Quellstand.
`write_allowed` betrifft allgemeine Schreibaufträge für das ganze Wort.
Die gezielte Aktion ist in den Desktop-Metadaten zusätzlich durch
`cloud_silent_bit_write=1` ausgewiesen. Für eine spätere Web-Integration
kann der Export die Desktop-Polling-Klassifizierung aus `cloud/polling.py`
verwenden: `hanControl` ist ein Livewert trotz seiner 1xxx-Adresse. Eine
Web-Schaltfläche muss den gezielten Ablauf mit Vorablesung, Schutz der
Aktionsbits und Rücklesen übernehmen.

Mehrregisteraktionen werden vor dem Senden vollständig auf Schreibfreigaben
und gültige Werte geprüft. Vier schreibbare von sieben Punkten reichen nicht.
Nur bestätigte Mappings erhalten eine Schreibfreigabe. Der vorhandene CommandWorker
verwendet `write_control_batch(device_code, commands)` für einen oder mehrere Werte.
Das Payload enthält `appId: "16"` und pro Code einen `param[]`-Eintrag mit
`deviceCode`, `protocolCode`, `value`. Es gibt einen Schreibrequest an
`app/device/control?lang=en`, ohne Endpoint-Fallback und ohne Write-Token-Replay.
Alle geschriebenen Codes werden in einem `getDataByCode`-Request gemeinsam gelesen.
Bei fehlenden/stale/abweichenden Werten folgen höchstens drei Readback-Versuche
(Settle 2 s, dann 1 s und 2 s). Kein Write-Retry und kein Rollback.

Ergebnisse unterscheiden `sent`, `api_success`, `readback_verified`,
`confirmed_codes`, `missing_codes`, `mismatched_codes`, `stale_codes` und
`sequence_complete`. GUI und Dirty-Tracking verarbeiten jedes Feld einzeln.
Frische Cloudantworten sind erforderlich; Cachewerte bestätigen keinen Write.
Der Vergleich toleriert eine halbe Registerauflösung. Nach unklarer Schreibantwort
oder Timeout liest der Worker den Zustand nach; er sendet den Batch nicht erneut.
Der Kontextguard gilt vor und nach Netzwerkaufrufen sowie vor jedem Folgeschritt.
Account-I/O wird zwischen den bestehenden Poll-, Snapshot-, Debug- und CommandWorkern
koordiniert; ein CommandWorker hält die Account-Sperre über Write und Readbacks.

Am **17.10.2026** hat der Betreiber an der GL9 alle sieben AT-Punkte einzeln
sowie einen gemeinsamen 7-fach-Write mit gemeinsamem exaktem Readback bestätigt.
Lineare AT-Steuerung, H36 und SG01–SG08 wurden ebenfalls erfolgreich getestet.
Das bestätigt weder andere Codes noch atomare Serverwrites. Ein zusätzlicher
Mainboard-Abgleich ist eine separate Nachweisstufe; Simulationen sind keine Live-Tests.

SG01 bildet eine Sicherheitsbarriere: vor Aktivierung/Moduswechsel werden alle
geänderten SG02–SG08 als Batch bestätigt; bei Deaktivierung wird zuerst SG01=0
bestätigt. Erst dann folgt der andere Schritt. Teilfehler sperren Folgeschritte.


WP liest gezielt Power, Mode, ModeState, R01/R02/R03, H36, 2014,
T01/T02/T08/T04 und T39. AT behält seinen bisherigen gezielten Read mit
14 Codes. Beide nutzen denselben Worker-/Heartbeatpfad wie die bestehenden
Snapshots, mit getrenntem Zweck `wp_control`/`at_compensation`. Autorefresh
stellt höchstens einen eigenen Auftrag gleichzeitig ein; kein Fullscan und
kein Backlog. Neue Cloudwerte aktualisieren offene Dialoge über
`register_value_sources()` und `_notify_cloud_register_update()`.

Echte lokale Werte haben in WP und AT nur bei einem aktuell aktiven lokalen
`control_transport()` Vorrang. Nach lokalem Disconnect verwenden die Dialoge
Cloudwerte, auch wenn `latest_regs`/`last_values` noch lokale Werte enthalten.
Die Caches bleiben erhalten; nach Reconnect haben lokale Werte wieder Vorrang.
Cloudzahlen werden nicht nochmals als
Modbuswörter skaliert: raw 420 entspricht Cloud `42.0`. WP zeigt cloud-only
Ein/Aus explizit aus Power/1011, ohne ein Mapping für 2011 zu erfinden. 2013
bleibt unbekannt; 2014 und die R01–R03-Sollwerte bleiben getrennt.

Cloud-Schreibbuttons in WP, AT, SG und Registertabelle starten nach der Werteingabe
direkt. Lokale Bestätigungen bleiben erhalten und an den gewählten Transport gebunden.
Der CommandWorker prüft die Cloudidentität vor und nach Credential-Laden/Login und
jedem Netzwerkaufruf. Veraltete Antworten gelangen nicht ins neu gewählte Gerät.
Laufende inkompatible Aufträge und Firmware-Capture sperren die Aktion.

AT und SG zeigen beim Öffnen Cachewerte und laden anschließend automatisch einen
gezielten Cloud-Snapshot. Die Parametereinstellungen laden nur bekannte Codes des
sichtbaren Blocks und laden beim Blockwechsel nach. Ein ausstehender Auftrag wird
nicht dupliziert; aktuelle Block-Snapshots werden kurz wiederverwendet. Geschlossene
Dialoge und alte Geräte-/Accountgenerationen verwerfen verspätete Antworten.

Der Störungsdecoder lädt beim Öffnen, manuell und beim Polling gemeinsam
`O01~023` (2019) und `Fault1`…`Fault10` (2081…2090). 16-stellige BINARY-Wörter
und Dezimalzahlen werden als uint16 interpretiert, 0 bleibt gültig. 2019 Bit 10
steuert die Sammelstörung; vorhandene Klartextkataloge dekodieren die Fehlerbits.
Fehlende/unsupported Werte bleiben unbekannt; die Anzeige meldet **Daten unvollständig**
statt Fehlerfreiheit. Cloud-only ignoriert alte lokale Werte, aktive lokale
Verbindungen behalten ihre etablierte Priorität. Die Fehlerhistorien-API bleibt getrennt.

Im Cloud-Dialog entfallen Schreibtest und Wertefinder samt exklusiven Helfern,
Signalen und Threadverwaltung. Mapping-Kandidaten exportieren bekannte Mappings
und reguläre Daten ohne heuristische Treffer. Anmeldung, Gerätewahl, Polling,
Cloud ↔ Lokal, CSV/JSON, SIM und der generische API-Debugger bleiben erhalten.

Ein Doppelklick auf ein Gerät wählt es zunächst über den bestehenden
Auswahlpfad und fragt anschließend nach dem Pollingstart. **Ja** verwendet
denselben `_start_worker(poll_once=False, just_login=False)`-Pfad wie der
Startbutton, mit vorhandenem Token, Gerätecache und Initial-/Static-/Live-
Logik. **Nein** lässt das Gerät ausgewählt. Während ein Worker läuft,
ändern weder einfacher Tabellenklick noch Doppelklick oder ComboBox die
aktive Session; ein zweiter Start wird verhindert. Ein anderes Gerät kann
erst nach Stoppen des Pollings ausgewählt werden.


## Automatischer LTE-Readback nach FC16-ACK

Ein passendes FC16-ACK plant den Quickwrite-Readback mit **800 ms Settle-Zeit**
ein. Sein Scheduler-Slot bleibt vor Hintergrundreads reserviert; ein bereits
laufender FC03 wird zunächst abgeschlossen. Der Readback-Timeout beträgt gezielt
**12 s**, normale LTE-Reads bleiben bei **5 s**. Beide Werte sind konservative
Transportparameter und noch durch Latenzmessungen am realen LTE-Gerät zu prüfen.

Die einzige Deadline gehört dem Scheduler und startet bei `ReaderWorker.read_sent`,
nicht bei Enqueue/Dispatch. Der ältere Pending-Wallclock-Check kann diesen
Request nicht vorzeitig beenden. Logs enthalten ACK, Queue, tatsächliches TX,
RX bzw. Timeout mit Laufzeit sowie das Verwerfen einer späten Antwort.
Sendefehler vor TX hinterlassen keinen blockierten, unbeantworteten Request.
Nach einem tatsächlichen Timeout schützt die oben beschriebene Sperre vor einer
falschen Zuordnung. Bei vollständig verlorener Antwort ersetzt die automatische
TCP-Neuverbindung den ungeklärten Stream. Es gibt keinen automatischen Read-Retry
auf einem ungeklärten RTU-Stream und keine Wiederholung alter Writes.
Standard-/Display-Modbus verwenden weiterhin ihre bisherigen Lesewege.

Noch erforderlich: echte LTE-Messung von ACK→TX→RX sowie optionaler zusätzlicher
Mainboard-Abgleich. Die neue Dialogbedienung, SG01-Fehlerbarrieren und partielle
Cloudantworten sollten zusätzlich an der GL9 geprüft werden.


### Begrenzte automatische Wiederherstellung bei verlorener FC03-Antwort

Die Neuverbindung verwendet dieselben Verbindungseinstellungen und denselben
`ReaderWorker`-Lebenszyklus wie eine normale lokale Verbindung. Die Oberfläche
blockiert weder für Socket-I/O noch für das Thread-Ende. Ein `wait(0)`-Probeaufruf
prüft den nativen Thread-Abschluss ohne Wartezeit; bei noch laufendem Cleanup
folgt ein neuer Qt-Timer-Tick. Der alte Worker muss
vollständig beendet sein, bevor ein neuer verbindet. Das normale konfigurierte
Hintergrund-Polling startet nach erfolgreicher Verbindung wieder; bereits im
Scheduler wartende Reads bleiben erhalten. Der ursprünglich abgelaufene Read
wird nicht nachträglich als erfolgreich gemeldet und nicht blind erneut gesendet.
Ausstehende Write-ACKs und alte Worker-Queues werden verworfen; Writes werden
niemals automatisch wiederholt.

Pro Folge fehlgeschlagener Reads gibt es höchstens **drei automatische
Verbindungsversuche** mit **1 / 2 / 4 s** Abstand. Erst eine gültig zugeordnete
FC03-Antwort oder ein expliziter manueller Verbindungsaufbau setzt das Budget
zurück. Ein TCP-Connect allein genügt dafür nicht. Bei ausgeschöpftem Budget
wird sauber getrennt und eine sichtbare Fehlermeldung ausgegeben, statt weiterhin
Reads in einer gesperrten Sitzung zu sammeln.

Manuelles Trennen, Backend-/Verbindungseinstellungswechsel, Firmware-Capture und
Schließen der Anwendung verhindern weitere automatische Versuche. Einstellungen
werden auch nach dem TCP-Verbindungsaufbau nochmals geprüft. Beim Schließen
wartet die Anwendung über das Finished-Signal auf das Thread-Ende, ohne die GUI
zu blockieren. Standard-/Display-Modbus erhalten keine neue Reconnect-Logik.
Serielle Warmlink-Verbindungen werden ebenfalls nicht automatisch neu geöffnet,
da ein lokales COM-Reopen keine neue entfernte RTU-Sitzung nachweist.

`tests/test_warmlink_recovery.py` prüft mit echten Qt-Threads und simulierten
TCP-Streams: vollständig verlorene Hintergrund-/Readback-Antworten, Wiederanlauf
wartender Reads und des Hintergrund-Pollings, alte Antworten während und nach
Socket-Schließung, kaputte/fremde Frames, Thread-Ende vor Neuverbindung,
Verbindungsfehler und Versuchslimit, Schutz vor Write-Replay sowie manuelles
Trennen, Einstellungswechsel, Capture und App-Ende. Diese Simulationen ersetzen
keinen realen LTE-Latenz- oder Gateway-Test.
