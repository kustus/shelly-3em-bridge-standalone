const fs = require("fs");
const path = require("path");
const {
  Document, Packer, Paragraph, TextRun, ImageRun, Table, TableRow, TableCell,
  Header, Footer, AlignmentType, LevelFormat,
  TableOfContents, HeadingLevel, BorderStyle, WidthType, ShadingType,
  PageNumber, PageBreak
} = require("docx");

// ─── Helpers ────────────────────────────────────────────────────────────────
const border = { style: BorderStyle.SINGLE, size: 1, color: "CCCCCC" };
const borders = { top: border, bottom: border, left: border, right: border };
const headerBorder = { style: BorderStyle.SINGLE, size: 1, color: "2E5090" };
const headerBorders = { top: headerBorder, bottom: headerBorder, left: headerBorder, right: headerBorder };
const cellMargins = { top: 60, bottom: 60, left: 100, right: 100 };

function headerCell(text, width) {
  return new TableCell({
    borders: headerBorders,
    width: { size: width, type: WidthType.DXA },
    shading: { fill: "2E5090", type: ShadingType.CLEAR },
    margins: cellMargins,
    children: [new Paragraph({ children: [new TextRun({ text, bold: true, font: "Arial", size: 20, color: "FFFFFF" })] })],
  });
}

function dataCell(text, width) {
  return new TableCell({
    borders,
    width: { size: width, type: WidthType.DXA },
    margins: cellMargins,
    children: [new Paragraph({ children: [new TextRun({ text, font: "Arial", size: 20 })] })],
  });
}

function bodyText(text) {
  return new Paragraph({
    spacing: { after: 120 },
    children: [new TextRun({ text, font: "Arial", size: 22 })],
  });
}

function bodyTextBold(text) {
  return new Paragraph({
    spacing: { after: 120 },
    children: [new TextRun({ text, font: "Arial", size: 22, bold: true })],
  });
}

function heading1(text) {
  return new Paragraph({ heading: HeadingLevel.HEADING_1, spacing: { before: 360, after: 200 }, children: [new TextRun({ text, font: "Arial", size: 32, bold: true, color: "2E5090" })] });
}

function heading2(text) {
  return new Paragraph({ heading: HeadingLevel.HEADING_2, spacing: { before: 240, after: 160 }, children: [new TextRun({ text, font: "Arial", size: 26, bold: true, color: "3A6EA5" })] });
}

function heading3(text) {
  return new Paragraph({ heading: HeadingLevel.HEADING_3, spacing: { before: 200, after: 120 }, children: [new TextRun({ text, font: "Arial", size: 24, bold: true, color: "4A7FB5" })] });
}

function diagramImage(filename, widthPx, heightPx) {
  const imgPath = path.join(__dirname, "diagrams", filename);
  const data = fs.readFileSync(imgPath);
  // Scale to fit page width (~600px logical = 9360 DXA)
  const maxW = 580;
  const scale = Math.min(maxW / widthPx, 1);
  const w = Math.round(widthPx * scale);
  const h = Math.round(heightPx * scale);
  return new Paragraph({
    alignment: AlignmentType.CENTER,
    spacing: { before: 200, after: 200 },
    children: [new ImageRun({
      type: "png",
      data,
      transformation: { width: w, height: h },
      altText: { title: filename, description: filename, name: filename },
    })],
  });
}

function figCaption(text) {
  return new Paragraph({
    alignment: AlignmentType.CENTER,
    spacing: { after: 240 },
    children: [new TextRun({ text, font: "Arial", size: 18, italics: true, color: "666666" })],
  });
}

function emptyPara() {
  return new Paragraph({ spacing: { after: 0 }, children: [] });
}

// ─── Image dimensions (approximate from render) ────────────────────────────
const imgs = {
  overview:   { file: "01_system_overview.png",      w: 1600, h: 900 },
  component:  { file: "02_component_diagram.png",    w: 1400, h: 1000 },
  classdiag:  { file: "03_class_diagram.png",         w: 1800, h: 1400 },
  seqMqtt:    { file: "04_seq_mqtt_local.png",        w: 1600, h: 1000 },
  seqCloud:   { file: "05_seq_cloud.png",             w: 1400, h: 1000 },
  seqUdp:     { file: "06_seq_udp_discovery.png",     w: 1400, h: 900 },
  seqConfig:  { file: "07_seq_setconfig_reboot.png",  w: 1600, h: 1100 },
};

// ─── Build Document ─────────────────────────────────────────────────────────

const doc = new Document({
  styles: {
    default: { document: { run: { font: "Arial", size: 22 } } },
    paragraphStyles: [
      { id: "Heading1", name: "Heading 1", basedOn: "Normal", next: "Normal", quickFormat: true,
        run: { size: 32, bold: true, font: "Arial", color: "2E5090" },
        paragraph: { spacing: { before: 360, after: 200 }, outlineLevel: 0 } },
      { id: "Heading2", name: "Heading 2", basedOn: "Normal", next: "Normal", quickFormat: true,
        run: { size: 26, bold: true, font: "Arial", color: "3A6EA5" },
        paragraph: { spacing: { before: 240, after: 160 }, outlineLevel: 1 } },
      { id: "Heading3", name: "Heading 3", basedOn: "Normal", next: "Normal", quickFormat: true,
        run: { size: 24, bold: true, font: "Arial", color: "4A7FB5" },
        paragraph: { spacing: { before: 200, after: 120 }, outlineLevel: 2 } },
    ],
  },
  numbering: {
    config: [
      { reference: "bullets", levels: [
        { level: 0, format: LevelFormat.BULLET, text: "\u2022", alignment: AlignmentType.LEFT,
          style: { paragraph: { indent: { left: 720, hanging: 360 } } } },
        { level: 1, format: LevelFormat.BULLET, text: "\u25E6", alignment: AlignmentType.LEFT,
          style: { paragraph: { indent: { left: 1440, hanging: 360 } } } },
      ]},
      { reference: "numbers", levels: [
        { level: 0, format: LevelFormat.DECIMAL, text: "%1.", alignment: AlignmentType.LEFT,
          style: { paragraph: { indent: { left: 720, hanging: 360 } } } },
      ]},
    ],
  },
  sections: [
    // ═══ DECKBLATT ═══════════════════════════════════════════════════════════
    {
      properties: {
        page: { size: { width: 11906, height: 16838 }, margin: { top: 1440, right: 1440, bottom: 1440, left: 1440 } },
      },
      children: [
        emptyPara(), emptyPara(), emptyPara(), emptyPara(), emptyPara(), emptyPara(),
        new Paragraph({ alignment: AlignmentType.CENTER, children: [
          new TextRun({ text: "Shelly Pro 3EM Bridge", font: "Arial", size: 56, bold: true, color: "2E5090" }),
        ]}),
        new Paragraph({ alignment: AlignmentType.CENTER, spacing: { after: 80 }, children: [
          new TextRun({ text: "Standalone Edition", font: "Arial", size: 40, color: "3A6EA5" }),
        ]}),
        new Paragraph({ alignment: AlignmentType.CENTER, spacing: { before: 600 }, children: [
          new TextRun({ text: "IT-Architekturdokumentation", font: "Arial", size: 32, color: "555555" }),
        ]}),
        emptyPara(), emptyPara(), emptyPara(),
        new Paragraph({
          alignment: AlignmentType.CENTER,
          spacing: { before: 200 },
          border: { top: { style: BorderStyle.SINGLE, size: 6, color: "2E5090", space: 12 } },
          children: [],
        }),
        new Paragraph({ alignment: AlignmentType.CENTER, spacing: { before: 200, after: 60 }, children: [
          new TextRun({ text: "Version 3.1.0", font: "Arial", size: 24, color: "666666" }),
        ]}),
        new Paragraph({ alignment: AlignmentType.CENTER, spacing: { after: 60 }, children: [
          new TextRun({ text: "Datum: 13. M\u00e4rz 2026", font: "Arial", size: 24, color: "666666" }),
        ]}),
        new Paragraph({ alignment: AlignmentType.CENTER, children: [
          new TextRun({ text: "Autor: IT-Architektur", font: "Arial", size: 24, color: "666666" }),
        ]}),
      ],
    },

    // ═══ INHALTSVERZEICHNIS ══════════════════════════════════════════════════
    {
      properties: { page: { size: { width: 11906, height: 16838 }, margin: { top: 1440, right: 1440, bottom: 1440, left: 1440 } } },
      headers: { default: new Header({ children: [new Paragraph({ alignment: AlignmentType.RIGHT, children: [new TextRun({ text: "Shelly Pro 3EM Bridge \u2013 Architekturdokumentation", font: "Arial", size: 16, color: "999999" })] })] }) },
      footers: { default: new Footer({ children: [new Paragraph({ alignment: AlignmentType.CENTER, children: [new TextRun({ text: "Seite ", font: "Arial", size: 16 }), new TextRun({ children: [PageNumber.CURRENT], font: "Arial", size: 16 })] })] }) },
      children: [
        heading1("Inhaltsverzeichnis"),
        new TableOfContents("Inhaltsverzeichnis", { hyperlink: true, headingStyleRange: "1-3" }),
        new Paragraph({ children: [new PageBreak()] }),

        // ═══ 1. EINLEITUNG ══════════════════════════════════════════════════
        heading1("1  Einleitung"),
        bodyText("Die Shelly Pro 3EM Bridge ist eine Python-Applikation, die ein Shelly Pro 3EM Gen2 Energiemessger\u00e4t im lokalen Netzwerk simuliert. Sie liest Leistungsdaten (Watt) von einem MQTT-Broker und stellt diese \u00fcber s\u00e4mtliche Shelly-Protokolle bereit."),
        bodyText("Der prim\u00e4re Anwendungsfall ist die Anbindung eines Zendure Hyper 2000 Balkonkraftwerk-Speichers im Smart CT Modus. Der Hyper erkennt die Bridge als echtes Shelly-Ger\u00e4t und regelt die Einspeisung basierend auf dem aktuellen Hausverbrauch."),
        heading2("1.1  Kommunikationswege"),
        bodyText("Die Bridge unterst\u00fctzt drei Kommunikationswege zum Zendure Hyper 2000:"),
        new Paragraph({ numbering: { reference: "bullets", level: 0 }, children: [new TextRun({ text: "Lokales WiFi (UDP Broadcast): Der Hyper sendet Broadcasts an Ports 1010/2220, die Bridge antwortet direkt. Latenz < 100ms.", font: "Arial", size: 22 })] }),
        new Paragraph({ numbering: { reference: "bullets", level: 0 }, children: [new TextRun({ text: "UDP RPC Transport (Port 8006): Push-Kanal f\u00fcr NotifyStatus-Pakete direkt an den Hyper. Rate-limited auf max. 1x/2s.", font: "Arial", size: 22 })] }),
        new Paragraph({ numbering: { reference: "bullets", level: 0 }, spacing: { after: 200 }, children: [new TextRun({ text: "Shelly Cloud (WSS): WebSocket-Verbindung zur Shelly Cloud als Relay. Wird f\u00fcr die Ersteinrichtung ben\u00f6tigt und als Fallback verwendet. Latenz 1\u20135 Sekunden.", font: "Arial", size: 22 })] }),

        new Paragraph({ children: [new PageBreak()] }),

        // ═══ 2. SYSTEM\u00dcBERSICHT ═════════════════════════════════════════════
        heading1("2  System\u00fcbersicht"),
        bodyText("Das folgende Diagramm zeigt die Gesamtarchitektur der Shelly Pro 3EM Bridge mit allen externen Systemen und Kommunikationswegen:"),
        diagramImage(imgs.overview.file, imgs.overview.w, imgs.overview.h),
        figCaption("Abbildung 1: System\u00fcbersicht \u2013 Shelly Pro 3EM Bridge im Netzwerkkontext"),
        bodyText("Der Datenfluss beginnt beim IR-Leser/Stromz\u00e4hler, der Watt-Werte an den MQTT-Broker publiziert. Die Bridge empf\u00e4ngt diese Werte und verteilt sie \u00fcber alle Kan\u00e4le an die angeschlossenen Clients."),

        new Paragraph({ children: [new PageBreak()] }),

        // ═══ 3. KOMPONENTENDIAGRAMM ═════════════════════════════════════════
        heading1("3  Komponentendiagramm"),
        bodyText("Die Bridge ist als monolithische Python-Applikation in einer einzigen Datei (shelly_bridge.py) implementiert. Die Komponenten sind in Schichten organisiert:"),
        diagramImage(imgs.component.file, imgs.component.w, imgs.component.h),
        figCaption("Abbildung 2: UML-Komponentendiagramm \u2013 Schichtenarchitektur"),
        heading2("3.1  Schichten"),
        new Paragraph({ numbering: { reference: "bullets", level: 0 }, children: [new TextRun({ text: "Datenschicht: MeterData h\u00e4lt die aktuellen Messwerte und bietet verschiedene Serialisierungsformate.", font: "Arial", size: 22 })] }),
        new Paragraph({ numbering: { reference: "bullets", level: 0 }, children: [new TextRun({ text: "Kernschicht: ShellyBridge verwaltet Konfiguration, Ger\u00e4teidentit\u00e4t und Gesamtstatus.", font: "Arial", size: 22 })] }),
        new Paragraph({ numbering: { reference: "bullets", level: 0 }, children: [new TextRun({ text: "Eingangsschicht: MqttSubscriber empf\u00e4ngt Watt-Werte vom MQTT-Broker.", font: "Arial", size: 22 })] }),
        new Paragraph({ numbering: { reference: "bullets", level: 0 }, spacing: { after: 200 }, children: [new TextRun({ text: "Ausgangsschicht: F\u00fcnf Protokoll-Handler (HTTP/WS, mDNS, UDP Broadcast, UDP RPC, Cloud WSS) stellen die Daten bereit.", font: "Arial", size: 22 })] }),

        new Paragraph({ children: [new PageBreak()] }),

        // ═══ 4. KLASSENDIAGRAMM ═════════════════════════════════════════════
        heading1("4  Klassendiagramm"),
        bodyText("Das UML-Klassendiagramm zeigt alle 10 Klassen der Bridge mit ihren Attributen, Methoden und Beziehungen:"),
        diagramImage(imgs.classdiag.file, imgs.classdiag.w, imgs.classdiag.h),
        figCaption("Abbildung 3: UML-Klassendiagramm \u2013 Alle Klassen mit Beziehungen"),
        bodyText("Die zentrale Klasse ShellyBridge aggregiert MeterData und wird von allen Protokoll-Handlern referenziert. _BroadcastProtocol und _UdpProtocol sind interne Hilfsklassen f\u00fcr das asyncio-Datagramm-Handling."),

        new Paragraph({ children: [new PageBreak()] }),

        // ═══ 5. SEQUENZDIAGRAMME ════════════════════════════════════════════
        heading1("5  Sequenzdiagramme"),

        heading2("5.1  Normaler Datenfluss (MQTT \u2192 Hyper lokal)"),
        bodyText("Dieses Diagramm zeigt den Hauptdatenfluss: Ein MQTT-Wert wird empfangen, intern verarbeitet und \u00fcber alle Kan\u00e4le verteilt."),
        diagramImage(imgs.seqMqtt.file, imgs.seqMqtt.w, imgs.seqMqtt.h),
        figCaption("Abbildung 4: Sequenzdiagramm \u2013 MQTT-Empfang und lokale Verteilung"),

        new Paragraph({ children: [new PageBreak()] }),

        heading2("5.2  Lokale WiFi-Discovery (Hyper \u2192 UDP Broadcast)"),
        bodyText("Der Zendure Hyper sendet periodisch UDP-Broadcasts um Shelly-Ger\u00e4te im Netzwerk zu finden. Die Bridge antwortet auf beiden Ports (1010 und 2220)."),
        diagramImage(imgs.seqUdp.file, imgs.seqUdp.w, imgs.seqUdp.h),
        figCaption("Abbildung 5: Sequenzdiagramm \u2013 UDP Broadcast Discovery"),

        new Paragraph({ children: [new PageBreak()] }),

        heading2("5.3  Cloud-Kommunikation (Bridge \u2192 Shelly Cloud)"),
        bodyText("Die Cloud-Verbindung wird f\u00fcr die Ersteinrichtung ben\u00f6tigt. \u00dcber diesen Weg konfiguriert die Zendure Cloud die lokale UDP-Kommunikation."),
        diagramImage(imgs.seqCloud.file, imgs.seqCloud.w, imgs.seqCloud.h),
        figCaption("Abbildung 6: Sequenzdiagramm \u2013 Cloud-Verbindung und Status-Push"),

        new Paragraph({ children: [new PageBreak()] }),

        heading2("5.4  Sys.SetConfig / Reboot Flow"),
        bodyText("Nach der Cloud-Ersteinrichtung sendet die Zendure Cloud eine Konfiguration f\u00fcr den lokalen UDP-Kanal. Die Bridge verarbeitet dies und startet den UDP RPC Transport."),
        diagramImage(imgs.seqConfig.file, imgs.seqConfig.w, imgs.seqConfig.h),
        figCaption("Abbildung 7: Sequenzdiagramm \u2013 Sys.SetConfig und simulierter Reboot"),

        new Paragraph({ children: [new PageBreak()] }),

        // ═══ 6. KOMPONENTENBESCHREIBUNG ═════════════════════════════════════
        heading1("6  Komponentenbeschreibung"),

        heading2("6.1  MeterData"),
        bodyText("Datenklasse, die die aktuellen Messwerte h\u00e4lt: Leistung (W), Spannung (V), Frequenz (Hz) und akkumulierte Energie (Wh). Der Strom wird dynamisch aus Leistung und Spannung berechnet. Stellt verschiedene Serialisierungsformate bereit:"),
        new Paragraph({ numbering: { reference: "bullets", level: 0 }, children: [new TextRun({ text: "to_em_status(): Vollst\u00e4ndiger 3-Phasen-Status f\u00fcr HTTP/WebSocket (inkl. Power Factor, Apparent Power)", font: "Arial", size: 22 })] }),
        new Paragraph({ numbering: { reference: "bullets", level: 0 }, children: [new TextRun({ text: "to_em_status_udp(): Minimaler Status f\u00fcr UDP-Antworten (nur Leistungsfelder, mit Decimal-Enforce)", font: "Arial", size: 22 })] }),
        new Paragraph({ numbering: { reference: "bullets", level: 0 }, spacing: { after: 200 }, children: [new TextRun({ text: "to_emdata_status(): Energiez\u00e4hler-Daten (kumulierte kWh pro Phase)", font: "Arial", size: 22 })] }),

        heading2("6.2  ShellyBridge"),
        bodyText("Zentrale Klasse, die Konfiguration, Ger\u00e4teidentit\u00e4t (MAC, Device-ID), MeterData-Instanz und WebSocket-Queues verwaltet. Stellt die RPC-Dispatch-Logik bereit, die eingehende JSON-RPC-Anfragen an die passende Handler-Methode weiterleitet."),
        bodyText("Verwaltet au\u00dferdem die simulierte Uptime (_boot_time), Konfigurationsrevision (_cfg_rev) und die UDP RPC-Konfiguration (rpc_udp_dst, rpc_udp_port) die von der Cloud gesetzt wird."),

        heading2("6.3  MqttSubscriber"),
        bodyText("Wrapper um den paho-mqtt Client. L\u00e4uft in einem separaten Thread (paho-mqtt nutzt sein eigenes Threading-Modell). Empf\u00e4ngt Float-Werte vom konfigurierten MQTT-Topic, aktualisiert MeterData und berechnet die akkumulierte Energie basierend auf der Zeitdifferenz seit dem letzten Update."),

        heading2("6.4  HttpServer"),
        bodyText("aiohttp-basierter Webserver auf Port 80. Implementiert das komplette Shelly Gen2 RPC-Protokoll \u00fcber drei Endpunkte:"),
        new Paragraph({ numbering: { reference: "bullets", level: 0 }, children: [new TextRun({ text: "/rpc \u2013 HTTP POST f\u00fcr JSON-RPC-Aufrufe", font: "Arial", size: 22 })] }),
        new Paragraph({ numbering: { reference: "bullets", level: 0 }, children: [new TextRun({ text: "/shelly \u2013 HTTP GET f\u00fcr Ger\u00e4te-Discovery (kurze Ger\u00e4teinfo)", font: "Arial", size: 22 })] }),
        new Paragraph({ numbering: { reference: "bullets", level: 0 }, children: [new TextRun({ text: "/rpc (WebSocket Upgrade) \u2013 Persistente WS-Verbindung f\u00fcr RPC + NotifyStatus", font: "Arial", size: 22 })] }),
        new Paragraph({ numbering: { reference: "bullets", level: 0 }, spacing: { after: 200 }, children: [new TextRun({ text: "/describe \u2013 Ger\u00e4tebeschreibung f\u00fcr Shelly Cloud", font: "Arial", size: 22 })] }),

        heading2("6.5  MdnsRegistrar"),
        bodyText("Registriert zwei mDNS-Services via Zeroconf: _shelly._tcp und _http._tcp. Erm\u00f6glicht die automatische Ger\u00e4te-Discovery durch die Shelly App und Home Assistant. Die Service-Properties enthalten Firmware-Version, Modell und MAC-Adresse."),

        heading2("6.6  UdpBroadcastListener"),
        bodyText("Lauscht auf UDP-Broadcasts an den Ports 1010 und 2220. Beantwortet EM.GetStatus-Anfragen des Zendure Hyper mit kompaktem JSON (ohne Leerzeichen, mit Decimal-Enforce). Dies ist der prim\u00e4re lokale Kommunikationsweg mit < 100ms Latenz."),

        heading2("6.7  UdpRpcTransport"),
        bodyText("Bidirektionaler UDP-Kanal auf Port 8006. Wird erst nach Sys.SetConfig durch die Cloud aktiviert. Sendet periodisch (rate-limited alle 2s) NotifyStatus-Pakete direkt an die IP:Port des Hyper. Empf\u00e4ngt auch eingehende RPC-Requests (EM.GetStatus, Shelly.GetDeviceInfo)."),

        heading2("6.8  CloudClient"),
        bodyText("WebSocket-Client zur Shelly Cloud (WSS). Authentifiziert sich mit dem JWT-Token des echten Shelly Pro 3EM. Pusht alle 30 Sekunden den aktuellen Status. Verarbeitet eingehende RPC-Anfragen der Cloud (Sys.SetConfig, Shelly.Reboot, EM.GetStatus, etc.). Implementiert automatisches Reconnect mit exponentiellem Backoff."),

        new Paragraph({ children: [new PageBreak()] }),

        // ═══ 7. PROTOKOLL-DETAILS ═══════════════════════════════════════════
        heading1("7  Protokoll-Details"),

        heading2("7.1  Shelly Gen2 RPC-Protokoll"),
        bodyText("Die Bridge implementiert das vollst\u00e4ndige Shelly Gen2 RPC-Protokoll. Folgende Methoden sind vollst\u00e4ndig implementiert:"),
        new Table({
          width: { size: 9026, type: WidthType.DXA },
          columnWidths: [3500, 5526],
          rows: [
            new TableRow({ children: [headerCell("Methode", 3500), headerCell("Beschreibung", 5526)] }),
            new TableRow({ children: [dataCell("Shelly.GetDeviceInfo", 3500), dataCell("Ger\u00e4teidentit\u00e4t (Modell, MAC, Firmware, optional Cloud-Key)", 5526)] }),
            new TableRow({ children: [dataCell("Shelly.GetStatus", 3500), dataCell("Vollst\u00e4ndiger Ger\u00e4testatus (alle Komponenten)", 5526)] }),
            new TableRow({ children: [dataCell("Shelly.GetConfig", 3500), dataCell("Vollst\u00e4ndige Ger\u00e4tekonfiguration", 5526)] }),
            new TableRow({ children: [dataCell("Shelly.GetComponents", 3500), dataCell("Komponentenliste (EM, EMData, Sys, WiFi, etc.)", 5526)] }),
            new TableRow({ children: [dataCell("Shelly.ListMethods", 3500), dataCell("Liste aller unterst\u00fctzten RPC-Methoden", 5526)] }),
            new TableRow({ children: [dataCell("EM.GetStatus", 3500), dataCell("Aktuelle Leistungsdaten (3 Phasen)", 5526)] }),
            new TableRow({ children: [dataCell("EMData.GetStatus", 3500), dataCell("Energiez\u00e4hler-Status", 5526)] }),
            new TableRow({ children: [dataCell("EMData.GetData", 3500), dataCell("Historische Energiedaten", 5526)] }),
            new TableRow({ children: [dataCell("Sys.SetConfig", 3500), dataCell("Konfiguration setzen (rpc_udp f\u00fcr Hyper)", 5526)] }),
            new TableRow({ children: [dataCell("Shelly.Reboot", 3500), dataCell("Simulierter Neustart (Uptime-Reset)", 5526)] }),
          ],
        }),
        bodyText("Zus\u00e4tzlich werden ca. 60 weitere Methoden als Stubs implementiert, die leere oder Standard-Antworten liefern. Dies ist f\u00fcr die Kompatibilit\u00e4t mit der Shelly App erforderlich."),

        heading2("7.2  Decimal-Enforce"),
        bodyText("Zendure und Marstek parsen JSON-Leistungswerte als Strings und erwarten einen Dezimalpunkt. Die Funktion _decimal_enforce() stellt sicher, dass ganzzahlige Werte (z.B. 0, 100) als 0.001 bzw. 100.001 gesendet werden. Dies verhindert Parsing-Fehler auf dem Hyper."),

        heading2("7.3  Compact JSON"),
        bodyText("UDP-Antworten verwenden kompaktes JSON ohne Leerzeichen (separators=(',',':')). Dies entspricht dem Verhalten der echten Shelly-Firmware und minimiert die UDP-Paketgröße."),

        heading2("7.4  State-Persistenz"),
        bodyText("Die Bridge speichert den rpc_udp_dst-Wert (das UDP-Ziel für Push-Nachrichten an den Hyper 2000) in einer State-Datei (config.state.json). So bleibt die WiFi-Konfiguration über Neustarts erhalten und der Hyper muss nicht erneut über die Cloud konfiguriert werden."),
        new Paragraph({ numbering: { reference: "bullets", level: 0 }, children: [new TextRun({ text: "Beim Start: State-Datei wird geladen und rpc_udp_dst wiederhergestellt", font: "Arial", size: 22 })] }),
        new Paragraph({ numbering: { reference: "bullets", level: 0 }, children: [new TextRun({ text: "Bei Sys.SetConfig: State-Datei wird aktualisiert", font: "Arial", size: 22 })] }),
        new Paragraph({ numbering: { reference: "bullets", level: 0 }, spacing: { after: 200 }, children: [new TextRun({ text: "Pfad: config.state.json (neben config.yaml)", font: "Arial", size: 22 })] }),

        heading2("7.5  WiFi-Stabilität"),
        bodyText("Damit der Zendure Hyper 2000 dauerhaft im lokalen WiFi-Modus bleibt und nicht auf Cloud zurückfällt, implementiert die Bridge folgende Maßnahmen:"),
        new Paragraph({ numbering: { reference: "bullets", level: 0 }, children: [new TextRun({ text: "Push-Intervall 5s: NotifyStatus wird alle 5 Sekunden per UDP gepusht (statt vorher 10s)", font: "Arial", size: 22 })] }),
        new Paragraph({ numbering: { reference: "bullets", level: 0 }, children: [new TextRun({ text: "Crash-sichere Push-Loop: Ausnahmen werden gefangen und geloggt, statt den Push-Mechanismus zu stoppen", font: "Arial", size: 22 })] }),
        new Paragraph({ numbering: { reference: "bullets", level: 0 }, children: [new TextRun({ text: "Korrektes dst-Feld: Broadcast-Antworten setzen dst auf die src des anfragenden Geräts", font: "Arial", size: 22 })] }),
        new Paragraph({ numbering: { reference: "bullets", level: 0 }, children: [new TextRun({ text: "Peer-ID Tracking: NotifyStatus Push nutzt die gelernte peer_id des Hyper als dst", font: "Arial", size: 22 })] }),
        new Paragraph({ numbering: { reference: "bullets", level: 0 }, spacing: { after: 200 }, children: [new TextRun({ text: "State-Persistenz: rpc_udp_dst wird bei Sys.SetConfig gespeichert und beim Start wiederhergestellt", font: "Arial", size: 22 })] }),

        new Paragraph({ children: [new PageBreak()] }),

        // ═══ 8. VORAUSSETZUNGEN ═════════════════════════════════════════════
        heading1("8  Voraussetzungen"),

        new Table({
          width: { size: 9026, type: WidthType.DXA },
          columnWidths: [2500, 6526],
          rows: [
            new TableRow({ children: [headerCell("Anforderung", 2500), headerCell("Details", 6526)] }),
            new TableRow({ children: [dataCell("Hardware", 2500), dataCell("Raspberry Pi (oder Linux-Rechner) im gleichen Netzwerk wie der Hyper", 6526)] }),
            new TableRow({ children: [dataCell("Python", 2500), dataCell("Python 3.9 oder neuer", 6526)] }),
            new TableRow({ children: [dataCell("MQTT-Broker", 2500), dataCell("Erreichbar im LAN (z.B. Mosquitto), Topic liefert Float-Werte in Watt", 6526)] }),
            new TableRow({ children: [dataCell("Port 80", 2500), dataCell("Muss frei sein \u2013 Shelly App/Hyper verbinden immer auf Port 80", 6526)] }),
            new TableRow({ children: [dataCell("Root-Rechte", 2500), dataCell("Erforderlich f\u00fcr Ports < 1024 und mDNS-Multicast", 6526)] }),
            new TableRow({ children: [dataCell("Echtes Shelly", 2500), dataCell("Muss ausgeschaltet sein wenn Cloud aktiviert (gleicher JWT-Token)", 6526)] }),
            new TableRow({ children: [dataCell("Cloud-Key", 2500), dataCell("JWT-Token vom echten Shelly Pro 3EM (\u00fcber Shelly.GetDeviceInfo mit ident=true)", 6526)] }),
          ],
        }),

        new Paragraph({ children: [new PageBreak()] }),

        // ═══ 9. INSTALLATION ════════════════════════════════════════════════
        heading1("9  Schritt-f\u00fcr-Schritt Installation"),

        heading2("9.1  Dateien kopieren"),
        bodyText("Alle Dateien auf den Raspberry Pi kopieren:"),
        new Paragraph({ spacing: { after: 60 }, children: [new TextRun({ text: "sudo mkdir -p /opt/shelly-bridge", font: "Courier New", size: 20 })] }),
        new Paragraph({ spacing: { after: 200 }, children: [new TextRun({ text: "sudo cp shelly_bridge.py config.yaml requirements.txt shelly-bridge.service /opt/shelly-bridge/", font: "Courier New", size: 20 })] }),

        heading2("9.2  Abh\u00e4ngigkeiten installieren"),
        new Paragraph({ spacing: { after: 60 }, children: [new TextRun({ text: "cd /opt/shelly-bridge", font: "Courier New", size: 20 })] }),
        new Paragraph({ spacing: { after: 200 }, children: [new TextRun({ text: "sudo pip3 install -r requirements.txt", font: "Courier New", size: 20 })] }),

        heading2("9.3  Konfiguration anpassen"),
        bodyText("Die Datei config.yaml editieren (siehe Kapitel 10 f\u00fcr Details):"),
        new Paragraph({ spacing: { after: 200 }, children: [new TextRun({ text: "sudo nano /opt/shelly-bridge/config.yaml", font: "Courier New", size: 20 })] }),

        heading2("9.4  Manuell testen"),
        new Paragraph({ spacing: { after: 60 }, children: [new TextRun({ text: "sudo python3 /opt/shelly-bridge/shelly_bridge.py -v     # INFO-Level", font: "Courier New", size: 20 })] }),
        new Paragraph({ spacing: { after: 200 }, children: [new TextRun({ text: "sudo python3 /opt/shelly-bridge/shelly_bridge.py -vv    # DEBUG-Level", font: "Courier New", size: 20 })] }),

        heading2("9.5  Als systemd-Service installieren"),
        new Paragraph({ spacing: { after: 60 }, children: [new TextRun({ text: "sudo cp /opt/shelly-bridge/shelly-bridge.service /etc/systemd/system/", font: "Courier New", size: 20 })] }),
        new Paragraph({ spacing: { after: 60 }, children: [new TextRun({ text: "sudo systemctl daemon-reload", font: "Courier New", size: 20 })] }),
        new Paragraph({ spacing: { after: 60 }, children: [new TextRun({ text: "sudo systemctl enable shelly-bridge", font: "Courier New", size: 20 })] }),
        new Paragraph({ spacing: { after: 200 }, children: [new TextRun({ text: "sudo systemctl start shelly-bridge", font: "Courier New", size: 20 })] }),

        heading2("9.6  Docker (alternativ)"),
        new Paragraph({ spacing: { after: 60 }, children: [new TextRun({ text: "docker compose up -d", font: "Courier New", size: 20 })] }),
        bodyText("Ben\u00f6tigt network_mode: host f\u00fcr mDNS-Multicast und UDP-Broadcast-Zugriff."),

        heading2("9.7  Status pr\u00fcfen"),
        new Paragraph({ spacing: { after: 60 }, children: [new TextRun({ text: "sudo systemctl status shelly-bridge", font: "Courier New", size: 20 })] }),
        new Paragraph({ spacing: { after: 200 }, children: [new TextRun({ text: "sudo journalctl -u shelly-bridge -f", font: "Courier New", size: 20 })] }),

        new Paragraph({ children: [new PageBreak()] }),

        // ═══ 10. KONFIGURATION ══════════════════════════════════════════════
        heading1("10  Konfiguration (config.yaml)"),

        new Table({
          width: { size: 9026, type: WidthType.DXA },
          columnWidths: [2800, 2000, 4226],
          rows: [
            new TableRow({ children: [headerCell("Parameter", 2800), headerCell("Standard", 2000), headerCell("Beschreibung", 4226)] }),
            new TableRow({ children: [dataCell("mqtt.broker", 2800), dataCell("192.168.178.16", 2000), dataCell("IP-Adresse des MQTT-Brokers", 4226)] }),
            new TableRow({ children: [dataCell("mqtt.port", 2800), dataCell("1883", 2000), dataCell("MQTT-Port", 4226)] }),
            new TableRow({ children: [dataCell("mqtt.topic", 2800), dataCell("power/current", 2000), dataCell("Topic mit Watt-Werten als Float", 4226)] }),
            new TableRow({ children: [dataCell("mqtt.username", 2800), dataCell("(leer)", 2000), dataCell("MQTT-Benutzername", 4226)] }),
            new TableRow({ children: [dataCell("mqtt.password", 2800), dataCell("(leer)", 2000), dataCell("MQTT-Passwort", 4226)] }),
            new TableRow({ children: [dataCell("device.mac", 2800), dataCell("\u2013", 2000), dataCell("MAC des echten Shelly Pro 3EM (kritisch!)", 4226)] }),
            new TableRow({ children: [dataCell("device.http_port", 2800), dataCell("80", 2000), dataCell("HTTP-Port (MUSS 80 sein)", 4226)] }),
            new TableRow({ children: [dataCell("cloud.enabled", 2800), dataCell("true", 2000), dataCell("Cloud-Verbindung aktivieren", 4226)] }),
            new TableRow({ children: [dataCell("cloud.server", 2800), dataCell("shelly-171-eu...", 2000), dataCell("Shelly Cloud Server-Adresse", 4226)] }),
            new TableRow({ children: [dataCell("cloud.key", 2800), dataCell("\u2013", 2000), dataCell("JWT-Token (an MAC gebunden)", 4226)] }),
            new TableRow({ children: [dataCell("wifi_ssid", 2800), dataCell("WiFi", 2000), dataCell("Kosmetisch: Anzeige in der App", 4226)] }),
          ],
        }),

        bodyText(""),
        bodyTextBold("Wichtig zur MAC-Adresse:"),
        new Paragraph({ numbering: { reference: "bullets", level: 0 }, children: [new TextRun({ text: "Muss die MAC des echten Shelly Pro 3EM sein (wenn Cloud aktiviert)", font: "Arial", size: 22 })] }),
        new Paragraph({ numbering: { reference: "bullets", level: 0 }, children: [new TextRun({ text: "Muss konstant bleiben \u2013 \u00c4nderungen erzeugen ein neues Ger\u00e4t in der App", font: "Arial", size: 22 })] }),
        new Paragraph({ numbering: { reference: "bullets", level: 0 }, spacing: { after: 200 }, children: [new TextRun({ text: "Der JWT-Token ist an die MAC gebunden \u2013 Inkonsistenzen f\u00fchren zu Auth-Fehlern", font: "Arial", size: 22 })] }),

        new Paragraph({ children: [new PageBreak()] }),

        // ═══ 11. FEHLERBEHEBUNG ═════════════════════════════════════════════
        heading1("11  Fehlerbehebung"),

        new Table({
          width: { size: 9026, type: WidthType.DXA },
          columnWidths: [2600, 2800, 3626],
          rows: [
            new TableRow({ children: [headerCell("Problem", 2600), headerCell("Ursache", 2800), headerCell("L\u00f6sung", 3626)] }),
            new TableRow({ children: [dataCell("\"Ger\u00e4t inaktiv\" in App", 2600), dataCell("Port \u2260 80", 2800), dataCell("http_port: 80 in config.yaml", 3626)] }),
            new TableRow({ children: [dataCell("Ger\u00e4t nicht gefunden", 2600), dataCell("mDNS nicht erreichbar", 2800), dataCell("Gleiches Subnetz pr\u00fcfen", 3626)] }),
            new TableRow({ children: [dataCell("Hyper: kein Smart CT", 2600), dataCell("Cloud nicht aktiv", 2800), dataCell("Cloud aktivieren, Key pr\u00fcfen", 3626)] }),
            new TableRow({ children: [dataCell("Doppelte Ger\u00e4te", 2600), dataCell("MAC ge\u00e4ndert", 2800), dataCell("Ger\u00e4te l\u00f6schen, MAC konstant", 3626)] }),
            new TableRow({ children: [dataCell("address in use", 2600), dataCell("Port 80 belegt", 2800), dataCell("Anderen Dienst stoppen, HA neustarten", 3626)] }),
            new TableRow({ children: [dataCell("MQTT-Fehler", 2600), dataCell("Broker nicht erreichbar", 2800), dataCell("Broker-IP und Topic pr\u00fcfen", 3626)] }),
            new TableRow({ children: [dataCell("Hyper wechselt auf Cloud", 2600), dataCell("Push-Loop abgest\u00fcrzt / State verloren", 2800), dataCell("Bridge neustarten, Logs pr\u00fcfen", 3626)] }),
            new TableRow({ children: [dataCell("systemctl stop h\u00e4ngt", 2600), dataCell("Alter Code ohne Signal-Handler", 2800), dataCell("Neue Version deployen (os._exit)", 3626)] }),
          ],
        }),

        new Paragraph({ children: [new PageBreak()] }),

        // ═══ 12. GLOSSAR ════════════════════════════════════════════════════
        heading1("12  Glossar"),

        new Table({
          width: { size: 9026, type: WidthType.DXA },
          columnWidths: [2800, 6226],
          rows: [
            new TableRow({ children: [headerCell("Begriff", 2800), headerCell("Erkl\u00e4rung", 6226)] }),
            new TableRow({ children: [dataCell("Shelly Pro 3EM", 2800), dataCell("3-Phasen Energiemessger\u00e4t von Allterco (Shelly). Gen2-Serie mit JSON-RPC Protokoll.", 6226)] }),
            new TableRow({ children: [dataCell("Zendure Hyper 2000", 2800), dataCell("Balkonkraftwerk-Speicher mit Smart CT Modus, der Shelly-Ger\u00e4te zur Verbrauchsmessung nutzt.", 6226)] }),
            new TableRow({ children: [dataCell("Smart CT Modus", 2800), dataCell("Betriebsmodus des Hyper, der die Einspeisung basierend auf dem aktuellen Hausverbrauch regelt.", 6226)] }),
            new TableRow({ children: [dataCell("JSON-RPC", 2800), dataCell("Protokollstandard f\u00fcr Remote Procedure Calls mit JSON-Serialisierung.", 6226)] }),
            new TableRow({ children: [dataCell("mDNS / Zeroconf", 2800), dataCell("Multicast DNS f\u00fcr automatische Service-Discovery im lokalen Netzwerk.", 6226)] }),
            new TableRow({ children: [dataCell("MQTT", 2800), dataCell("Message Queuing Telemetry Transport \u2013 leichtgewichtiges Messaging-Protokoll f\u00fcr IoT.", 6226)] }),
            new TableRow({ children: [dataCell("WSS", 2800), dataCell("WebSocket Secure \u2013 verschl\u00fcsselte WebSocket-Verbindung.", 6226)] }),
            new TableRow({ children: [dataCell("JWT", 2800), dataCell("JSON Web Token \u2013 Authentifizierungstoken f\u00fcr die Shelly Cloud.", 6226)] }),
            new TableRow({ children: [dataCell("Decimal-Enforce", 2800), dataCell("Technik, die sicherstellt, dass JSON-Zahlen einen Dezimalpunkt enthalten (f\u00fcr Zendure-Parser).", 6226)] }),
            new TableRow({ children: [dataCell("Compact JSON", 2800), dataCell("JSON ohne Leerzeichen (separators=(',',':')). Spart Bytes in UDP-Paketen.", 6226)] }),
            new TableRow({ children: [dataCell("paho-mqtt", 2800), dataCell("Python MQTT-Client-Bibliothek der Eclipse Foundation.", 6226)] }),
            new TableRow({ children: [dataCell("aiohttp", 2800), dataCell("Asynchroner HTTP-Server/Client f\u00fcr Python asyncio.", 6226)] }),
          ],
        }),
      ],
    },
  ],
});

// ─── Write file ─────────────────────────────────────────────────────────────
Packer.toBuffer(doc).then(buffer => {
  const out = path.join(__dirname, "Shelly_Pro_3EM_Bridge_Architekturdokumentation.docx");
  fs.writeFileSync(out, buffer);
  console.log("Document generated successfully:", out);
}).catch(err => {
  console.error("Error:", err);
  process.exit(1);
});
