#!/usr/bin/env python3
"""Rohes CAN-Logging (nur lesend) als CSV: time,id,dlc,b0..b7 - mit fsync, Tagesdateien, Aufbewahrung."""
import csv
import glob
import os
import signal
import sys
import time

import can

CHANNEL = os.environ.get("CAN_CHANNEL", "can0")
LOGDIR = os.environ.get("LOG_DIR", "/var/log/ledatronic")
KEEP_DAYS = int(os.environ.get("LOG_KEEP_DAYS", "14"))
FSYNC_EVERY_S = float(os.environ.get("LOG_FSYNC_S", "1"))   # fsync max. 1x/s schont die SD-Karte

stop = False
signal.signal(signal.SIGTERM, lambda *_: globals().update(stop=True))
signal.signal(signal.SIGINT, lambda *_: globals().update(stop=True))


def open_day(day):
    path = os.path.join(LOGDIR, f"can_{day}.csv")
    new = not os.path.exists(path)
    f = open(path, "a", newline="")
    w = csv.writer(f)
    if new:
        w.writerow(["time", "id", "dlc"] + [f"b{i}" for i in range(8)])
    return f, w


def cleanup():
    cutoff = time.time() - KEEP_DAYS * 86400
    for p in glob.glob(os.path.join(LOGDIR, "can_*.csv")):
        if os.path.getmtime(p) < cutoff:
            os.remove(p)


def main():
    os.makedirs(LOGDIR, exist_ok=True)
    bus = can.Bus(interface="socketcan", channel=CHANNEL, receive_own_messages=False)
    day, (f, w) = None, (None, (None, None))
    last_sync = 0.0
    try:
        while not stop:
            msg = bus.recv(timeout=1.0)
            now = time.time()
            today = time.strftime("%Y-%m-%d", time.localtime(now))
            if today != day:
                if f: f.close()
                f, w = open_day(today); day = today; cleanup()
            if msg is not None and not msg.is_error_frame:
                data = list(msg.data) + [""] * (8 - len(msg.data))
                w.writerow([f"{msg.timestamp or now:.3f}", f"0x{msg.arbitration_id:03x}", msg.dlc]
                           + [f"{b:02x}" if b != "" else "" for b in data])
                f.flush()
            if f and now - last_sync >= FSYNC_EVERY_S:
                os.fsync(f.fileno()); last_sync = now
    finally:
        if f: f.flush(); os.fsync(f.fileno()); f.close()
        bus.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
