#!/usr/bin/env python3
"""Read configuration from a real Shelly Pro 3EM device.

Connects to a Shelly Pro 3EM Gen2 via HTTP and reads:
  - MAC address, Device ID, Model, Firmware
  - Cloud Key (JWT token) for bridge configuration
  - Cloud Server address

Optionally generates a ready-to-use config.yaml for the bridge.

Usage:
  python3 read_shelly_config.py 192.168.178.50
  python3 read_shelly_config.py --discover
  python3 read_shelly_config.py 192.168.178.50 --output config.yaml
  python3 read_shelly_config.py 192.168.178.50 -o config.yaml --mqtt-broker 192.168.178.16
"""

from __future__ import annotations

import argparse
import json
import socket
import sys
import urllib.request
import urllib.error

# ─── HTTP helpers ────────────────────────────────────────────────────────────

def rpc_call(ip: str, method: str, params: dict | None = None,
             timeout: float = 5.0) -> dict:
    """Call a Shelly Gen2 RPC method via HTTP GET/POST."""
    url = f"http://{ip}/rpc/{method}"
    if params:
        payload = json.dumps(params).encode()
        req = urllib.request.Request(url, data=payload,
                                     headers={"Content-Type": "application/json"})
    else:
        req = urllib.request.Request(url)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        body = e.read().decode() if e.fp else ""
        print(f"\n  Fehler: HTTP {e.code} von {url}")
        if body:
            print(f"  {body}")
        sys.exit(1)
    except urllib.error.URLError as e:
        print(f"\n  Fehler: Verbindung zu {ip} fehlgeschlagen")
        print(f"  {e.reason}")
        sys.exit(1)
    except socket.timeout:
        print(f"\n  Fehler: Timeout bei Verbindung zu {ip}")
        sys.exit(1)


# ─── mDNS discovery ─────────────────────────────────────────────────────────

def discover_shelly() -> str | None:
    """Discover Shelly Pro 3EM devices via mDNS (requires zeroconf)."""
    try:
        from zeroconf import ServiceBrowser, Zeroconf, ServiceStateChange
    except ImportError:
        print("\n  Fehler: Für --discover wird 'zeroconf' benötigt.")
        print("  Installation: pip3 install zeroconf")
        sys.exit(1)

    print("\n  Suche Shelly Pro 3EM Geräte im Netzwerk (5 Sekunden) ...")

    found: list[tuple[str, str, str]] = []  # (name, ip, model)

    class Listener:
        def __init__(self, zc: Zeroconf):
            self.zc = zc

        def add_service(self, zc: Zeroconf, type_: str, name: str) -> None:
            info = zc.get_service_info(type_, name)
            if info and info.addresses:
                ip = socket.inet_ntoa(info.addresses[0])
                props = {k.decode(): v.decode() if isinstance(v, bytes) else v
                         for k, v in info.properties.items()}
                model = props.get("model", props.get("app", "?"))
                found.append((name.split(".")[0], ip, model))

        def remove_service(self, zc: Zeroconf, type_: str, name: str) -> None:
            pass

        def update_service(self, zc: Zeroconf, type_: str, name: str) -> None:
            pass

    zc = Zeroconf()
    listener = Listener(zc)
    browser = ServiceBrowser(zc, "_shelly._tcp.local.", listener)

    import time
    time.sleep(5)
    browser.cancel()
    zc.close()

    if not found:
        print("  Keine Shelly-Geräte gefunden.")
        sys.exit(1)

    # Filter for Pro 3EM models
    em_devices = [d for d in found if "3em" in d[0].lower() or "spem" in d[2].lower()]
    all_devices = em_devices if em_devices else found

    if len(all_devices) == 1:
        name, ip, model = all_devices[0]
        print(f"  Gefunden: {name} ({model}) @ {ip}")
        return ip

    print(f"\n  {len(all_devices)} Gerät(e) gefunden:\n")
    for i, (name, ip, model) in enumerate(all_devices, 1):
        print(f"    [{i}] {name} ({model}) @ {ip}")

    print()
    while True:
        try:
            choice = input("  Auswahl (Nummer): ").strip()
            idx = int(choice) - 1
            if 0 <= idx < len(all_devices):
                return all_devices[idx][1]
        except (ValueError, EOFError):
            pass
        print("  Ungültige Auswahl.")

    return None


# ─── Display ─────────────────────────────────────────────────────────────────

def format_mac(mac_raw: str) -> str:
    """Format raw MAC 'AABBCCDDEEFF' → 'AA:BB:CC:DD:EE:FF'."""
    mac = mac_raw.upper().replace(":", "").replace("-", "")
    return ":".join(mac[i:i+2] for i in range(0, 12, 2))


def display_info(device_info: dict, cloud_server: str) -> None:
    """Pretty-print device information."""
    mac = format_mac(device_info.get("mac", ""))
    dev_id = device_info.get("id", "?")
    model = device_info.get("model", "?")
    fw = device_info.get("ver", device_info.get("fw_id", "?"))
    app = device_info.get("app", "?")
    gen = device_info.get("gen", "?")
    key = device_info.get("key", "")

    print()
    print("  ┌─────────────────────────────────────────────────┐")
    print("  │       Shelly Pro 3EM – Geräteinformationen       │")
    print("  ├─────────────────────────────────────────────────┤")
    print(f"  │  Modell:       {model:<33s}│")
    print(f"  │  App:          {app:<33s}│")
    print(f"  │  Generation:   {str(gen):<33s}│")
    print(f"  │  Firmware:     {fw:<33s}│")
    print(f"  │  Device-ID:    {dev_id:<33s}│")
    print(f"  │  MAC:          {mac:<33s}│")
    print("  ├─────────────────────────────────────────────────┤")
    if key:
        # Show first 20 and last 10 chars of JWT
        if len(key) > 40:
            key_display = key[:20] + "..." + key[-10:]
        else:
            key_display = key
        print(f"  │  Cloud-Key:    {key_display:<33s}│")
    else:
        print("  │  Cloud-Key:    (nicht verfügbar – ident=true?) │")
    print(f"  │  Cloud-Server: {cloud_server:<33s}│")
    print("  └─────────────────────────────────────────────────┘")
    print()

    if key:
        print(f"  Vollständiger Cloud-Key (JWT):")
        print(f"  {key}")
        print()


# ─── Config generation ───────────────────────────────────────────────────────

def generate_config(device_info: dict, cloud_server: str,
                    mqtt_broker: str, mqtt_topic: str,
                    wifi_ssid: str, output: str) -> None:
    """Write a config.yaml with device-specific values."""
    mac = format_mac(device_info.get("mac", ""))
    key = device_info.get("key", "YOUR_JWT_TOKEN_HERE")

    config = f"""# Shelly Pro 3EM Bridge – Configuration
# Generated from real device: {device_info.get('id', '?')}

mqtt:
  broker: "{mqtt_broker}"
  port: 1883
  topic: "{mqtt_topic}"
  username: ""
  password: ""

device:
  mac: "{mac}"   # MAC of real Shelly Pro 3EM (must match cloud key)
  http_port: 80               # Must be 80 for Shelly App discovery

cloud:
  enabled: true
  server: "{cloud_server}"
  key: "{key}"

# WiFi SSID reported in status (cosmetic, for Shelly App display)
wifi_ssid: "{wifi_ssid}"
"""

    with open(output, "w") as f:
        f.write(config)

    print(f"  ✓ Config geschrieben → {output}")
    print()


# ─── Main ────────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Liest Konfigurationsdaten von einem Shelly Pro 3EM aus.",
        epilog="Beispiele:\n"
               "  %(prog)s 192.168.178.50\n"
               "  %(prog)s --discover\n"
               "  %(prog)s 192.168.178.50 -o config.yaml\n"
               "  %(prog)s 192.168.178.50 -o config.yaml --mqtt-broker 192.168.178.16\n",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("ip", nargs="?", default=None,
                        help="IP-Adresse des Shelly Pro 3EM")
    parser.add_argument("--discover", action="store_true",
                        help="Shelly-Geräte per mDNS im Netzwerk suchen")
    parser.add_argument("-o", "--output", default=None,
                        help="config.yaml Datei generieren (Pfad)")
    parser.add_argument("--mqtt-broker", default="192.168.178.16",
                        help="MQTT-Broker IP für config.yaml (default: 192.168.178.16)")
    parser.add_argument("--mqtt-topic", default="power/current",
                        help="MQTT-Topic für config.yaml (default: power/current)")
    parser.add_argument("--wifi-ssid", default="WiFi",
                        help="WiFi-SSID für Anzeige in der App (default: WiFi)")

    args = parser.parse_args()

    # Determine IP
    ip = args.ip
    if args.discover:
        ip = discover_shelly()
    if not ip:
        parser.error("IP-Adresse oder --discover erforderlich")

    # Read device info with ident=true (includes cloud key)
    print(f"\n  Verbinde mit Shelly @ {ip} ...")
    device_info = rpc_call(ip, "Shelly.GetDeviceInfo", {"ident": True})

    # Read config for cloud server
    config = rpc_call(ip, "Shelly.GetConfig")
    cloud_server = config.get("cloud", {}).get("server", "shelly-171-eu.shelly.cloud:6022/jrpc")

    # Display
    display_info(device_info, cloud_server)

    # Generate config if requested
    if args.output:
        generate_config(
            device_info, cloud_server,
            args.mqtt_broker, args.mqtt_topic,
            args.wifi_ssid, args.output,
        )


if __name__ == "__main__":
    main()
