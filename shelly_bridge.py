#!/usr/bin/env python3
"""Shelly Pro 3EM Bridge – Standalone Edition.

Simulates a Shelly Pro 3EM Gen2 device on the LAN and optionally pushes
power data to the Shelly Cloud for Zendure Hyper 2000 Smart CT mode.

Components:
  1. MQTT subscriber   – reads power (Watts) from an external broker
  2. HTTP/WS server    – Shelly Gen2 RPC protocol (for Shelly App + Hyper local)
  3. mDNS registration – _shelly._tcp + _http._tcp for device discovery
  4. Cloud WebSocket   – pushes data to Shelly Cloud (for Zendure)

Usage:
  pip install -r requirements.txt
  sudo python3 shelly_bridge.py              # uses config.yaml
  sudo python3 shelly_bridge.py -c my.yaml   # custom config file

Note: sudo is required for port 80 binding.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import signal
import socket
import ssl
import sys
import time
from typing import Any

import aiohttp
import yaml
from aiohttp import web
from zeroconf import ServiceInfo, Zeroconf

# ─── Shelly Device Constants ────────────────────────────────────────────────
SHELLY_MODEL = "SPEM-003CEBEU63"
SHELLY_APP = "Pro3EM"
SHELLY_GEN = 2
SHELLY_FW_VERSION = "1.7.1"
SHELLY_FW_ID = "20250924-062749/1.7.1-gd336f31"
SHELLY_PROFILE = "triphase"
SHELLY_ID_PREFIX = "shellypro3em63"

# Standard Shelly UDP RPC ports that Zendure/Marstek devices query via broadcast
SHELLY_BROADCAST_PORTS = [1010, 2220]

SIMULATED_VOLTAGE_V = 230.0
SIMULATED_FREQUENCY_HZ = 50.0

# Compact JSON encoder for UDP (no spaces, like real Shelly)
_COMPACT_JSON = {"separators": (",", ":")}


def _decimal_enforce(val: float) -> float:
    """Ensure float has a decimal point in JSON by nudging integers by 0.001.

    Some devices (Marstek, Zendure) parse power values as strings and need a
    decimal point to be present.  E.g. 0 → 0.001, 100.0 → 100.001.
    Values already non-integer are left untouched.
    """
    if abs(val) < 0.1:
        return 0.001
    if val == int(val):
        return val + 0.001
    return val

_LOGGER = logging.getLogger("shelly_bridge")

# ═════════════════════════════════════════════════════════════════════════════
#  METER DATA
# ═════════════════════════════════════════════════════════════════════════════

class MeterData:
    """Holds current power reading and accumulated energy."""

    def __init__(self) -> None:
        self.power_w: float = 0.0
        self.voltage_v: float = SIMULATED_VOLTAGE_V
        self.frequency_hz: float = SIMULATED_FREQUENCY_HZ
        self.total_energy_wh: float = 0.0
        self.last_update: float = 0.0

    @property
    def current_a(self) -> float:
        if self.voltage_v > 0:
            return round(abs(self.power_w) / self.voltage_v, 3)
        return 0.0

    def to_em_status(self) -> dict[str, Any]:
        pf = 0.997 if self.power_w != 0 else 0.0
        aprt = round(abs(self.power_w) / pf, 1) if pf else 0.0
        return {
            "id": 0,
            "a_current": self.current_a,
            "a_voltage": round(self.voltage_v, 1),
            "a_act_power": round(self.power_w, 1),
            "a_aprt_power": aprt,
            "a_pf": pf,
            "a_freq": round(self.frequency_hz, 2),
            "b_current": 0.0, "b_voltage": round(self.voltage_v, 1),
            "b_act_power": 0.0, "b_aprt_power": 0.0, "b_pf": 0.0,
            "b_freq": round(self.frequency_hz, 2),
            "c_current": 0.0, "c_voltage": round(self.voltage_v, 1),
            "c_act_power": 0.0, "c_aprt_power": 0.0, "c_pf": 0.0,
            "c_freq": round(self.frequency_hz, 2),
            "n_current": None,
            "total_current": self.current_a,
            "total_act_power": round(self.power_w, 1),
            "total_aprt_power": aprt,
            "user_calibrated_phase": [],
        }

    def to_em_status_udp(self) -> dict[str, Any]:
        """Minimal EM status for UDP EM.GetStatus responses (only power fields).

        Uses decimal enforcer to guarantee decimal points in JSON values.
        """
        return {
            "id": 0,
            "a_act_power": _decimal_enforce(round(self.power_w, 1)),
            "b_act_power": _decimal_enforce(0.0),
            "c_act_power": _decimal_enforce(0.0),
            "total_act_power": _decimal_enforce(round(self.power_w, 1)),
        }

    def to_em1_status_udp(self) -> dict[str, Any]:
        """Minimal EM1 status for UDP EM1.GetStatus responses."""
        return {
            "id": 0,
            "act_power": _decimal_enforce(round(self.power_w, 1)),
        }

    def to_emdata_status(self) -> dict[str, Any]:
        total_wh = round(self.total_energy_wh, 3)
        return {
            "id": 0,
            "a_total_act_energy": total_wh,
            "a_total_act_ret_energy": 0.0,
            "b_total_act_energy": 0.0, "b_total_act_ret_energy": 0.0,
            "c_total_act_energy": 0.0, "c_total_act_ret_energy": 0.0,
            "total_act": total_wh, "total_act_ret": 0.0,
        }


# ═════════════════════════════════════════════════════════════════════════════
#  BRIDGE CORE
# ═════════════════════════════════════════════════════════════════════════════

class ShellyBridge:
    """Central bridge state – holds config, meter data, device identity."""

    def __init__(self, config: dict) -> None:
        self.config = config
        self.meter = MeterData()
        self.host_ip: str | None = None
        self._ws_queues: set[asyncio.Queue] = set()

        # UDP RPC config – set by Sys.SetConfig from cloud, persisted to state file
        self.rpc_udp_dst: str | None = None   # "ip:port" of Hyper
        self.rpc_udp_port: int | None = None  # listen port
        self.udp_transport: Any = None         # UdpRpcTransport instance
        self._config_path: str | None = None  # set in main() for state persistence
        self._state_file: str | None = None   # derived from config path

        # Simulated restart tracking – offset monotonic clock so uptime resets
        self._boot_time: float = time.monotonic()
        self._cfg_rev: int = 12  # incremented on each Sys.SetConfig

        # Derived identity
        mac_raw = config["device"]["mac"].replace(":", "").replace("-", "")
        self.mac_clean = mac_raw.upper()
        self.mac_colon = ":".join(self.mac_clean[i:i+2] for i in range(0, 12, 2))
        self.device_id = f"{SHELLY_ID_PREFIX}-{self.mac_clean.lower()}"
        self.wifi_ssid = config.get("wifi_ssid", "WiFi")

    def init_state_file(self, config_path: str) -> None:
        """Set up state file path and load persisted state (rpc_udp_dst)."""
        self._config_path = config_path
        self._state_file = config_path.rsplit(".", 1)[0] + ".state.json"
        try:
            with open(self._state_file) as f:
                state = json.loads(f.read())
            dst = state.get("rpc_udp_dst")
            if dst:
                self.rpc_udp_dst = dst
                _LOGGER.info("Restored rpc_udp_dst from state: %s", dst)
        except (FileNotFoundError, json.JSONDecodeError):
            pass  # no state file yet, that's fine

    def save_state(self) -> None:
        """Persist rpc_udp_dst so it survives a bridge restart."""
        if not self._state_file:
            return
        state = {}
        if self.rpc_udp_dst:
            state["rpc_udp_dst"] = self.rpc_udp_dst
        try:
            with open(self._state_file, "w") as f:
                f.write(json.dumps(state))
        except OSError as exc:
            _LOGGER.warning("Cannot save state: %s", exc)

    def get_device_info(self, ident: bool = False) -> dict[str, Any]:
        info = {
            "name": None,
            "id": self.device_id,
            "mac": self.mac_clean,
            "slot": 0,
            "model": SHELLY_MODEL,
            "gen": SHELLY_GEN,
            "fw_id": SHELLY_FW_ID,
            "ver": SHELLY_FW_VERSION,
            "app": SHELLY_APP,
            "profile": SHELLY_PROFILE,
            "auth_en": False,
            "auth_domain": None,
        }
        if ident:
            info["key"] = self.config["cloud"]["key"]
            info["batch"] = "2431-Broadwell"
            info["fw_sbits"] = "04"
        return info

    def simulate_restart(self) -> None:
        """Reset uptime counter to simulate a device restart."""
        self._boot_time = time.monotonic()

    def get_full_status(self) -> dict[str, Any]:
        ts = int(time.time())
        uptime = int(time.monotonic() - self._boot_time)
        return {
            "ble": {},
            "cloud": {"connected": self.config["cloud"]["enabled"]},
            "em:0": self.meter.to_em_status(),
            "emdata:0": self.meter.to_emdata_status(),
            "eth": {"ip": self.host_ip},
            "modbus": {},
            "mqtt": {"connected": False},
            "sys": {
                "mac": self.mac_clean,
                "restart_required": False,
                "time": time.strftime("%H:%M"),
                "unixtime": ts,
                "last_sync_ts": ts - 60,
                "uptime": uptime,
                "ram_size": 255736, "ram_free": 76476,
                "fs_size": 524288, "fs_free": 188416,
                "cfg_rev": self._cfg_rev, "kvs_rev": 0,
                "schedule_rev": 0, "webhook_rev": 0,
                "available_updates": {},
                "wakeup_reason": {"boot": "poweron", "cause": ""},
            },
            "temperature:0": {"id": 0, "tC": 38.5, "tF": 101.3},
            "wifi": {
                "sta_ip": self.host_ip,
                "status": "got ip",
                "ssid": self.wifi_ssid,
                "rssi": -55,
            },
            "ws": {"connected": False},
        }

    def get_full_config(self) -> dict[str, Any]:
        cloud_server = self.config["cloud"].get("server", "")
        return {
            "ble": {"enable": True, "rpc": {"enable": True}},
            "cloud": {"enable": True, "server": cloud_server},
            "em:0": {
                "id": 0, "name": None,
                "blink_mode_selector": "active_energy",
                "phase_selector": "all",
                "monitor_phase_sequence": False,
                "ct_type": "3x63A", "reverse": {},
            },
            "emdata:0": {"id": 0},
            "eth": {
                "enable": True, "ipv4mode": "dhcp",
                "ip": None, "netmask": None, "gw": None, "nameserver": None,
            },
            "modbus": {"enable": False},
            "mqtt": {
                "enable": False, "server": None, "user": None,
                "ssl_ca": None, "topic_prefix": self.device_id,
                "rpc_ntf": True, "status_ntf": False,
                "use_client_cert": False, "enable_rpc": True,
                "enable_control": True,
            },
            "sys": {
                "device": {
                    "name": None, "eco_mode": False,
                    "mac": self.mac_clean, "fw_id": SHELLY_FW_ID,
                    "profile": SHELLY_PROFILE, "discoverable": True,
                },
                "location": {"tz": "Europe/Berlin", "lat": None, "lon": None},
                "debug": {
                    "mqtt": {"enable": False},
                    "websocket": {"enable": False},
                    "udp": {"addr": None},
                },
                "ui_data": {},
                "rpc_udp": {
                    "dst_addr": self.rpc_udp_dst,
                    "listen_port": self.rpc_udp_port,
                },
                "sntp": {"server": "time.google.com"},
                "cfg_rev": self._cfg_rev,
            },
            "wifi": {
                "ap": {
                    "ssid": f"ShellyPro3EM63-{self.mac_clean}",
                    "is_open": True, "enable": False,
                    "range_extender": {"enable": False},
                },
                "sta": {
                    "ssid": self.wifi_ssid, "is_open": False,
                    "enable": True, "ipv4mode": "dhcp",
                    "ip": None, "netmask": None, "gw": None, "nameserver": None,
                },
                "sta1": {
                    "ssid": None, "is_open": True,
                    "enable": False, "ipv4mode": "dhcp",
                    "ip": None, "netmask": None, "gw": None, "nameserver": None,
                },
                "roam": {"rssi_thr": -80, "interval": 60},
            },
        }

    async def push_ws_notification(self) -> None:
        if not self._ws_queues:
            return
        payload = {
            "src": self.device_id,
            "method": "NotifyStatus",
            "params": {"ts": time.time(), "em:0": self.meter.to_em_status()},
        }
        dead: set[asyncio.Queue] = set()
        for q in self._ws_queues:
            try:
                q.put_nowait(payload)
            except (asyncio.QueueFull, Exception):
                dead.add(q)
        self._ws_queues -= dead


# ═════════════════════════════════════════════════════════════════════════════
#  MQTT SUBSCRIBER
# ═════════════════════════════════════════════════════════════════════════════

class MqttSubscriber:
    """Subscribes to MQTT and updates the bridge meter data."""

    def __init__(self, bridge: ShellyBridge, loop: asyncio.AbstractEventLoop) -> None:
        self._bridge = bridge
        self._loop = loop
        self._client: Any = None
        self._running = True

    def start(self) -> None:
        import paho.mqtt.client as mqtt

        cfg = self._bridge.config["mqtt"]
        mac_hex = self._bridge.mac_clean.lower()
        client_id = f"shelly_bridge_{mac_hex}"

        try:
            from paho.mqtt.client import CallbackAPIVersion
            client = mqtt.Client(
                callback_api_version=CallbackAPIVersion.VERSION1,
                client_id=client_id, clean_session=True,
            )
        except (ImportError, TypeError):
            client = mqtt.Client(client_id=client_id, clean_session=True)

        username = cfg.get("username", "")
        password = cfg.get("password", "")
        if username:
            client.username_pw_set(username, password)

        client.on_connect = self._on_connect
        client.on_message = self._on_message

        broker = cfg["broker"]
        port = int(cfg.get("port", 1883))
        try:
            client.connect(broker, port, keepalive=60)
            client.loop_start()
            self._client = client
            _LOGGER.debug("MQTT connected to %s:%d", broker, port)
        except Exception as exc:
            _LOGGER.error("MQTT connection failed: %s", exc)

    def stop(self) -> None:
        self._running = False
        if self._client:
            self._client.loop_stop()
            self._client.disconnect()

    def _on_connect(self, client, userdata, flags, rc):
        if rc == 0:
            topic = self._bridge.config["mqtt"]["topic"]
            client.subscribe(topic, qos=0)

    def _on_message(self, client, userdata, msg):
        if not self._running:
            return
        try:
            value = float(msg.payload.decode("utf-8").strip())
        except (ValueError, UnicodeDecodeError):
            return
        try:
            self._loop.call_soon_threadsafe(self._handle_update, value)
        except RuntimeError:
            pass

    def _handle_update(self, power_w: float) -> None:
        self._bridge.meter.power_w = power_w
        self._bridge.meter.last_update = time.monotonic()
        asyncio.ensure_future(self._bridge.push_ws_notification())
        # Also push via UDP if transport is active (rate-limited)
        if self._bridge.udp_transport:
            self._bridge.udp_transport.send_notify_status_throttled()


# ═════════════════════════════════════════════════════════════════════════════
#  HTTP / WEBSOCKET SERVER
# ═════════════════════════════════════════════════════════════════════════════

class HttpServer:
    """aiohttp server emulating Shelly Pro 3EM Gen2 RPC."""

    def __init__(self, bridge: ShellyBridge) -> None:
        self._bridge = bridge
        self._runner: web.AppRunner | None = None

    async def start(self) -> None:
        app = web.Application()
        app.router.add_get("/shelly", self._handle_shelly)
        app.router.add_get("/rpc/{method}", self._handle_rpc_get)
        app.router.add_post("/rpc/{method}", self._handle_rpc_post)
        app.router.add_post("/rpc", self._handle_rpc_batch)
        app.router.add_get("/rpc", self._handle_ws)

        # Middleware: Mongoose header (like real Shelly)
        @web.middleware
        async def request_middleware(request, handler):
            try:
                resp = await handler(request)
                resp.headers["Server"] = "Mongoose/6.18"
                resp.headers["Access-Control-Allow-Origin"] = "*"
                return resp
            except web.HTTPException as exc:
                exc.headers["Server"] = "Mongoose/6.18"
                raise
        app.middlewares.append(request_middleware)

        port = self._bridge.config["device"]["http_port"]
        self._runner = web.AppRunner(app)
        await self._runner.setup()
        site = web.TCPSite(self._runner, "0.0.0.0", port, reuse_address=True)
        await site.start()
        _LOGGER.debug("HTTP on port %d", port)

    async def stop(self) -> None:
        if self._runner:
            await self._runner.cleanup()

    # ── HTTP handlers ────────────────────────────────────────────────────────

    async def _handle_shelly(self, request: web.Request) -> web.Response:
        return web.json_response(self._bridge.get_device_info())

    async def _handle_rpc_get(self, request: web.Request) -> web.Response:
        method = request.match_info["method"]
        params = dict(request.query)
        # Convert ident parameter
        if "ident" in params:
            params["ident"] = params["ident"].lower() in ("true", "1")
        result = self._dispatch_rpc(method, params)
        return web.json_response(result)

    async def _handle_rpc_post(self, request: web.Request) -> web.Response:
        method = request.match_info["method"]
        try:
            params = await request.json()
        except Exception:
            params = {}
        result = self._dispatch_rpc(method, params)
        return web.json_response(result)

    async def _handle_rpc_batch(self, request: web.Request) -> web.Response:
        # Check if WebSocket upgrade
        if request.headers.get("Upgrade", "").lower() == "websocket":
            return await self._handle_ws(request)

        try:
            body = await request.json()
        except Exception:
            return web.json_response({"error": "invalid json"}, status=400)

        if isinstance(body, list):
            results = []
            for item in body:
                method = item.get("method", "")
                params = item.get("params", {})
                msg_id = item.get("id")
                result = self._dispatch_rpc(method, params)
                results.append({"id": msg_id, "src": self._bridge.device_id, "result": result})
            return web.json_response(results)

        method = body.get("method", "")
        params = body.get("params", {})
        msg_id = body.get("id")
        result = self._dispatch_rpc(method, params)
        return web.json_response({"id": msg_id, "src": self._bridge.device_id, "result": result})

    async def _handle_ws(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse()
        await ws.prepare(request)

        queue: asyncio.Queue = asyncio.Queue(maxsize=64)
        self._bridge._ws_queues.add(queue)

        # Send initial NotifyFullStatus
        full = {
            "src": self._bridge.device_id,
            "method": "NotifyFullStatus",
            "params": self._bridge.get_full_status(),
        }
        await ws.send_json(full)

        # Push task
        async def push_loop():
            try:
                while not ws.closed:
                    msg = await asyncio.wait_for(queue.get(), timeout=30)
                    await ws.send_json(msg)
            except (asyncio.TimeoutError, asyncio.CancelledError, ConnectionResetError):
                pass

        push_task = asyncio.create_task(push_loop())

        try:
            async for msg in ws:
                if msg.type == aiohttp.WSMsgType.TEXT:
                    try:
                        data = json.loads(msg.data)
                    except json.JSONDecodeError:
                        continue
                    method = data.get("method", "")
                    params = data.get("params", {})
                    msg_id = data.get("id")
                    result = self._dispatch_rpc(method, params)
                    await ws.send_json({
                        "id": msg_id,
                        "src": self._bridge.device_id,
                        "dst": data.get("src", ""),
                        "result": result,
                    })
        finally:
            push_task.cancel()
            self._bridge._ws_queues.discard(queue)

        return ws

    # ── RPC dispatcher ───────────────────────────────────────────────────────

    def _dispatch_rpc(self, method: str, params: dict) -> Any:
        b = self._bridge
        m = method.lower().replace(".", "_")

        dispatch = {
            "shelly_getdeviceinfo": lambda: b.get_device_info(ident=params.get("ident", False)),
            "shelly_getstatus": lambda: b.get_full_status(),
            "shelly_getconfig": lambda: b.get_full_config(),
            "shelly_listmethods": lambda: {"methods": [
                "Shelly.GetDeviceInfo", "Shelly.GetStatus", "Shelly.GetConfig",
                "Shelly.ListMethods", "Shelly.CheckForUpdate", "Shelly.ListProfiles",
                "Shelly.GetComponents", "Shelly.Reboot",
                "Sys.GetStatus", "Sys.GetConfig", "Sys.SetConfig",
                "WiFi.GetStatus", "WiFi.GetConfig", "WiFi.SetConfig", "WiFi.Scan",
                "Eth.GetStatus", "Eth.GetConfig", "Eth.SetConfig",
                "BLE.GetStatus", "BLE.GetConfig", "BLE.SetConfig",
                "Cloud.GetStatus", "Cloud.GetConfig", "Cloud.SetConfig",
                "MQTT.GetStatus", "MQTT.GetConfig", "MQTT.SetConfig",
                "Modbus.GetStatus", "Modbus.GetConfig", "Modbus.SetConfig",
                "EM.GetStatus", "EM.GetConfig", "EM.SetConfig", "EM.ResetCounters",
                "EMData.GetStatus", "EMData.GetConfig", "EMData.SetConfig", "EMData.ResetCounters",
                "Temperature.GetStatus", "Temperature.GetConfig",
                "Schedule.List", "Schedule.Create", "Schedule.Update", "Schedule.Delete",
                "Webhook.List", "Webhook.ListSupported",
                "Script.List", "Script.GetCode", "Script.GetConfig", "Script.SetConfig",
                "Script.GetStatus", "Script.Create", "Script.Delete", "Script.PutCode",
                "Script.Start", "Script.Stop",
                "KVS.Get", "KVS.Set", "KVS.GetMany", "KVS.Delete", "KVS.List",
                "HTTP.GET",
            ]},
            "shelly_getcomponents": lambda: self._build_components(),
            "em_getstatus": lambda: b.meter.to_em_status(),
            "em_getconfig": lambda: b.get_full_config().get("em:0", {}),
            "em_resetcounters": lambda: None,
            "emdata_getstatus": lambda: b.meter.to_emdata_status(),
            "emdata_getconfig": lambda: {"id": 0},
            "emdata_resetcounters": lambda: None,
            "sys_getstatus": lambda: b.get_full_status().get("sys", {}),
            "sys_getconfig": lambda: b.get_full_config().get("sys", {}),
            "wifi_getstatus": lambda: b.get_full_status().get("wifi", {}),
            "wifi_getconfig": lambda: b.get_full_config().get("wifi", {}),
            "wifi_scan": lambda: {"results": []},
            "eth_getstatus": lambda: {"ip": None, "ip6": None},
            "eth_getconfig": lambda: b.get_full_config().get("eth", {}),
            "ble_getstatus": lambda: {},
            "ble_getconfig": lambda: {"enable": True, "rpc": {"enable": True}},
            "cloud_getstatus": lambda: {"connected": True},
            "cloud_getconfig": lambda: b.get_full_config().get("cloud", {}),
            "mqtt_getstatus": lambda: {"connected": False},
            "mqtt_getconfig": lambda: b.get_full_config().get("mqtt", {}),
            "modbus_getstatus": lambda: {},
            "modbus_getconfig": lambda: {"enable": False},
            "temperature_getstatus": lambda: {"id": 0, "tC": 38.5, "tF": 101.3},
            "temperature_getconfig": lambda: {"id": 0, "name": None, "report_thr_C": 5.0},
            "kvs_getmany": lambda: {"items": {}},
            "kvs_get": lambda: None,
            "schedule_list": lambda: {"jobs": []},
            "webhook_list": lambda: {"hooks": [], "rev": 0},
            "script_list": lambda: {"scripts": []},
            "shelly_reboot": lambda: None,
            "shelly_checkforupdate": lambda: {"stable": {"version": SHELLY_FW_VERSION}},
            "shelly_update": lambda: None,
            "shelly_factoryreset": lambda: None,
            "shelly_resetwificred": lambda: None,
            "sys_setconfig": lambda: self._handle_sys_setconfig(params),
            "wifi_setconfig": lambda: {"restart_required": False},
            "eth_setconfig": lambda: {"restart_required": False},
            "ble_setconfig": lambda: {"restart_required": False},
            "cloud_setconfig": lambda: {"restart_required": False},
            "mqtt_setconfig": lambda: {"restart_required": False},
            "em_setconfig": lambda: {"restart_required": False},
            "modbus_setconfig": lambda: {"restart_required": False},
            "shelly_putuserca": lambda: None,
            "shelly_puttlsclientcert": lambda: None,
            "shelly_puttlsclientkey": lambda: None,
            "shelly_getcomponents": lambda: self._build_components(),
        }

        handler = dispatch.get(m)
        if handler:
            return handler()

        _LOGGER.debug("Unhandled RPC: %s", method)
        return {}

    def _handle_sys_setconfig(self, params: dict) -> dict:
        """Process Sys.SetConfig – especially rpc_udp for local Hyper comm."""
        config = params.get("config", {})
        rpc_udp = config.get("rpc_udp")
        if rpc_udp:
            dst_addr = rpc_udp.get("dst_addr")
            listen_port = rpc_udp.get("listen_port")
            if dst_addr:
                self._bridge.rpc_udp_dst = dst_addr
                self._bridge.rpc_udp_port = listen_port
                # Update destination on existing transport
                if self._bridge.udp_transport:
                    self._bridge.udp_transport.set_destination(dst_addr)
                    self._bridge.udp_transport._send_notify_status()
        return {"restart_required": False}

    def _build_components(self) -> dict:
        b = self._bridge
        return {
            "components": [
                {"key": "ble", "status": {}, "config": {"enable": True, "rpc": {"enable": True}}},
                {"key": "cloud", "status": {"connected": True}, "config": {"enable": True, "server": b.config["cloud"].get("server", "")}},
                {"key": "em:0", "status": b.meter.to_em_status(), "config": {"id": 0, "name": None, "blink_mode_selector": "active_energy", "phase_selector": "all", "monitor_phase_sequence": False, "ct_type": "3x63A", "reverse": {}}},
                {"key": "emdata:0", "status": b.meter.to_emdata_status(), "config": {"id": 0}},
                {"key": "eth", "status": {"ip": None, "ip6": None}, "config": {"enable": True, "ipv4mode": "dhcp"}},
                {"key": "modbus", "status": {}, "config": {"enable": False}},
                {"key": "mqtt", "status": {"connected": False}, "config": {"enable": False, "topic_prefix": b.device_id}},
                {"key": "sys", "status": b.get_full_status().get("sys", {}), "config": b.get_full_config().get("sys", {})},
                {"key": "temperature:0", "status": {"id": 0, "tC": 38.5, "tF": 101.3}, "config": {"id": 0, "name": None, "report_thr_C": 5.0}},
                {"key": "wifi", "status": b.get_full_status().get("wifi", {}), "config": b.get_full_config().get("wifi", {})},
                {"key": "ws", "status": {"connected": False}, "config": {"enable": False, "server": None, "ssl_ca": "*"}},
            ],
            "cfg_rev": self._bridge._cfg_rev if hasattr(self, '_bridge') else 12,
            "offset": 0,
            "total": 11,
        }


# ═════════════════════════════════════════════════════════════════════════════
#  MDNS REGISTRATION
# ═════════════════════════════════════════════════════════════════════════════

class MdnsRegistrar:
    """Registers Shelly Gen2 mDNS service records."""

    def __init__(self, bridge: ShellyBridge) -> None:
        self._bridge = bridge
        self._zc: Zeroconf | None = None
        self._infos: list[ServiceInfo] = []

    async def register(self) -> str | None:
        """Register mDNS services. Returns detected host IP."""
        host_ip = self._get_host_ip()
        if not host_ip:
            _LOGGER.warning("Cannot determine host IP, mDNS skipped")
            return None

        from zeroconf.asyncio import AsyncZeroconf
        self._async_zc = AsyncZeroconf()
        self._zc = self._async_zc.zeroconf

        b = self._bridge
        instance_name = f"ShellyPro3EM63-{b.mac_clean}"
        mdns_hostname = f"{instance_name}.local."
        addr_bytes = socket.inet_aton(host_ip)
        port = b.config["device"]["http_port"]

        properties = {
            "gen": "2",
            "app": SHELLY_APP,
            "ver": SHELLY_FW_VERSION,
            "id": b.device_id,
            "discoverable": "true",
        }

        for svc_type in ("_shelly._tcp.local.", "_http._tcp.local."):
            svc_name = f"{instance_name}.{svc_type}"
            info = ServiceInfo(
                type_=svc_type,
                name=svc_name,
                addresses=[addr_bytes],
                port=port,
                properties=properties,
                server=mdns_hostname,
            )
            await self._async_zc.async_register_service(info)
            self._infos.append(info)

        return host_ip

    async def unregister(self) -> None:
        if hasattr(self, '_async_zc') and self._async_zc:
            for info in self._infos:
                try:
                    await self._async_zc.async_unregister_service(info)
                except Exception:
                    pass
            await self._async_zc.async_close()
            self._infos.clear()

    @staticmethod
    def _get_host_ip() -> str | None:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect(("8.8.8.8", 80))
                return s.getsockname()[0]
        except OSError:
            pass
        try:
            return socket.gethostbyname(socket.gethostname())
        except OSError:
            return None


# ═════════════════════════════════════════════════════════════════════════════
#  UDP BROADCAST LISTENER (passive – waits for EM.GetStatus from Hyper)
# ═════════════════════════════════════════════════════════════════════════════

class UdpBroadcastListener:
    """Listens for Shelly RPC broadcast queries from Zendure/Marstek devices.

    These devices send UDP broadcasts (EM.GetStatus) to standard Shelly ports
    (1010, 2220) to discover and poll local Shelly EM devices.  This is the
    PRIMARY mechanism for local (WiFi) power data exchange.
    """

    def __init__(self, bridge: ShellyBridge, ports: list[int] | None = None) -> None:
        self._bridge = bridge
        self._ports = ports or SHELLY_BROADCAST_PORTS
        self._transports: list[asyncio.DatagramTransport] = []

    async def start(self) -> None:
        loop = asyncio.get_running_loop()
        for port in self._ports:
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                sock.setblocking(False)
                sock.bind(("0.0.0.0", port))
                transport, _ = await loop.create_datagram_endpoint(
                    lambda: _BroadcastProtocol(self),
                    sock=sock,
                )
                self._transports.append(transport)
                _LOGGER.debug("UDP broadcast on port %d", port)
            except OSError as exc:
                _LOGGER.warning("Cannot bind broadcast port %d: %s", port, exc)

    async def stop(self) -> None:
        for t in self._transports:
            t.close()
        self._transports.clear()

    def handle_datagram(self, data: bytes, addr: tuple[str, int],
                        transport: asyncio.DatagramTransport) -> None:
        """Process an incoming broadcast RPC request."""
        try:
            msg = json.loads(data.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            return

        method = msg.get("method", "")
        msg_id = msg.get("id")
        src = msg.get("src", "")
        params = msg.get("params", {})

        _LOGGER.debug("UDP bcast ← %s method=%s", addr[0], method)

        # Validate params.id is int (some devices are strict about this)
        param_id = params.get("id")
        if method in ("EM.GetStatus", "EM1.GetStatus") and not isinstance(param_id, int):
            _LOGGER.debug("UDP broadcast: ignoring %s with non-int params.id", method)
            return

        result = self._dispatch(method, params)
        if result is None:
            return

        response = {
            "id": msg_id,
            "src": self._bridge.device_id,
            "dst": src or "unknown",
            "result": result,
        }
        resp_data = json.dumps(response, **_COMPACT_JSON).encode("utf-8")
        transport.sendto(resp_data, addr)

    def _dispatch(self, method: str, params: dict) -> dict | None:
        b = self._bridge
        if method == "EM.GetStatus":
            return b.meter.to_em_status_udp()
        if method == "EM1.GetStatus":
            return b.meter.to_em1_status_udp()
        if method == "Shelly.GetDeviceInfo":
            return b.get_device_info()
        if method == "EM.GetCTTypes":
            return {"ct_types": ["3x63A"]}
        _LOGGER.debug("UDP broadcast: unhandled method '%s'", method)
        return None


class _BroadcastProtocol(asyncio.DatagramProtocol):
    def __init__(self, owner: UdpBroadcastListener) -> None:
        self._owner = owner
        self._transport: asyncio.DatagramTransport | None = None

    def connection_made(self, transport: asyncio.DatagramTransport) -> None:
        self._transport = transport

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        if self._transport:
            self._owner.handle_datagram(data, addr, self._transport)

    def error_received(self, exc: Exception) -> None:
        _LOGGER.debug("UDP broadcast error: %s", exc)


# ═════════════════════════════════════════════════════════════════════════════
#  UDP RPC TRANSPORT (for Cloud-configured push to Hyper)
# ═════════════════════════════════════════════════════════════════════════════

class UdpRpcTransport:
    """UDP-based RPC transport for local Shelly ↔ Zendure Hyper communication.

    The Zendure Hyper 2000 (with newer firmware) communicates with a Shelly
    device locally via UDP RPC instead of HTTP.  The Cloud sends a
    Sys.SetConfig with rpc_udp parameters telling the Shelly:
      • listen_port – port to bind for incoming requests
      • dst_addr    – "ip:port" of the Hyper to push NotifyStatus to

    This class:
      1. Binds a UDP socket on listen_port (with SO_REUSEADDR for fast restart)
      2. Responds to incoming RPC requests from the Hyper
      3. Periodically pushes NotifyStatus datagrams to dst_addr (when set)
    """

    PUSH_INTERVAL = 5  # seconds between periodic NotifyStatus pushes

    def __init__(self, bridge: ShellyBridge, listen_port: int,
                 dst_addr: str | None = None) -> None:
        self._bridge = bridge
        self._listen_port = listen_port
        # dst_addr can be set later via set_destination()
        self._dst_host: str | None = None
        self._dst_port: int | None = None
        if dst_addr:
            self.set_destination(dst_addr)
        self._transport: asyncio.DatagramTransport | None = None
        self._push_task: asyncio.Task | None = None
        self._running = False
        self._last_push_ts: float = 0.0  # rate-limit MQTT-triggered pushes
        self._peer_id: str | None = None  # learned from first incoming datagram

    def set_destination(self, dst_addr: str) -> None:
        """Update the destination address (e.g. from Sys.SetConfig)."""
        host, port_s = dst_addr.rsplit(":", 1)
        self._dst_host = host
        self._dst_port = int(port_s)

    async def start(self) -> None:
        """Bind UDP socket with SO_REUSEADDR and start the push loop."""
        loop = asyncio.get_running_loop()
        self._running = True

        # Create socket manually with SO_REUSEADDR for instant rebind
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.setblocking(False)
        sock.bind(("0.0.0.0", self._listen_port))

        transport, _ = await loop.create_datagram_endpoint(
            lambda: _UdpProtocol(self),
            sock=sock,
        )
        self._transport = transport
        self._push_task = asyncio.create_task(self._push_loop(), name="udp_push")

    async def stop(self) -> None:
        self._running = False
        if self._push_task and not self._push_task.done():
            self._push_task.cancel()
            try:
                await self._push_task
            except asyncio.CancelledError:
                pass
        if self._transport:
            self._transport.close()
            self._transport = None

    # ── Outgoing push ────────────────────────────────────────────────────────

    async def _push_loop(self) -> None:
        """Periodically push NotifyStatus to the Hyper."""
        while self._running:
            try:
                await asyncio.sleep(self.PUSH_INTERVAL)
                self._send_notify_status()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                _LOGGER.warning("UDP push error (continuing): %s", exc)

    def _send_notify_status(self) -> None:
        """Build and send a NotifyStatus datagram to the Hyper."""
        if not self._transport or not self._dst_host:
            return
        frame = {
            "src": self._bridge.device_id,
            "dst": self._peer_id or "*",
            "method": "NotifyStatus",
            "params": {
                "ts": time.time(),
                "em:0": self._bridge.meter.to_em_status_udp(),
            },
        }
        data = json.dumps(frame, **_COMPACT_JSON).encode("utf-8")
        try:
            self._transport.sendto(data, (self._dst_host, self._dst_port))
        except Exception as exc:
            _LOGGER.warning("UDP sendto %s:%s failed: %s", self._dst_host, self._dst_port, exc)

    def send_notify_status_throttled(self) -> None:
        """Rate-limited push triggered by MQTT updates (max 1 per 2 sec)."""
        now = time.monotonic()
        if now - self._last_push_ts < 2.0:
            return
        self._last_push_ts = now
        self._send_notify_status()

    # ── Incoming RPC handling ────────────────────────────────────────────────

    def handle_datagram(self, data: bytes, addr: tuple[str, int]) -> None:
        """Called by _UdpProtocol when a datagram arrives."""
        try:
            msg = json.loads(data.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            _LOGGER.debug("UDP: invalid JSON from %s", addr)
            return

        method = msg.get("method", "")
        msg_id = msg.get("id")
        params = msg.get("params", {})
        src = msg.get("src", "")

        # Learn the peer device ID from the first incoming datagram
        if src and not self._peer_id:
            self._peer_id = src

        result = self._dispatch_udp_rpc(method, params)

        if msg_id is not None:
            response = {
                "id": msg_id,
                "src": self._bridge.device_id,
                "dst": src or "unknown",
                "result": result,
            }
            resp_data = json.dumps(response, **_COMPACT_JSON).encode("utf-8")
            if self._transport:
                self._transport.sendto(resp_data, addr)

    def _dispatch_udp_rpc(self, method: str, params: dict) -> Any:
        """Handle RPC methods that may arrive via UDP from the Hyper."""
        b = self._bridge
        m = method.lower().replace(".", "_")

        handlers: dict[str, Any] = {
            "shelly_getdeviceinfo": lambda: b.get_device_info(
                ident=params.get("ident", False)
            ),
            "shelly_getstatus": lambda: b.get_full_status(),
            "shelly_getconfig": lambda: b.get_full_config(),
            "em_getstatus": lambda: b.meter.to_em_status(),
            "emdata_getstatus": lambda: b.meter.to_emdata_status(),
            "emdata_getdata": lambda: {
                "id": 0,
                "data_blocks": [],
                **b.meter.to_emdata_status(),
            },
            "sys_getstatus": lambda: b.get_full_status().get("sys", {}),
            "sys_getconfig": lambda: b.get_full_config().get("sys", {}),
            "shelly_getcomponents": lambda: {
                "components": [
                    {"key": "em:0", "status": b.meter.to_em_status(),
                     "config": {"id": 0, "name": None, "ct_type": "3x63A", "reverse": {}}},
                    {"key": "emdata:0", "status": b.meter.to_emdata_status(),
                     "config": {"id": 0}},
                ],
                "cfg_rev": b._cfg_rev, "offset": 0, "total": 11,
            },
        }

        handler = handlers.get(m)
        if handler:
            return handler()

        _LOGGER.debug("UDP: unhandled method '%s'", method)
        return {}


class _UdpProtocol(asyncio.DatagramProtocol):
    """asyncio DatagramProtocol that delegates to UdpRpcTransport."""

    def __init__(self, transport_obj: UdpRpcTransport) -> None:
        self._owner = transport_obj

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        self._owner.handle_datagram(data, addr)

    def error_received(self, exc: Exception) -> None:
        _LOGGER.debug("UDP error: %s", exc)

    def connection_lost(self, exc: Exception | None) -> None:
        pass


# ═════════════════════════════════════════════════════════════════════════════
#  CLOUD WEBSOCKET CLIENT
# ═════════════════════════════════════════════════════════════════════════════

class CloudClient:
    """WebSocket client pushing power data to Shelly Cloud."""

    PUSH_INTERVAL = 30
    RECONNECT_MIN = 5
    RECONNECT_MAX = 300
    RESTART_DELAY = 3  # seconds to wait before "restarting" (reconnecting)

    def __init__(self, bridge: ShellyBridge) -> None:
        self._bridge = bridge
        self._running = False
        self._task: asyncio.Task | None = None
        self._cloud_token: str | None = None
        self._ws: Any = None  # current WS connection, used for simulated restart
        self._restart_requested = False  # flag to simulate restart
        self._reboot_done = False  # tracks if Shelly.Reboot was already handled

    async def start(self) -> None:
        cfg = self._bridge.config["cloud"]
        if not cfg.get("enabled") or not cfg.get("key"):
            _LOGGER.debug("Cloud client disabled or no key configured")
            return
        self._running = True
        self._task = asyncio.create_task(self._run_loop(), name="cloud_client")

    async def stop(self) -> None:
        self._running = False
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    async def _run_loop(self) -> None:
        backoff = self.RECONNECT_MIN
        while self._running:
            try:
                await self._connect_and_run()
                backoff = self.RECONNECT_MIN
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                _LOGGER.debug("Cloud connection lost: %s – retry in %ds", exc, backoff)
            if not self._running:
                break
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, self.RECONNECT_MAX)

    async def _connect_and_run(self) -> None:
        server = self._bridge.config["cloud"]["server"]
        url = f"wss://{server}"
        _LOGGER.debug("Connecting to cloud: %s", url)

        ssl_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ssl_ctx.check_hostname = False
        ssl_ctx.verify_mode = ssl.CERT_NONE

        async with aiohttp.ClientSession() as session:
            async with session.ws_connect(url, ssl=ssl_ctx, heartbeat=30, receive_timeout=90) as ws:
                self._ws = ws
                self._restart_requested = False
                self._reboot_done = False

                # Announce presence
                await self._send_notification(ws, "NotifyFullStatus", {
                    **self._bridge.get_full_status(),
                    "ts": time.time(),
                })

                # Periodic push + receive loop
                push_task = asyncio.create_task(self._push_loop(ws))
                try:
                    async for msg in ws:
                        if msg.type == aiohttp.WSMsgType.TEXT:
                            await self._handle_message(ws, msg.data)
                        elif msg.type in (aiohttp.WSMsgType.ERROR, aiohttp.WSMsgType.CLOSE,
                                          aiohttp.WSMsgType.CLOSING, aiohttp.WSMsgType.CLOSED):
                            break
                        # Check if a simulated restart was requested
                        if self._restart_requested:
                            self._restart_requested = False
                            break
                finally:
                    self._ws = None
                    push_task.cancel()
                    try:
                        await push_task
                    except asyncio.CancelledError:
                        pass

    async def _push_loop(self, ws) -> None:
        try:
            while self._running:
                await asyncio.sleep(self.PUSH_INTERVAL)
                await self._send_notification(ws, "NotifyStatus", {
                    "ts": time.time(),
                    "em:0": self._bridge.meter.to_em_status(),
                })
        except asyncio.CancelledError:
            raise

    async def _handle_message(self, ws, raw: str) -> None:
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return

        method = data.get("method", "")
        msg_id = data.get("id")
        params = data.get("params", {})
        _LOGGER.debug("Cloud RPC: %s id=%s", method, msg_id)

        if method == "Shelly.GetDeviceInfo":
            result = self._bridge.get_device_info(ident=params.get("ident", False))
            await self._send_response(ws, msg_id, result)

        elif method == "Sys.SetConfig":
            config = params.get("config", {})
            rpc_udp = config.get("rpc_udp")
            if rpc_udp:
                dst_addr = rpc_udp.get("dst_addr")
                listen_port = rpc_udp.get("listen_port")
                if dst_addr:
                    self._bridge.rpc_udp_dst = dst_addr
                    self._bridge.rpc_udp_port = listen_port
                    self._bridge._cfg_rev += 1  # increment config revision
                    self._bridge.save_state()   # persist for restart survival
                    _LOGGER.info("Sys.SetConfig: rpc_udp_dst=%s", dst_addr)
                    # Update destination on existing transport (already listening)
                    if self._bridge.udp_transport:
                        self._bridge.udp_transport.set_destination(dst_addr)
                await self._send_response(ws, msg_id, {"restart_required": True})
                # Fallback: if Cloud doesn't send Reboot within 5s, restart anyway
                asyncio.get_running_loop().call_later(
                    5.0, self._trigger_restart_if_needed,
                )
            else:
                await self._send_response(ws, msg_id, {"restart_required": False})

        elif method == "Cloud.SetConfig":
            config = params.get("config", {})
            self._cloud_token = config.get("token")
            await self._send_response(ws, msg_id, {"restart_required": False})

        elif method == "Shelly.GetComponents":
            # Reuse HTTP server's component builder approach
            result = {
                "components": [
                    {"key": "ble", "status": {}, "config": {"enable": True, "rpc": {"enable": True}}},
                    {"key": "cloud", "status": {"connected": True}, "config": {"enable": True, "server": self._bridge.config["cloud"]["server"]}},
                    {"key": "em:0", "status": self._bridge.meter.to_em_status(), "config": {"id": 0, "name": None, "ct_type": "3x63A", "reverse": {}}},
                    {"key": "emdata:0", "status": self._bridge.meter.to_emdata_status(), "config": {"id": 0}},
                    {"key": "eth", "status": {"ip": None}, "config": {"enable": True, "ipv4mode": "dhcp"}},
                    {"key": "modbus", "status": {}, "config": {"enable": False}},
                    {"key": "mqtt", "status": {"connected": False}, "config": {"enable": False, "topic_prefix": self._bridge.device_id}},
                    {"key": "sys", "status": self._bridge.get_full_status().get("sys", {}), "config": self._bridge.get_full_config().get("sys", {})},
                    {"key": "temperature:0", "status": {"id": 0, "tC": 38.5, "tF": 101.3}, "config": {"id": 0, "name": None, "report_thr_C": 5.0}},
                    {"key": "wifi", "status": self._bridge.get_full_status().get("wifi", {}), "config": self._bridge.get_full_config().get("wifi", {})},
                    {"key": "ws", "status": {"connected": False}, "config": {"enable": False, "server": None, "ssl_ca": "*"}},
                ],
                "cfg_rev": self._bridge._cfg_rev, "offset": 0, "total": 11,
            }
            await self._send_response(ws, msg_id, result)

        elif method == "Shelly.GetStatus":
            await self._send_response(ws, msg_id, self._bridge.get_full_status())

        elif method == "Shelly.GetConfig":
            await self._send_response(ws, msg_id, self._bridge.get_full_config())

        elif method == "EM.GetStatus":
            await self._send_response(ws, msg_id, self._bridge.meter.to_em_status())

        elif method == "EMData.GetStatus":
            await self._send_response(ws, msg_id, self._bridge.meter.to_emdata_status())

        elif method == "EMData.GetData":
            result = {
                "id": params.get("id", 0),
                "data_blocks": [],
                **self._bridge.meter.to_emdata_status(),
            }
            await self._send_response(ws, msg_id, result)

        elif method == "shc.channelready":
            await self._send_response(ws, msg_id, {})
            if self._bridge.udp_transport and self._bridge.rpc_udp_dst:
                self._bridge.udp_transport._send_notify_status()

        elif method == "Shelly.Reboot":
            await self._send_response(ws, msg_id, {})
            self._bridge.simulate_restart()
            self._trigger_restart()

        elif method == "Shelly.ListMethods":
            await self._send_response(ws, msg_id, {"methods": [
                "Shelly.GetDeviceInfo", "Shelly.GetStatus", "Shelly.GetConfig",
                "Shelly.ListMethods", "Shelly.GetComponents", "Shelly.Reboot",
                "Sys.GetStatus", "Sys.GetConfig", "Sys.SetConfig",
                "EM.GetStatus", "EM.GetConfig",
                "EMData.GetStatus", "EMData.GetData",
                "Cloud.GetStatus", "Cloud.GetConfig", "Cloud.SetConfig",
                "WiFi.GetStatus", "WiFi.GetConfig",
            ]})

        else:
            _LOGGER.debug("Cloud: unhandled method '%s'", method)
            await self._send_response(ws, msg_id, {})

    def _trigger_restart(self) -> None:
        """Trigger a simulated restart (WS disconnect → reconnect)."""
        self._reboot_done = True
        self._restart_requested = True
        if self._ws:
            asyncio.ensure_future(self._ws.close())

    def _trigger_restart_if_needed(self) -> None:
        """Fallback: trigger restart if Shelly.Reboot wasn't received."""
        if not getattr(self, '_reboot_done', False):
            self._trigger_restart()

    async def _send_response(self, ws, msg_id, result) -> None:
        frame = {
            "id": msg_id,
            "src": self._bridge.device_id,
            "dst": "cloud",
            "result": result,
        }
        await ws.send_str(json.dumps(frame))

    async def _send_notification(self, ws, method: str, params: dict) -> None:
        frame = {
            "src": self._bridge.device_id,
            "dst": "cloud",
            "method": method,
            "params": params,
        }
        await ws.send_str(json.dumps(frame))


# ═════════════════════════════════════════════════════════════════════════════
#  MAIN
# ═════════════════════════════════════════════════════════════════════════════

async def energy_accumulator(bridge: ShellyBridge) -> None:
    """Background task: integrate power over time → energy (Wh)."""
    interval = 10
    try:
        while True:
            await asyncio.sleep(interval)
            if bridge.meter.power_w > 0:
                bridge.meter.total_energy_wh += bridge.meter.power_w * interval / 3600.0
    except asyncio.CancelledError:
        pass


async def main(config_path: str) -> None:
    """Main entry point."""
    with open(config_path) as f:
        config = yaml.safe_load(f)

    bridge = ShellyBridge(config)
    bridge.init_state_file(config_path)  # restore rpc_udp_dst from last run
    loop = asyncio.get_event_loop()

    # 1. MQTT
    mqtt_sub = MqttSubscriber(bridge, loop)
    mqtt_sub.start()

    # 2. mDNS
    mdns = MdnsRegistrar(bridge)
    host_ip = await mdns.register()
    bridge.host_ip = host_ip

    # 3. HTTP server
    http = HttpServer(bridge)
    await http.start()

    # 4a. UDP broadcast listeners on standard Shelly ports (local discovery)
    broadcast_listener = UdpBroadcastListener(bridge)
    await broadcast_listener.start()

    # 4b. UDP RPC transport (Cloud-configured push to Hyper)
    udp_port = config.get("udp_rpc_port", 8006)
    udp = UdpRpcTransport(bridge, udp_port, dst_addr=bridge.rpc_udp_dst)
    await udp.start()
    bridge.udp_transport = udp
    bridge.rpc_udp_port = udp_port
    if bridge.rpc_udp_dst:
        _LOGGER.info("UDP push active from start → %s", bridge.rpc_udp_dst)

    # 5. Cloud client
    cloud = CloudClient(bridge)
    await cloud.start()

    # 6. Energy accumulator
    energy_task = asyncio.create_task(energy_accumulator(bridge))

    _LOGGER.warning("Bridge '%s' running on %s", bridge.device_id, host_ip)

    # Wait for shutdown signal – use os._exit() for immediate termination
    # asyncio's built-in signal handling + cleanup is unreliable with SSL/WS
    stop_event = asyncio.Event()

    def _shutdown():
        _LOGGER.warning("Shutting down …")
        import os
        os._exit(0)

    loop.add_signal_handler(signal.SIGTERM, _shutdown)
    loop.add_signal_handler(signal.SIGINT, _shutdown)

    # Block forever – os._exit() in the signal handler terminates the process
    await asyncio.Event().wait()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Shelly Pro 3EM Bridge – Standalone")
    parser.add_argument("-c", "--config", default="config.yaml", help="Path to config file")
    parser.add_argument("-v", "--verbose", action="count", default=0, help="-v=INFO, -vv=DEBUG")
    args = parser.parse_args()

    log_level = logging.WARNING
    if args.verbose >= 2:
        log_level = logging.DEBUG
    elif args.verbose >= 1:
        log_level = logging.INFO

    logging.basicConfig(
        level=log_level,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )

    # SIGTERM → immediate hard exit (asyncio signal handlers are unreliable)
    def _force_exit(signum, frame):
        import os
        os._exit(0)

    signal.signal(signal.SIGTERM, _force_exit)

    try:
        asyncio.run(main(args.config))
    except KeyboardInterrupt:
        pass
