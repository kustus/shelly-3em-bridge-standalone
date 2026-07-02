# Installationsanleitung – Shelly Pro 3EM Bridge (Standalone)

Vollständige, schrittweise Anleitung für eine korrekte Installation auf einem
Linux-Rechner (typisch: Raspberry Pi). Sie ergänzt die Kurzfassung in der
[README.md](README.md) um die kritischen Details, an denen eine Installation in
der Praxis scheitert.

> **Die drei häufigsten Fehlerquellen** (unbedingt vorab lesen):
> 1. **Port 80 ist nicht exklusiv frei** → Bridge crasht mit `address already in use`.
> 2. **Abhängigkeiten im falschen Python installiert** → `ModuleNotFoundError: No module named 'aiohttp'`.
> 3. **Bridge läuft nicht als root** → Port 80 (< 1024) kann nicht gebunden werden.

---

## 1. Voraussetzungen

| Anforderung | Details |
|---|---|
| **Betriebssystem** | Linux mit systemd (Raspberry Pi OS, Debian, Ubuntu …) |
| **Python** | 3.9 oder neuer (`python3 --version`) |
| **Rechte** | `root` (die Bridge bindet Port 80, das erfordert Root) |
| **Netzwerk** | Bridge, MQTT-Broker und Zendure Hyper 2000 im **gleichen Subnetz** (mDNS/UDP-Broadcast müssen durchkommen – kein VLAN/Client-Isolation dazwischen) |
| **MQTT-Broker** | z. B. Mosquitto, mit einem Topic, das die Leistung in **Watt als reine Zahl** liefert |
| **Exklusiver Port 80** | Auf dem Rechner darf **kein anderer Webserver** laufen (siehe Schritt 2) |
| **Echtes Shelly Pro 3EM** | Wird einmalig zum Auslesen von MAC + Cloud-Key benötigt; danach **ausschalten** |

### Belegte Ports der Bridge

Die Bridge belegt folgende Ports – alle müssen frei sein:

| Port | Protokoll | Zweck |
|---|---|---|
| **80** | TCP (HTTP/WS) | Shelly Gen2 RPC – **zwingend 80**, die Shelly-App ignoriert abweichende Ports |
| **1010, 2220** | UDP | Broadcast-Anfragen des Hyper 2000 (lokales WiFi) |
| **8006** | UDP | RPC-Push-Kanal zum Hyper 2000 |
| (5353) | UDP mDNS | Geräte-Discovery (teilt sich mit dem System-mDNS) |

---

## 2. Port 80 exklusiv frei machen  ⚠️ WICHTIGSTER SCHRITT

Die Bridge **muss** Port 80 bekommen (die Shelly-App/der Hyper 2000 verbinden sich
immer auf Port 80, ein anderer Port führt zu „Gerät inaktiv"). Es gibt **keine**
Möglichkeit, das zu umgehen.

Prüfe zuerst, ob bereits etwas auf Port 80 hört:

```bash
sudo ss -tlnp 'sport = :80'
```

Kommt **keine** Ausgabe → Port ist frei, weiter mit Schritt 3.
Erscheint ein Prozess → dieser muss **auf einen anderen Port umziehen oder gestoppt**
werden. Häufige Kandidaten:

| Prozess in der Ausgabe | Dienst | Lösung |
|---|---|---|
| `apache2` / `httpd` | Apache | Port ändern oder deaktivieren |
| `nginx` | nginx | Port ändern oder deaktivieren |
| `lighttpd` | Lighttpd | Port ändern (`server.port` in `/etc/lighttpd/lighttpd.conf`) |
| `pihole-FTL` | **Pi-hole v6** | Web-Admin auf anderen Port legen – siehe unten |

### Beispiel: Pi-hole (v6) und Bridge auf demselben Rechner

Pi-hole v6 (der `pihole-FTL`-Webserver) belegt standardmäßig Port 80/443 für sein
Admin-Panel. **DNS-Blocking läuft über Port 53 und ist davon unabhängig** – nur das
Web-Panel muss weichen. Admin-Panel z. B. auf 8081 verschieben:

```bash
# Backup der Config
sudo cp /etc/pihole/pihole.toml /etc/pihole/pihole.toml.bak

# Webserver-Port setzen (offizieller Weg, überlebt Reboots und 'pihole -up')
sudo pihole-FTL --config webserver.port "8081o,443os,[::]:8081o,[::]:443os"

# FTL neu starten
sudo systemctl restart pihole-FTL

# Kontrolle: Port 80 muss jetzt frei sein
sudo ss -tlnp 'sport = :80'
```

Das Pi-hole-Admin-Panel ist danach unter `http://<host>:8081/admin` erreichbar.

> **Warum das so wichtig ist:** systemd startet die Dienste ohne feste Reihenfolge
> parallel. Belegen zwei Dienste denselben Port, gewinnt beim Booten schlicht der
> schnellere (`bind()`-Wettrennen) – der Ausgang ist nicht deterministisch und kann
> nach jedem Reboot kippen. Nur ein **exklusiv freier Port 80** macht den Betrieb
> reboot-fest. Verlasse dich nicht darauf, dass „es bisher lief".

---

## 3. Dateien kopieren

```bash
sudo mkdir -p /opt/shelly-bridge
sudo cp shelly_bridge.py read_shelly_config.py config.yaml.example requirements.txt shelly-bridge.service /opt/shelly-bridge/
```

---

## 4. Abhängigkeiten installieren  ⚠️ in den RICHTIGEN Python

Der systemd-Dienst startet die Bridge fest mit **`/usr/bin/python3`** (siehe
[shelly-bridge.service](shelly-bridge.service), Zeile `ExecStart`). Die Pakete
müssen also **für genau diesen Interpreter** verfügbar sein – nicht in einem venv,
nicht für einen anderen Python.

```bash
sudo /usr/bin/python3 -m pip install -r /opt/shelly-bridge/requirements.txt
```

Falls `pip` fehlt: `sudo apt install python3-pip`.
Bei neueren Systemen mit „externally-managed environment"-Sperre entweder
`sudo apt install python3-aiohttp python3-paho-mqtt python3-zeroconf python3-yaml`
verwenden **oder** bewusst `--break-system-packages` anhängen.

Benötigte Pakete (aus `requirements.txt`):
`aiohttp>=3.9`, `paho-mqtt>=1.6`, `zeroconf>=0.80`, `pyyaml>=6.0`

**Installation verifizieren** (mit exakt dem Interpreter des Dienstes):

```bash
/usr/bin/python3 -c "import aiohttp, paho.mqtt.client, zeroconf, yaml; print('OK')"
```

Erscheint `OK`, ist alles am richtigen Ort. Ein `ModuleNotFoundError` hier bedeutet:
falscher Python/Umgebung – nicht weitermachen, bis das `OK` kommt.

---

## 5. Konfiguration erstellen

```bash
cd /opt/shelly-bridge
sudo cp config.yaml.example config.yaml
sudo nano config.yaml
```

Werte anpassen (Vorlage siehe [config.yaml.example](config.yaml.example)):

```yaml
mqtt:
  broker: "<IP-des-MQTT-Brokers>"
  port: 1883
  topic: "<topic-mit-watt-werten>"   # liefert Watt als reine Zahl
  username: ""
  password: ""

device:
  mac: "AA:BB:CC:DD:EE:FF"            # MAC des echten Shelly Pro 3EM (muss zum Cloud-Key passen)
  http_port: 80                      # MUSS 80 bleiben

cloud:
  enabled: true                      # false = nur lokales WiFi, ohne Cloud-Relay
  server: "shelly-171-eu.shelly.cloud:6022/jrpc"
  key: "<JWT-Token-vom-echten-Shelly>"

wifi_ssid: "<SSID>"                   # kosmetisch, nur Anzeige in der App
```

### MAC und Cloud-Key auslesen

Am einfachsten mit dem mitgelieferten Tool `read_shelly_config.py`. Das **echte**
Shelly Pro 3EM muss dafür eingeschaltet und erreichbar sein:

```bash
# Gerät im Netz suchen
python3 read_shelly_config.py --discover

# Daten anzeigen
python3 read_shelly_config.py <IP-des-echten-Shelly>

# fertige config.yaml generieren
python3 read_shelly_config.py <IP-des-echten-Shelly> -o config.yaml \
  --mqtt-broker <IP-des-Brokers> \
  --mqtt-topic "<topic>" \
  --wifi-ssid "<SSID>"
```

> **Danach das echte Shelly Pro 3EM ausschalten!** Mit demselben Cloud-Key darf nur
> **ein** Gerät gleichzeitig verbunden sein, sonst konkurrieren beide.

---

## 6. Manuell testen (vor dem Dienst)

```bash
sudo /usr/bin/python3 /opt/shelly-bridge/shelly_bridge.py -c /opt/shelly-bridge/config.yaml -v
```

Erwartete Log-Zeilen bei Erfolg:

```
INFO shelly_bridge: MQTT connected to <broker>:1883, topic: '<topic>'
INFO Bridge '<shelly-id>' running on <IP>
```

Wird `rpc_udp_dst` aus einem früheren Lauf gefunden, erscheint zusätzlich:
`INFO Restored rpc_udp_dst from state: <hyper-ip>:8006` und `UDP push active from start`.

Mit `Strg+C` beenden. `-vv` liefert DEBUG-Logs.

---

## 7. Als systemd-Dienst installieren

```bash
sudo cp /opt/shelly-bridge/shelly-bridge.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now shelly-bridge
```

Die Service-Datei läuft als `User=root`, `Restart=always`, `RestartSec=10`.

---

## 8. Erfolg verifizieren

```bash
# Dienst muss 'active (running)' sein – NICHT 'activating' (= Crash-Loop)
systemctl is-active shelly-bridge
sudo systemctl status shelly-bridge

# Bridge muss auf Port 80 hören (Prozess 'python3')
sudo ss -tlnp 'sport = :80'

# Laufende Logs
sudo journalctl -u shelly-bridge -f
```

Abschließender Praxistest: In der **Zendure-App** muss der Shelly als
**„lokal verbunden"** erscheinen und im **Smart CT Modus** laufen.

---

## 9. Betrieb & Wartung

```bash
sudo systemctl restart shelly-bridge   # Neustart
sudo systemctl stop shelly-bridge      # Stoppen
sudo systemctl disable shelly-bridge   # Autostart aus
sudo journalctl -u shelly-bridge -n 50 # letzte 50 Logzeilen
```

Beim Aktualisieren der Bridge nur die Datei ersetzen und neu starten:

```bash
sudo cp shelly_bridge.py /opt/shelly-bridge/
sudo systemctl restart shelly-bridge
```

---

## 10. Fehlerbehebung

| Symptom (im Log / Verhalten) | Ursache | Lösung |
|---|---|---|
| `OSError: [Errno 98] address already in use` (Port 80) | Anderer Webserver belegt Port 80 (Apache/nginx/lighttpd/**pihole-FTL**) | Schritt 2 – Port 80 exklusiv frei machen |
| `ModuleNotFoundError: No module named 'aiohttp'` | Pakete im falschen Python installiert | Schritt 4 – für `/usr/bin/python3` installieren und verifizieren |
| `Permission denied` beim Binden von Port 80 | Bridge läuft nicht als root | `User=root` in der Service-Datei; manuell mit `sudo` starten |
| Dienst bleibt auf `activating` / dauernder Neustart | Crash-Loop (meist Port 80 oder fehlendes Modul) | `journalctl -u shelly-bridge -n 30` lesen, Ursache oben nachschlagen |
| „Gerät inaktiv" in der Shelly-App | `http_port` ≠ 80 | `http_port: 80` in `config.yaml` |
| Gerät wird nicht gefunden | mDNS/Broadcast blockiert | Alle Geräte im selben Subnetz? Keine Client-Isolation/VLAN? |
| Hyper meldet „kein Smart CT" | Bridge nicht in der Zendure Cloud registriert | `cloud.enabled: true`, gültigen Cloud-Key prüfen |
| Hyper wechselt auf Cloud statt lokal | UDP-Push unterbrochen | Logs prüfen, Bridge neu starten; `config.state.json` vorhanden? |
| Doppelte Geräte in der App | MAC weicht ab | Überall dieselbe MAC (echtes Shelly / config.yaml / Cloud-Key) |

---

## Wichtige Randbedingungen

- **Nur eine Bridge-Variante gleichzeitig:** Es gibt zusätzlich eine Home-Assistant-
  Custom-Integration. Standalone **und** HA-Integration dürfen **nicht parallel**
  laufen – sie nutzen dieselben Ports und dieselbe Geräte-ID. Vor dem Umstieg die
  jeweils andere Variante stoppen (siehe [README.md](README.md#parallelbetrieb-mit-ha-integration)).
- **Nur ein Gerät pro Cloud-Key:** Das echte Shelly Pro 3EM muss ausgeschaltet
  bleiben, solange die Bridge mit demselben Cloud-Key verbunden ist.
- **Port 80 bleibt reserviert:** Installiere später keinen weiteren Webserver auf
  demselben Host, ohne ihm einen anderen Port zu geben.
