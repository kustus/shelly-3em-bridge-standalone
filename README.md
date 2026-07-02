# Shelly Pro 3EM Bridge – Standalone Edition

Simuliert ein **Shelly Pro 3EM Gen2** Gerät im lokalen Netzwerk. Die Bridge liest
Leistungsdaten (Watt) von einem MQTT-Broker und stellt sie über alle Shelly-Protokolle
bereit – so dass ein **Zendure Hyper 2000** (oder Marstek) die Daten als echtes
Shelly-Gerät erkennt und im **Smart CT Modus** verwendet.

## Funktionsweise

```
┌──────────────┐     MQTT      ┌───────────────────┐
│  IR-Leser /  │ ──────────▶  │                   │
│  Stromzähler │   (Watt)     │  Shelly Bridge    │
└──────────────┘              │  (shelly_bridge.py)│
                              │                   │
                              │  Komponenten:     │
                              │  ├─ HTTP/WS :80   │──── Shelly App / HA Shelly Integration
                              │  ├─ mDNS          │──── Geräte-Discovery
                              │  ├─ UDP :1010/2220│──── Zendure Hyper 2000 (lokal WiFi)
                              │  ├─ UDP :8006     │──── Zendure Hyper 2000 (Cloud-Push)
                              │  └─ Cloud WSS     │──── Shelly Cloud → Zendure Cloud
                              └───────────────────┘
```

### Kommunikationswege zum Zendure Hyper 2000

1. **Lokales WiFi (bevorzugt):** Der Hyper 2000 sendet UDP-Broadcasts an Ports 1010/2220
   mit `EM.GetStatus`-Anfragen. Die Bridge antwortet direkt mit den aktuellen
   Leistungsdaten. Latenz: < 100ms.

2. **Cloud-Relay:** Die Bridge verbindet sich per WebSocket (WSS) mit der Shelly Cloud.
   Die Zendure Cloud fragt dort die Daten ab. Dieser Weg wird auch genutzt, wenn
   der Hyper 2000 die Bridge beim ersten Mal über die Cloud konfiguriert
   (`Sys.SetConfig` mit `rpc_udp` Parametern).

3. **UDP RPC Transport (Port 8006):** Nach der Cloud-Konfiguration schickt die Bridge
   periodisch `NotifyStatus`-Pakete direkt an den Hyper 2000. Dies ist der zweite
   lokale Kommunikationsweg.

### Warum Port 80?

Die Shelly App (und `aioshelly`) ignoriert den Port aus dem mDNS-Record und verbindet
sich **immer** auf Port 80. Jeder andere Port führt zu "Gerät inaktiv" in der App.
Daher muss die Bridge als `root` laufen.

## Voraussetzungen

- Python 3.9+
- Raspberry Pi (oder anderer Linux-Rechner) im gleichen Netzwerk
- MQTT-Broker (z.B. Mosquitto) mit einem Topic, das Watt-Werte liefert
- **Das echte Shelly Pro 3EM muss ausgeschaltet sein**, wenn Cloud aktiviert ist
  (nur ein Gerät darf gleichzeitig mit dem gleichen Cloud-Key verbunden sein)

## Installation

> 📖 **Ausführliche Schritt-für-Schritt-Anleitung inkl. Stolperfallen (Port 80 exklusiv
> frei machen, Abhängigkeiten im richtigen Python, Verifikation):** siehe [INSTALL.md](INSTALL.md).
> Die folgende Kurzfassung reicht für Standardfälle.

### 1. Dateien kopieren

```bash
sudo mkdir -p /opt/shelly-bridge
sudo cp shelly_bridge.py read_shelly_config.py config.yaml.example requirements.txt shelly-bridge.service /opt/shelly-bridge/
```

### 2. Abhängigkeiten installieren

```bash
cd /opt/shelly-bridge
sudo pip3 install -r requirements.txt
```

### 3. Konfiguration anpassen

```bash
sudo nano /opt/shelly-bridge/config.yaml
```

```yaml
mqtt:
  broker: "192.168.178.16"       # IP des MQTT-Brokers
  port: 1883
  topic: "stromzaehler/data/chn1/raw"  # Topic mit Watt-Werten
  username: ""                   # Leer wenn keine Auth
  password: ""

device:
  mac: "AC:15:18:6C:51:D0"      # MAC des echten Shelly Pro 3EM
  http_port: 80                  # MUSS 80 sein für Shelly App

cloud:
  enabled: true                  # false = nur lokales WiFi
  server: "shelly-171-eu.shelly.cloud:6022/jrpc"
  key: "eyJ..."                  # JWT-Token vom echten Shelly

wifi_ssid: "MeinWLAN"            # Kosmetisch, wird in der App angezeigt
```

**Woher kommen MAC und Cloud-Key?**

Am einfachsten mit dem mitgelieferten Tool `read_shelly_config.py`. Das echte
Shelly Pro 3EM muss dafür eingeschaltet und im Netzwerk erreichbar sein:

```bash
# Gerätedaten anzeigen
python3 read_shelly_config.py 192.168.178.50

# config.yaml direkt generieren
python3 read_shelly_config.py 192.168.178.50 -o config.yaml \
  --mqtt-broker 192.168.178.16 \
  --mqtt-topic "stromzaehler/data/chn1/raw" \
  --wifi-ssid "MeinWLAN"

# Oder: Shelly per mDNS im Netzwerk suchen
python3 read_shelly_config.py --discover
```

Das Tool liest MAC-Adresse, Device-ID, Cloud-Key (JWT-Token) und Cloud-Server
direkt vom Gerät und kann eine fertige `config.yaml` erzeugen.

> **Danach das echte Shelly ausschalten!** Nur ein Gerät darf gleichzeitig mit
> dem gleichen Cloud-Key verbunden sein.

### 4. Manuell testen

```bash
sudo python3 /opt/shelly-bridge/shelly_bridge.py -v     # INFO-Level
sudo python3 /opt/shelly-bridge/shelly_bridge.py -vv    # DEBUG-Level
```

Ohne `-v` läuft die Bridge im WARNING-Modus (nur eine Startmeldung, keine
laufenden Logs).

### 5. Als systemd-Service installieren

```bash
sudo cp /opt/shelly-bridge/shelly-bridge.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable shelly-bridge
sudo systemctl start shelly-bridge
```

### 6. Status prüfen

```bash
sudo systemctl status shelly-bridge
sudo journalctl -u shelly-bridge -f
```

## Service-Verwaltung

```bash
sudo systemctl start shelly-bridge     # Starten
sudo systemctl stop shelly-bridge      # Stoppen (sofort, < 1 Sekunde)
sudo systemctl restart shelly-bridge   # Neustart
sudo systemctl disable shelly-bridge   # Autostart deaktivieren
```

## Architektur

Die Bridge besteht aus sechs Komponenten in einer einzigen Python-Datei:

| Komponente | Klasse | Funktion |
|---|---|---|
| **MQTT Subscriber** | `MqttSubscriber` | Empfängt Watt-Werte vom Broker |
| **HTTP/WS Server** | `HttpServer` | Shelly Gen2 RPC-Protokoll (Port 80) |
| **mDNS Registrar** | `MdnsRegistrar` | `_shelly._tcp` + `_http._tcp` Discovery |
| **UDP Broadcast** | `UdpBroadcastListener` | Beantwortet Broadcasts auf 1010/2220 |
| **UDP Transport** | `UdpRpcTransport` | Push-Kanal zum Hyper 2000 (Port 8006) |
| **Cloud Client** | `CloudClient` | WebSocket-Verbindung zur Shelly Cloud |

### Datenfluss

1. MQTT-Nachricht mit Watt-Wert trifft ein
2. `MeterData` wird aktualisiert (Power, Strom, Energie)
3. Alle aktiven Kanäle werden benachrichtigt:
   - WebSocket-Clients erhalten `NotifyStatus`
   - UDP Transport schickt `NotifyStatus` an den Hyper 2000 (rate-limited: max 1x/2s)
   - Cloud Client pusht periodisch (alle 30s)
4. Auf eingehende Anfragen (HTTP, WS, UDP Broadcast, UDP RPC) wird mit
   den aktuellen Daten geantwortet

### Protokoll-Details

Die Bridge implementiert das vollständige **Shelly Gen2 RPC-Protokoll**:

- `Shelly.GetDeviceInfo` – Geräte-Identität (Modell, MAC, Firmware)
- `Shelly.GetStatus` / `Shelly.GetConfig` – Vollstatus/Konfiguration
- `Shelly.GetComponents` – Komponentenliste
- `EM.GetStatus` – Aktuelle Leistungsdaten (3 Phasen)
- `EMData.GetStatus` / `EMData.GetData` – Energiezähler
- `Sys.SetConfig` – Konfiguration (rpc_udp für Hyper 2000-Kommunikation)
- `Shelly.Reboot` – Simulierter Neustart
- ~60 weitere Methoden (stubs) für App-Kompatibilität

## Wichtige technische Details

### Decimal-Enforce
Einige Geräte (Zendure, Marstek) parsen Leistungswerte als Strings und erwarten
einen Dezimalpunkt. `0` wird daher als `0.001` gesendet, `100.0` als `100.001`.

### Compact JSON
UDP-Antworten verwenden kompaktes JSON ohne Leerzeichen (`separators=(",",":")`)
– identisch zum echten Shelly-Firmware-Verhalten.

### Simulated Restart
Wenn die Cloud oder der Hyper 2000 einen Reboot anfordern, wird der Uptime-Counter
zurückgesetzt und die Cloud-Verbindung kurz getrennt/wiederhergestellt.

### State-Persistenz
Die UDP-Zieladresse des Hyper 2000 (`rpc_udp_dst`) wird bei `Sys.SetConfig` in einer
`config.state.json` Datei gespeichert. Beim Neustart der Bridge wird diese Adresse
automatisch wiederhergestellt – dadurch beginnt der lokale UDP-Push sofort, ohne auf
eine erneute Cloud-Konfiguration warten zu müssen.

### WiFi-Stabilität
Der UDP-Push-Intervall beträgt 5 Sekunden. Zusätzlich wird bei jedem MQTT-Update ein
rate-limited Push (max. 1x/2s) ausgelöst. Die Push-Loop ist crashsicher implementiert –
einzelne Fehler beenden nicht die gesamte Loop.

## Fehlerbehebung

| Problem | Ursache | Lösung |
|---|---|---|
| `address already in use` (Port 80), Dienst im Crash-Loop | Anderer Webserver belegt Port 80 (Apache/nginx/lighttpd/Pi-hole) | Port 80 exklusiv frei machen – siehe [INSTALL.md, Schritt 2](INSTALL.md#2-port-80-exklusiv-frei-machen--wichtigster-schritt) |
| `ModuleNotFoundError: No module named 'aiohttp'` | Abhängigkeiten im falschen Python | Für `/usr/bin/python3` installieren – siehe [INSTALL.md, Schritt 4](INSTALL.md#4-abhängigkeiten-installieren--in-den-richtigen-python) |
| "Gerät inaktiv" in Shelly App | Port ≠ 80 | `http_port: 80` in config.yaml |
| Gerät nicht gefunden | mDNS nicht erreichbar | Geräte im gleichen Subnetz? |
| Hyper "kein Smart CT" | Bridge nicht in Zendure Cloud | Cloud aktivieren, Key prüfen |
| Hyper wechselt auf Cloud | UDP-Push unterbrochen | Logs prüfen, Bridge neustarten |
| Doppelte Geräte in App | MAC stimmt nicht überein | Gleiche MAC überall verwenden |
| `systemctl stop` hängt | Alter Code ohne Signal-Handler | Neue Version deployen |

## Parallelbetrieb mit HA-Integration

Es gibt eine zweite Version dieser Bridge als **Home Assistant Custom Integration**
(Verzeichnis `shelly_3em_bridge`). **Nur eine Version darf gleichzeitig laufen**,
da beide die gleichen Ports (80, 1010, 2220, 8006) und die gleiche Geräte-ID
verwenden.

- Standalone stoppen: `sudo systemctl stop shelly-bridge && sudo systemctl disable shelly-bridge`
- HA-Integration nutzen: Integration in HA einrichten, HA neustarten
- Zurück zur Standalone: HA-Integration entfernen, `sudo systemctl enable --now shelly-bridge`
