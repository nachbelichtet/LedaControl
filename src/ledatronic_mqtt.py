#!/usr/bin/env python3
"""LEDA Ledatronic: CAN-Bus (SocketCAN, nur lesend) -> MQTT mit Home-Assistant-Discovery.

Es wird NIEMALS auf den Bus gesendet: can0 laeuft im Kernel im listen-only-Modus,
und dieses Skript ruft nirgends bus.send() auf.
"""
import json
import logging
import os
import signal
import sys
import threading
import time

import can
import paho.mqtt.client as mqtt

HOST = os.environ.get("MQTT_HOST", "127.0.0.1")
PORT = int(os.environ.get("MQTT_PORT", "1883"))
USER = os.environ.get("MQTT_USER") or None
PASSWORD = os.environ.get("MQTT_PASSWORD") or None
CHANNEL = os.environ.get("CAN_CHANNEL", "can0")
BASE = os.environ.get("MQTT_BASE", "ledatronic")
DISC = os.environ.get("MQTT_DISCOVERY_PREFIX", "homeassistant")
STALE_S = int(os.environ.get("STALE_SECONDS", "60"))   # kein Frame -> "nicht verfuegbar"

AVAIL = f"{BASE}/status"
log = logging.getLogger("ledatronic")

# key, Name, Einheit, device_class, state_class, Entity-Kategorie
SENSORS = [
    ("puffer_oben",   "Puffer oben",    "°C", "temperature", "measurement", None),
    ("puffer_unten",  "Puffer unten",   "°C", "temperature", "measurement", None),
    ("vorlauf",       "Vorlauf",        "°C", "temperature", "measurement", None),
    ("brennraum",     "Brennraum",      "°C", "temperature", "measurement", None),
    # 0x288 b4 = Pumpenleistung KS04 in % (Register 544; am Abbrand 28.11.2026 21:23 bestaetigt)
    ("pumpe",         "Pumpe KS04",      "%", None,          "measurement", None),
    ("klappe_soll",   "Luftklappe Soll", "%", None,          "measurement", None),
    ("klappe_ist",    "Luftklappe Ist",  "%", None,          "measurement", None),
    ("status_raw",    "Status (roh)",   None, None,          None,          "diagnostic"),
    ("betriebszustand", "Betriebszustand", None, None,       None,          None),
    # Abgeleitet: Hoechste Brennraumtemperatur seit dem letzten Tuerschliessen und Art des Heizfehlers
    ("anheiz_max",      "Max. Brennraum seit Türschließen", "°C", "temperature", "measurement", None),
    ("heizfehler_art",  "Heizfehler Ursache", None, None, None, None),
    # 0x281 b5 / b6 nach Modbus-Registern 505 / 506 (Zuordnung noch ohne Ereignis bestaetigt)
    ("alarm",           "Alarmmeldung", None, None, None, "diagnostic"),
    ("schaltausgang",   "Schaltausgang", None, None, None, "diagnostic"),
    # 0x283 = Zaehlerstaende der Fachmann-Infoseite (am Display bestaetigt, 28.11.2026):
    # b1:b2 Stunden Heizbetrieb (1235), b3:b4 Anzahl Abbraende (0), b5:b6 Anzahl Heizfehler (413)
    ("stunden_heizbetrieb", "Betriebsstunden Heizbetrieb", "h", None, "total_increasing", "diagnostic"),
    ("anzahl_abbraende",    "Anzahl Abbrände",             None, None, "total_increasing", "diagnostic"),
    ("anzahl_heizfehler",   "Anzahl Heizfehler",           None, None, "total_increasing", "diagnostic"),
]

# 0x281 Byte 4: Bit 7 (0x80) = Tuer offen (am Display getestet); Bits 0-6 = Zustandscode.
# Quelle: LEDA-Modbus-TCP-Register 504 "Betriebsphase" (Anleitung 4.3): 0,1 Bereit; 2,3 Anheizen;
# 4 Heizbetrieb; 7,8 Grundglut; 97 Anheizfehler; 99 Sensorfehler; 226 Tuer auf (= 0x62 | 0x80).
# (Die Gists fuehren 3 faelschlich als Heizbetrieb.) Die 0x281-Bytes folgen der Register-Reihenfolge
# 501..509: b0:b1 Brennraum, b2 Klappe Ist, b3 Soll, b4 Betriebsphase, b5 Alarm, b6 Schaltausgang, b7 Version.
# Am Display bestaetigt (28.11.2026): 0x02 Anheizen, 0x61 Heizfehler, 0xe2 Tuer offen.
# Noch NICHT am Display bestaetigt: 0 Bereit, 4 Heizbetrieb, 7/8 Grundglut, 0x63 Sensorfehler.
# 0x01 tritt nur ~1 s nach dem Schliessen der Tuer auf (Uebergang) -> Zustand unveraendert lassen.
STATES = {0x00: "Bereit", 0x02: "Anheizen", 0x03: "Anheizen", 0x04: "Heizbetrieb",
          0x07: "Grundglut", 0x08: "Grundglut", 0x61: "Heizfehler", 0x62: "Tür offen",
          0x63: "Sensorfehler"}
# 0x281 Byte 5 = Alarmmeldung (Register 505), bisher nur 0 beobachtet
ALARME = {0: "Kein Alarm", 1: "Temperaturfühler", 2: "Motor/Motorposition",
          3: "Temperaturfühler und Motor", 16: "Überlast", 18: "Überlast und Motor",
          32: "Spannungsversorgung"}

# --- Fachmann-Parameter (0x280) -------------------------------------------------------------
# Die Steuerung sendet bei jedem Speichern im Fachmann-Menue 13 Frames (b0 = Index 00..0c, b7 = 0x26).
# Je Frame drei 16-Bit-Woerter little endian: (b1:b2), (b3:b4), (b5:b6)  ->  39 Woerter.
# Zuordnung (Frame, Wort) -> Parameter; nur Woerter, deren Wert im Display-Menue bzw. durch
# Aenderungstest bestaetigt wurde, tragen einen Namen. Alle anderen werden roh veroeffentlicht.
PARAM_BASE = f"{BASE}/param"
PARAM_JSON = f"{BASE}/parameter/json"
PARAM_EVENT = f"{BASE}/parameter/aenderung"
PARAM_FRAMES = 13
PARAMS_NAMED = {
    (0x02, 0): ("temp_anhzf",    "Temp.Anhzf.",   "°C"),
    (0x03, 0): ("anheizzeit",    "Anheizzeit",    "min"),
    (0x03, 2): ("nachlf_grglt",  "Nachlf-Grglt",  "min"),
    (0x06, 0): ("mot_nachl_gl",  "Mot.Nachl.Gl",  "%"),
    (0x06, 1): ("regelkennlin",  "Regelkennlin",  None),
    (0x06, 2): ("regelkor_kl",   "Regelkor.Kl.",  None),
    (0x07, 0): ("mot_kaltstrt",  "Mot_KaltStrt",  "%"),
    (0x07, 1): ("mot_warmstrt",  "Mot_WarmStrt",  "%"),
    (0x07, 2): ("thermk_offs",   "ThermK-Offs",   None),
    (0x08, 0): ("thermk_slope",  "ThermK-Slope",  None),
    # Fachmann-Menue Seite 2 (Foto 28.11.2026): Werte 250 / 10 / 260 / 50 stehen in diesen Woertern
    (0x0A, 1): ("t_schw_klapp",  "T.Schw.Klapp",  "°C"),
    (0x0B, 1): ("nachl_rauchs",  "Nachl.Rauchs.", None),
    (0x0C, 0): ("t_schw_hzgskl", "T.Schw.Hzgskl.", "°C"),
    (0x0C, 1): ("t_schw_lueftg", "T.Schw.Lüftg.", "°C"),
}
# Nur Vermutungen (Wert passt zur Werkseinstellung laut Montageanleitung), im Namen markiert.
PARAMS_GUESS = {
    (0x01, 1): "vermutl. T.Schw.Kaltst", (0x01, 2): "vermutl. T.Schw.Voll",
    (0x02, 2): "vermutl. T.Grundgl.unt", (0x03, 1): "vermutl. Nachl.Anheizf",
    (0x04, 0): "vermutl. Motor.Anheizen", (0x05, 1): "vermutl. Drossel-Volll",
    (0x05, 2): "vermutl. Mot.Anhzfehler", (0x08, 1): "vermutl. Motor.Teillast",
}


def param_key(frame, word):
    named = PARAMS_NAMED.get((frame, word))
    return named[0] if named else f"f{frame:02x}w{word}"


def decode_params(frames):
    """frames: {index: 8 Datenbytes} mit allen 13 Indizes -> {key: Wert} (39 Eintraege)."""
    out = {}
    for frame in range(PARAM_FRAMES):
        d = frames[frame]
        for word in range(3):
            out[param_key(frame, word)] = d[1 + 2 * word] | (d[2 + 2 * word] << 8)
    return out


# Heizfehler-Einordnung (Vorgabe des Betreibers): Nach dem Tuerschliessen muss der Brennraum mindestens
# FEUER_MIN erreichen, damit ein Heizfehler als echter Abbrandfehler gilt; darunter war nie ein Feuer da
# (Reinigen, Holz aufschichten ...). Wert in Grad der angezeigten Brennraumtemperatur (siehe Kalibrierung).
FEUER_MIN = float(os.environ.get("HEIZFEHLER_FEUER_MIN", "80"))
ART_NONE = "Kein Heizfehler"
ART_NOFIRE = "Kein Feuer (Türzyklus)"
ART_FAIL = "Abbrandfehler"
ART_UNKNOWN = "Unbekannt"
peak = None             # hoechste Brennraumtemperatur seit dem letzten Tuerschliessen
prev_code = None        # letzter Zustandscode (ohne Tuer offen / Uebergang 0x01)
fehler_art = ART_NONE

state = {}              # key -> letzter Wert
last_pub = {}           # key -> (Wert, Zeit)
last_frame = 0.0
lock = threading.Lock()
stop = threading.Event()
param_frames = {}       # Index -> Daten, waehrend eine Liste eintrifft
param_t = 0.0
last_params = {}        # zuletzt bekannte Parameter (aus MQTT-retained wiederhergestellt)


def make_client():
    try:
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="ledatronic-can")
    except AttributeError:                       # paho 1.x
        c = mqtt.Client(client_id="ledatronic-can")
    if USER:
        c.username_pw_set(USER, PASSWORD)
    c.will_set(AVAIL, "offline", qos=1, retain=True)
    c.reconnect_delay_set(min_delay=1, max_delay=60)
    return c


def discovery(c):
    dev = {"identifiers": ["ledatronic_lt3"], "name": "LEDA Ledatronic",
           "manufacturer": "LEDA", "model": "Ledatronic LT3"}
    for key, name, unit, dclass, sclass, cat in SENSORS:
        cfg = {
            "name": name, "unique_id": f"ledatronic_{key}",
            "state_topic": f"{BASE}/{key}",
            "availability_topic": AVAIL, "device": dev,
        }
        if unit: cfg["unit_of_measurement"] = unit
        if dclass: cfg["device_class"] = dclass
        if sclass: cfg["state_class"] = sclass
        if cat: cfg["entity_category"] = cat
        c.publish(f"{DISC}/sensor/ledatronic/{key}/config", json.dumps(cfg), qos=1, retain=True)
    # Tuerkontakt: 0x281 Byte 4, Bit 7 (0x80) = Tuer offen (Test 28.11.2026: e2 offen; 01/02 zu)
    door = {"name": "Tür", "unique_id": "ledatronic_tuer", "device_class": "door",
            "state_topic": f"{BASE}/tuer", "payload_on": "ON", "payload_off": "OFF",
            "availability_topic": AVAIL, "device": dev}
    c.publish(f"{DISC}/binary_sensor/ledatronic/tuer/config", json.dumps(door), qos=1, retain=True)
    # Fachmann-Parameter als Diagnose-Entitaeten. Ohne availability_topic: der zuletzt bekannte Wert
    # bleibt sichtbar, auch wenn der Bus gerade schweigt. Rohwoerter sind standardmaessig deaktiviert.
    for frame in range(PARAM_FRAMES):
        for word in range(3):
            key = param_key(frame, word)
            named = PARAMS_NAMED.get((frame, word))
            if named:
                name, unit = f"Parameter {named[1]}", named[2]
            else:
                guess = PARAMS_GUESS.get((frame, word))
                name = f"Parameter f{frame:02x}.w{word}" + (f" ({guess})" if guess else "")
                unit = None
            cfg = {"name": name, "unique_id": f"ledatronic_param_{key}",
                   "state_topic": f"{PARAM_BASE}/{key}", "device": dev,
                   "entity_category": "diagnostic"}
            if unit: cfg["unit_of_measurement"] = unit
            if not named: cfg["enabled_by_default"] = False
            c.publish(f"{DISC}/sensor/ledatronic/param_{key}/config", json.dumps(cfg), qos=1, retain=True)


def on_connect(c, userdata, flags, rc, *args):
    code = getattr(rc, "value", rc)
    if code != 0:
        log.error("MQTT-Verbindung abgelehnt: %s", rc)
        return
    log.info("MQTT verbunden")
    discovery(c)
    c.publish(AVAIL, "online", qos=1, retain=True)
    c.subscribe(PARAM_JSON, qos=1)                # retained Parameterliste -> last_params
    with lock:
        last_pub.clear()                          # nach Reconnect alles neu senden


def on_message(c, userdata, msg):
    """Stellt nach einem Neustart den zuletzt bekannten Parameterstand aus MQTT wieder her."""
    if msg.topic != PARAM_JSON:
        return
    try:
        data = json.loads(msg.payload)
    except ValueError:
        return
    with lock:
        if not last_params and isinstance(data, dict):
            last_params.update(data)


def publish_params(c, values):
    """Veroeffentlicht alle Parameter (retained) und meldet Aenderungen gegenueber dem letzten Stand."""
    with lock:
        old = dict(last_params)
        last_params.clear()
        last_params.update(values)
    for key, val in values.items():
        c.publish(f"{PARAM_BASE}/{key}", str(val), qos=1, retain=True)
    c.publish(PARAM_JSON, json.dumps(values, sort_keys=True), qos=1, retain=True)
    changes = {k: [old[k], v] for k, v in values.items() if k in old and old[k] != v}
    if changes:
        log.info("Parameter geaendert: %s", changes)
        c.publish(PARAM_EVENT, json.dumps({"zeit": time.strftime("%Y-%m-%d %H:%M:%S"),
                                           "aenderungen": changes}), qos=1)
    elif not old:
        log.info("Parameterliste empfangen (kein Vorgaengerstand bekannt)")


def collect_param(c, msg):
    """Sammelt die 13 Frames einer Parameterliste; veroeffentlicht, sobald sie vollstaendig ist."""
    global param_t
    d = bytes(msg.data)
    if len(d) < 8 or d[7] != 0x26 or d[0] >= PARAM_FRAMES:
        return
    now = time.time()
    if now - param_t > 2.0:                        # neue Liste beginnt
        param_frames.clear()
    param_t = now
    param_frames[d[0]] = d
    if len(param_frames) == PARAM_FRAMES:
        values = decode_params(dict(param_frames))
        param_frames.clear()
        publish_params(c, values)


def publish(c, key, value):
    """Veroeffentlicht bei Aenderung sofort, sonst alle 5 min als Lebenszeichen."""
    now = time.time()
    with lock:
        prev = last_pub.get(key)
        if prev and prev[0] == value and now - prev[1] < 300:
            return
        last_pub[key] = (value, now)
    c.publish(f"{BASE}/{key}", str(value), qos=0, retain=True)


def plausible_temp(v):
    return 0 <= v <= 150


def classify_heizfehler(c, d, brenn):
    """Merkt die Hoechsttemperatur seit dem Tuerschliessen und ordnet einen Heizfehler ein."""
    global peak, prev_code, fehler_art
    door = bool(d[4] & 0x80)
    code = d[4] & 0x7F
    if door:                                   # Tuer offen: neue Beobachtung beginnt
        peak = None
        fehler_art = ART_NONE
        publish(c, "heizfehler_art", fehler_art)
        return
    peak = brenn if peak is None else max(peak, brenn)
    publish(c, "anheiz_max", peak)
    if code == 0x01:                           # Uebergang direkt nach dem Schliessen
        return
    if code == 0x61:                           # Heizfehler
        if prev_code in (0x02, 0x03):          # beobachteter Wechsel Anheizen -> Heizfehler
            fehler_art = ART_FAIL if peak >= FEUER_MIN else ART_NOFIRE
        elif prev_code != 0x61:                # Dienst startete mitten im Heizfehler
            fehler_art = ART_UNKNOWN
    else:
        fehler_art = ART_NONE
    prev_code = code
    publish(c, "heizfehler_art", fehler_art)


def decode(c, msg):
    d = msg.data
    if msg.is_error_frame or msg.is_remote_frame or len(d) < 8:
        return
    if msg.arbitration_id == 0x288:
        for key, idx in (("puffer_oben", 1), ("puffer_unten", 2), ("vorlauf", 3)):
            if plausible_temp(d[idx]):
                publish(c, key, d[idx])
        if d[4] <= 100:
            publish(c, "pumpe", d[4])
    elif msg.arbitration_id == 0x281:
        # Brennraum: 16 Bit little endian (b1:b0), bis ~1000 °C (bisher nur < 256 beobachtet, b1 = 0)
        brenn = d[0] | (d[1] << 8)
        if 0 <= brenn <= 1200:
            publish(c, "brennraum", brenn)
        if d[2] <= 100:
            publish(c, "klappe_ist", d[2])
        if d[3] <= 100:
            publish(c, "klappe_soll", d[3])
        publish(c, "status_raw", f"{d[4]:02x}")
        publish(c, "alarm", ALARME.get(d[5], f"Unbekannt ({d[5]})"))
        publish(c, "schaltausgang", "An" if d[6] else "Aus")
        publish(c, "tuer", "ON" if d[4] & 0x80 else "OFF")
        code = d[4] & 0x7F
        if d[4] & 0x80:
            publish(c, "betriebszustand", "Tür offen")
        elif code in STATES:
            publish(c, "betriebszustand", STATES[code])
        elif code != 0x01:
            publish(c, "betriebszustand", f"Unbekannt ({d[4]:02x})")
        if 0 <= brenn <= 1200:
            classify_heizfehler(c, d, brenn)
    elif msg.arbitration_id == 0x283:
        publish(c, "stunden_heizbetrieb", d[1] | (d[2] << 8))
        publish(c, "anzahl_abbraende", d[3] | (d[4] << 8))
        publish(c, "anzahl_heizfehler", d[5] | (d[6] << 8))
    elif msg.arbitration_id == 0x280:
        collect_param(c, msg)
    else:
        return
    return True


def watchdog(c):
    """Meldet 'offline', wenn der Bus laenger als STALE_S schweigt; 'online' sobald wieder Daten kommen."""
    online = True
    while not stop.wait(5):
        stale = time.time() - last_frame > STALE_S
        if stale and online:
            log.warning("Keine Frames seit %ss -> offline", STALE_S)
            c.publish(AVAIL, "offline", qos=1, retain=True)
            online = False
        elif not stale and not online:
            log.info("Frames wieder da -> online")
            c.publish(AVAIL, "online", qos=1, retain=True)
            online = True


def main():
    global last_frame
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())

    c = make_client()
    c.on_connect = on_connect
    c.on_message = on_message
    c.connect_async(HOST, PORT, keepalive=30)
    c.loop_start()

    # Nur diese IDs empfangen; Senden wird nirgends aufgerufen.
    bus = can.Bus(interface="socketcan", channel=CHANNEL, receive_own_messages=False,
                  can_filters=[{"can_id": 0x288, "can_mask": 0x7FF},
                               {"can_id": 0x281, "can_mask": 0x7FF},
                               {"can_id": 0x280, "can_mask": 0x7FF},
                               {"can_id": 0x283, "can_mask": 0x7FF}])
    last_frame = time.time()
    threading.Thread(target=watchdog, args=(c,), daemon=True).start()
    log.info("Lausche auf %s, Broker %s:%s", CHANNEL, HOST, PORT)
    try:
        while not stop.is_set():
            msg = bus.recv(timeout=1.0)
            if msg is not None and decode(c, msg):
                last_frame = time.time()
    finally:
        c.publish(AVAIL, "offline", qos=1, retain=True).wait_for_publish(2)
        c.loop_stop()
        bus.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
