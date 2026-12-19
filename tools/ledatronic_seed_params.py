#!/usr/bin/env python3
"""Einmalig: letzte vollstaendige Parameterliste (0x280) aus dem CSV-Log (stdin) nach MQTT (retained) laden.
Aufruf (auf dem Pi): sudo sh -c 'cat /var/log/ledatronic/can_*.csv' | sudo bash -c 'set -a; . /etc/ledatronic/ledatronic.env; set +a; python3 /opt/ledatronic/ledatronic_seed_params.py'
"""
import csv, importlib.util, json, os, sys, time
import paho.mqtt.client as mqtt

spec = importlib.util.spec_from_file_location("lm", "/opt/ledatronic/ledatronic_mqtt.py")
lm = importlib.util.module_from_spec(spec); spec.loader.exec_module(lm)

rows = [r for r in csv.reader(sys.stdin) if len(r) > 10 and r[1] == "0x280"]
last, cur, t0 = None, {}, 0.0
for r in rows:
    t = float(r[0]); d = bytes(int(x, 16) for x in r[3:11])
    if t - t0 > 2.0: cur = {}
    t0 = t
    if d[7] == 0x26 and d[0] < lm.PARAM_FRAMES: cur[d[0]] = d
    if len(cur) == lm.PARAM_FRAMES: last = (t, dict(cur)); cur = {}
if not last:
    sys.exit("keine vollstaendige Parameterliste im Log")
values = lm.decode_params(last[1])
print("Liste vom", time.strftime("%H:%M:%S", time.localtime(last[0])))
for k in ("thermk_offs", "thermk_slope", "temp_anhzf", "anheizzeit", "nachlf_grglt", "regelkennlin", "regelkor_kl"):
    print(f"  {k} = {values[k]}")

c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="ledatronic-seed")
c.username_pw_set(os.environ["MQTT_USER"], os.environ["MQTT_PASSWORD"])
c.connect(os.environ["MQTT_HOST"], int(os.environ.get("MQTT_PORT", "1883")))
c.loop_start()
infos = [c.publish(f"{lm.PARAM_BASE}/{k}", str(v), qos=1, retain=True) for k, v in values.items()]
infos.append(c.publish(lm.PARAM_JSON, json.dumps(values, sort_keys=True), qos=1, retain=True))
for i in infos: i.wait_for_publish(5)
c.loop_stop(); print(len(values), "Parameter veroeffentlicht")
