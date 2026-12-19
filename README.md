# LedaControl

Passive Überwachung einer **LEDA Ledatronic LT3: CAN-Bus → Raspberry Pi → MQTT → Home Assistant.**

**Nur lesend** – es wird nie auf den CAN-Bus gesendet.

> [!NOTE]
> Since Leda fireplaces and the Ledatronic controller are primarily sold in German-speaking countries, this documentation is in German. Feel free to use a translator or open an issue in English if you have questions.

## Motivation

Ich betreibe seit 2020 eine ziemlich umfangreiche Home Assistant Installation und schreibe unter **https://fricklr.com** auch regelmäßig darüber. Was mich immer gestört hat, war, dass ich die LEDA Ledatronic Abbrandsteuerung des Kamins nicht in Home Assistant hatte. Man hat hier ein recht intelligentes System für eine automatische Steuerung der Luftklappe, Ladung des Pufferspeichers mit der LEDA KS04 Komplettstation, aber keine Verbindung zu Home Assistant. 

LEDA bietet mittlerweile eine WIFI-Version der Ledatronic und wohl auch ein Wifi-Modul, aber warum nicht mal selbst am CAN-Bus lauschen? Mit ein paar Abbränden, mitschneiden der Bus-Kommunikation und vergleich mit dem Display, den Links in den Quellen und KI-Unterstützung, konnte ich eine Lösung für einen Raspberry Pi realisieren. Sie kommt mit Hardware aus, die (ohne Raspi) unter 30 Euro kostet und ihre Daten per MQTT an Home Assistant sendet.

Mit einem Typ-K Thermoelement an einem ESP8266 (ESPHome) in der Position des Werks-Temperaturfühlers, konnte ich auch die Brennraumtemperatur kalibrieren. Brennraumtemperatur ist hier etwas irreführend, da der Temperaturfühler (zumindest bei einem LEDA Sera Kamineinsatz), hinter den Umlenksteinen im Abgasstrom sitzt und damit die Abgastemperatur und nicht die eigentliche Brennraumtemperatur misst.

Mit den Daten in Home Assistant, kann man dann auch die Parameter der Abbrandsteuerung in der Ledatronic optimieren und für einen optimalen Abbrand anpassen. Die Daten können auch genutzt werden, um z. B. eine andere Heizung, Wärmepumpe etc. zu steuern.

## Notwendige Hardware (Amazon Affiliate Links *)

- **[USB-CAN-Bus-Adapter](https://link.amazon/B08vSsRvb)**
- **[Bus-Weiche](https://link.amazon/B00tVf8I7)**
- **[Bus-Kabel/Verlängerung](https://link.amazon/B08bMyN3f)** je nach bedarf. Zum Anschluss sind auf jeden Fall 2 dieser Kabel notwendig.
- **[Raspberry-Pi](https://link.amazon/B03IxPx5B)** (Model 3 ist ausreichend). Es kann aber grundsätzlich auch mit einem PC/Mac genutzt werden, sofern das die Verkabelungssituation zulässt. Der Installer ist für PiOS (Raspberry) ausgelegt.

Man kann auch andere USB-CAN-Adapter benutzen. Ich habe mit dem oben gelisteten DSD TECH SH-C30A USB-CAN-Bus-Adapter, immer gute Erfahrungen hinsichtlich Kompatibilität (PiOS, Linux, macOS, Windows) und Haltbarkeit gemacht.

## Anschluss an den LEDA-CAN-Bus

Die Verbindung zwischen Ledatronic und Display bzw, der LEDA-Komplettstation KS04 erfolgt über ein einfaches RJ12 Kabel mit Vollbelegung (6P6C), welches (je nach Länge) für wenige Euro zu haben ist. Man steckt den Y-Adapter (Busweiche) dazwischen und hat damit einen weiteren Ausgang für den CAN-Bus. Wie es angesteckt wird ist egal, da der Y-Adapter immer alle Adern parallel verbindet.

Bei dem Kabel, das den Leda-Bus mit dem CAN-Bus-Adapter verbindet, muss ein Stecker abgeschnitten und die 6 Adern freigelegt werden. Hier muss man sorgfältig arbeiten, damit beim Abisolieren des Mantels die Adern nicht beschädigt oder angeschnitten werden. Man tastet sich am besten mit einem Cutter vorsichtig vor (oder hat ein passendes Abisolierwerkzeug).

> [!WARNING]
>Normalerweise sind die Aderfarben standardisiert. Maßgeblich ist aber die Reihenfolge am RJ-12-Stecker! Ich zeige die Draufsicht auf den Stecker (Verriegelungsclip unten!).

Es werden nur die Adern 2, 3 und 4 benötigt. Die anderen Adern müssen isoliert werden, damit keine Kurzschlüsse entstehen! Details: [docs/can-erkenntnisse.md](docs/can-erkenntnisse.md).

Die Adern des RJ12-Kabels werden wie folgt mit dem USB-CAN-Bus-Adapter verbunden:

- 2 -> CAN-H
- 3 -> CAN-L
- 4 -> GND

![Anschluss-Schema](img/leda-can-bus-verkabelung-pin-belegung.jpeg)

Wenn ihr den selben CAN-Bus-Adapter nutzt, bleiben die beiden DIP-Schalter am Adapter OBEN (off). Der CAN-Bus er LEDA-Steuerung ist bereits terminiert.

## Aufbau

```
LT3 --RJ12/CAN--> USB-CAN-Adapter (candleLight) --> Raspberry Pi (can0, listen-only)
                                                      ├─ ledatronic-mqtt   → MQTT-Broker → Home Assistant (Discovery)
                                                      └─ ledatronic-logger → /var/log/ledatronic/can_YYYY-MM-DD.csv
```

| Pfad | Inhalt |
|------|--------|
| `src/ledatronic_mqtt.py` | Dekodierer + MQTT-Publisher inkl. HA-Discovery |
| `tools/ledatronic_logger.py` | Roh-Logger (CSV, Tagesdateien, Aufbewahrung 90 Tage). Dieser lauscht auf dem CAN-Bus und schreibt die Daten in eine CSV-Datei |
| `tools/ledatronic_seed_params.py` | Einmalig: Parameterliste (0x280) aus dem Log nach MQTT laden |
| `systemd/` | `ledatronic-can0` (Interface, listen-only), `-logger`, `-mqtt` Damit der Logger automatisch nach einem Neustart des Raspberr Pi startet |
| `config/ledatronic.env.example` | Konfig-Vorlage. Diese muss in ledatronic.env umbenannt und den eigenen MQTT-Zugangsdaten ausgefüllt werden. |
| `docs/can-erkenntnisse.md` | Frames, Bytes, Quellen |
| `install.sh` | Installation (abgeleitet vom Ist-Zustand) |

## Installation
```bash
git clone https://github.com/nachbelichtet/LedaControl && cd LedaControl
sudo ./install.sh
sudoedit /etc/ledatronic/ledatronic.env   # MQTT-Zugang eintragen
sudo systemctl restart ledatronic-mqtt
```
Abhängigkeiten: `python3-can` (4.5), `python3-paho-mqtt` (2.1). Installationsort auf dem Pi: Code `/opt/ledatronic/`, Konfig `/etc/ledatronic/ledatronic.env` (root, 600), Logs `/var/log/ledatronic/`. Die Dienste laufen als `DynamicUser` mit Systemhärtung.

## MQTT / Home Assistant
Basis-Topic `ledatronic/` (retained), Verfügbarkeit `ledatronic/status` (offline nach 60 s ohne Frames). HA-Discovery unter `homeassistant/…`, Gerät „LEDA Ledatronic“.

Das ist[eine genaue Liste der verfügbaren Parameter, Bus-Adressen etc. ](docs/can-erkenntnisse.md)

| Topic | Entität |
|-------|---------|
| `puffer_oben`, `puffer_unten`, `vorlauf`, `brennraum` | Temperaturen °C |
| `pumpe`, `klappe_soll`, `klappe_ist` | % |
| `betriebszustand`, `status_raw`, `alarm`, `schaltausgang`, `tuer` | Zustand / Diagnose |
| `anheiz_max`, `heizfehler_art` | abgeleitet |
| `stunden_heizbetrieb`, `anzahl_abbraende`, `anzahl_heizfehler` | Zähler (Diagnose) |
| `param/<key>`, `parameter/json`, `parameter/aenderung` | Fachmann-Parameter (0x280) und Änderungsereignisse |

![LedaControl in Home Assistant](./img/ledatronic_home-assistant.png)

![Weitere Paramenter in Home Assistant](./img/ledatronic_home-assistant2.png)

## Roadmap

- 0x281 B5/B6 (Alarm/Schaltausgang) mit echten Ereignissen prüfen.
- Restliche 0x280-Parameter durch gezielte Einstellungsänderungen zuordnen.

## Quellen

- <https://gist.github.com/fake666/1915ce1d9839e1c86afe006a3e30c906>
- <https://gist.github.com/ESDN83/e28d90aa6f2de09278393510d47b7fa0>
- <https://gist.github.com/JavanXD/696d026ef202a7d6455ed4745df63e39>
- <https://www.manualslib.de/manual/596263/Leda-Ledatronic-Wifi.html?page=29>
- ESPHome-LUC2-Projekt nutzt andere IDs (0x28A).
- Die Gists beschreiben den TCP-Stream des LT3-WLAN, nicht CAN; Übertragbarkeit nur teilweise gegeben.


## Haftungsausschluss & Markenhinweis

> [!WARNING]
> **Inoffizielles Projekt:** Dieses Projekt steht in keinerlei Verbindung zur LEDA Werk GmbH & Co. KG und wird von dieser weder unterstützt noch autorisiert. „LEDA“ und „Ledatronic“ sind geschützte Marken des jeweiligen Herstellers und werden hier ausschließlich zur Identifikation der kompatiblen Hardware verwendet.
>
> **Nutzung auf eigenes Risiko:** Auch wenn die Software ausschließlich lesend (*listen-only*) arbeitet, erfolgt der physische Anschluss an den CAN-Bus einer Feuerungsanlage auf eigene Gefahr. Falsche Verkabelung (z. B. Kurzschluss der +12 V-Leitung) oder fehlerhafte Hardware kann die Steuerung beschädigen und zum Verlust von Garantie- oder Gewährleistungsansprüchen führen. Es wird keinerlei Haftung für Sach-, Personen- oder Folgeschäden übernommen.



* Als Amazon-Partner verdiene ich an qualifizierten Verkäufen.
