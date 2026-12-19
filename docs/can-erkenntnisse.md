# CAN-Erkenntnisse LEDA Ledatronic LT3

## Hardware / Bus
- Adapter: DSD Tech SH-C30A = candleLight (`gs_usb`), VID `0x1d50`, PID `0x606f`; Linux-Treiber `gs_usb` → `can0`. 20k/50k nicht unterstützt.
- **125 kbit/s**, Standard-IDs (11 Bit), 8 Datenbytes. Adapter-Terminierung aus (LT3 hat intern 120 Ω).
- Betrieb **listen-only** (Kernel-Ebene, `ip link set can0 type can bitrate 125000 listen-only on`). Es wird nie gesendet.

## Frames (zyklisch ~6 s)
Stand: Dekodierung im Code (`src/ledatronic_mqtt.py`), Bestätigungen Nov./Dez. 2026.

| ID | Byte | Bedeutung | Status |
|----|------|-----------|--------|
| 0x288 | B1 / B2 / B3 | Puffer oben / Puffer unten / Vorlauf in °C | am Display bestätigt |
| 0x288 | B4 | Pumpenleistung KS04 in % (Register 544) | bestätigt (Abbrand 28.11.) |
| 0x281 | B0:B1 | Brennraum °C (16 Bit LE) | bestätigt |
| 0x281 | B2 / B3 | Luftklappe Ist / Soll in % | bestätigt |
| 0x281 | B4 | Bit 7 = Tür offen; Bits 0–6 = Betriebsphase | bestätigt |
| 0x281 | B5 | Alarmmeldung (Register 505), bisher nur 0 | offen |
| 0x281 | B6 | Schaltausgang (Register 506) | Zuordnung unbestätigt |
| 0x281 | B7 | konstant 0x1c (Version) | – |
| 0x283 | B1:B2 / B3:B4 / B5:B6 | Betriebsstunden Heizbetrieb / Anzahl Abbrände / Anzahl Heizfehler | am Display bestätigt |
| 0x280 | B0 = Index 00–0c, B7 = 0x26 | 13 Frames in ~150 ms bei Speichern im Fachmann-Menü; je 3 Wörter (16 Bit LE) in B1–B6 = 39 Parameter | teilweise zugeordnet |
| 0x004 | – | einmal bei falscher Bitrate, ignorieren | – |

Bei offener Tür kommen zusätzliche 0x281-Frames im Sekundentakt.

### Betriebsphase (0x281 B4, Bits 0–6)
Am Display bestätigt: `0x02` Anheizen, `0x61` Heizfehler, `0x62` Tür offen (mit Bit 7: `0xe2`), `0x08` Grundglut.
Noch nicht bestätigt: `0x63` Sensorfehler.
`0x01` tritt nur ~1 s nach dem Türschließen auf (Übergang). Quelle der Zuordnung: Modbus-TCP-Register 504 (Anleitung 4.3); die Gists führen `3` fälschlich als Heizbetrieb.

### Fachmann-Parameter (0x280)
Benannt (bestätigt): Temp.Anhzf., Anheizzeit, Nachlf-Grglt, Mot.Nachl.Gl, Regelkennlin, Regelkor.Kl., Mot_KaltStrt, Mot_WarmStrt, ThermK-Offs, ThermK-Slope, T.Schw.Klapp, Nachl.Rauchs., T.Schw.Hzgskl., T.Schw.Lüftg. Die übrigen Wörter werden roh als `fXXwN` veröffentlicht (einige als „vermutl. …“ markiert). Details und Frame/Wort-Tabelle: `PARAMS_NAMED` im Code.

## Vollständige Parameter-Zuordnung 0x280 (39 Wörter)

Je Frame (B0 = Index 00–0c, B7 = 0x26) drei 16-Bit-Wörter little endian: w0 = B1:B2, w1 = B3:B4, w2 = B5:B6.

| Frame (B0) | Wort | Bytes | MQTT-Key | Parameter | Einheit | Status |
|---|---|---|---|---|---|---|
| 00 | w0 | B1:B2 | `f00w0` | unbekannt | – | offen |
| 00 | w1 | B3:B4 | `f00w1` | unbekannt | – | offen |
| 00 | w2 | B5:B6 | `f00w2` | unbekannt | – | offen |
| 01 | w0 | B1:B2 | `f01w0` | unbekannt | – | offen |
| 01 | w1 | B3:B4 | `f01w1` | vermutl. T.Schw.Kaltst | – | Vermutung |
| 01 | w2 | B5:B6 | `f01w2` | vermutl. T.Schw.Voll | – | Vermutung |
| 02 | w0 | B1:B2 | `temp_anhzf` | Temp.Anhzf. | °C | bestätigt |
| 02 | w1 | B3:B4 | `f02w1` | unbekannt | – | offen |
| 02 | w2 | B5:B6 | `f02w2` | vermutl. T.Grundgl.unt | – | bestätigt |
| 03 | w0 | B1:B2 | `anheizzeit` | Anheizzeit | min | bestätigt |
| 03 | w1 | B3:B4 | `f03w1` | vermutl. Nachl.Anheizf | – | Bestätigt |
| 03 | w2 | B5:B6 | `nachlf_grglt` | Nachlf-Grglt | min | bestätigt |
| 04 | w0 | B1:B2 | `f04w0` | vermutl. Motor.Anheizen | – | Vermutung |
| 04 | w1 | B3:B4 | `f04w1` | unbekannt | – | offen |
| 04 | w2 | B5:B6 | `f04w2` | unbekannt | – | offen |
| 05 | w0 | B1:B2 | `f05w0` | unbekannt | – | offen |
| 05 | w1 | B3:B4 | `f05w1` | vermutl. Drossel-Volll | – | Vermutung |
| 05 | w2 | B5:B6 | `f05w2` | vermutl. Mot.Anhzfehler | – | Vermutung |
| 06 | w0 | B1:B2 | `mot_nachl_gl` | Mot.Nachl.Gl | % | bestätigt |
| 06 | w1 | B3:B4 | `regelkennlin` | Regelkennlin | – | bestätigt |
| 06 | w2 | B5:B6 | `regelkor_kl` | Regelkor.Kl. | – | bestätigt |
| 07 | w0 | B1:B2 | `mot_kaltstrt` | Mot_KaltStrt | % | bestätigt |
| 07 | w1 | B3:B4 | `mot_warmstrt` | Mot_WarmStrt | % | bestätigt |
| 07 | w2 | B5:B6 | `thermk_offs` | ThermK-Offs | – | bestätigt |
| 08 | w0 | B1:B2 | `thermk_slope` | ThermK-Slope | – | bestätigt |
| 08 | w1 | B3:B4 | `f08w1` | vermutl. Motor.Teillast | – | Vermutung |
| 08 | w2 | B5:B6 | `f08w2` | unbekannt | – | offen |
| 09 | w0 | B1:B2 | `f09w0` | unbekannt | – | offen |
| 09 | w1 | B3:B4 | `f09w1` | unbekannt | – | offen |
| 09 | w2 | B5:B6 | `f09w2` | unbekannt | – | offen |
| 0a | w0 | B1:B2 | `f0aw0` | unbekannt | – | offen |
| 0a | w1 | B3:B4 | `t_schw_klapp` | T.Schw.Klapp | °C | bestätigt |
| 0a | w2 | B5:B6 | `f0aw2` | unbekannt | – | offen |
| 0b | w0 | B1:B2 | `f0bw0` | unbekannt | – | offen |
| 0b | w1 | B3:B4 | `nachl_rauchs` | Nachl.Rauchs. | – | bestätigt |
| 0b | w2 | B5:B6 | `f0bw2` | unbekannt | – | offen |
| 0c | w0 | B1:B2 | `t_schw_hzgskl` | T.Schw.Hzgskl. | °C | bestätigt |
| 0c | w1 | B3:B4 | `t_schw_lueftg` | T.Schw.Lüftg. | °C | bestätigt |
| 0c | w2 | B5:B6 | `f0cw2` | unbekannt | – | offen |

## Abgeleitete Werte
- Heizfehler-Einordnung: Nach dem Türschließen muss der Brennraum ≥ `HEIZFEHLER_FEUER_MIN` (80 °C) erreichen, sonst „Kein Feuer (Türzyklus)“ statt „Abbrandfehler“.

  
