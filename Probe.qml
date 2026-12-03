import QtQuick
import Quickshell.Io

// Shared state probe for somacomarchy.imbuuid-mem.
//
// Runs bin/mem-probe on an interval and parses its single JSON
// status object: the memory DB's path and totals, the kind
// registry with per-kind counts, the most recent records, and
// this panel's own settings. The QML never invents state — a
// field the probe could not read stays null and the surface
// says so.
//
// Path seam (UNVERIFIED in the real shell, same note as the
// estate's other probes): the script path is derived from this
// file's own URL via Qt.resolvedUrl, standard Quickshell
// behavior.
Item {
  id: root
  visible: false

  property int intervalSec: 15

  // Parsed probe output; null until the first probe lands.
  property var status: null
  // "unknown" | "ready" | "error"
  property string state: "unknown"
  property string error: ""

  readonly property string pluginDir: {
    var url = String(Qt.resolvedUrl("."))
    return url.replace(/^file:\/\//, "")
  }
  readonly property string probePath: pluginDir + "bin/mem-probe"

  Process {
    id: probeProcess
    running: false
    command: [root.probePath]

    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: root.apply(text)
    }
  }

  Timer {
    interval: Math.max(5, root.intervalSec) * 1000
    running: true
    repeat: true
    onTriggered: root.refresh()
  }

  Component.onCompleted: refresh()

  function refresh() {
    if (!probeProcess.running) probeProcess.running = true
  }

  function apply(output) {
    var parsed = null
    try {
      parsed = JSON.parse(String(output || ""))
    } catch (e) {
      parsed = null
    }
    if (!parsed || typeof parsed !== "object") {
      root.error = "probe returned no readable status"
      root.state = "unknown"
      return
    }
    root.status = parsed
    root.error = parsed.error || ""
    root.state = parsed.error ? "error" : (parsed.db ? "ready" : "unknown")
  }

  // Convenience views over the raw status.
  readonly property var db: status && status.db ? status.db : null
  readonly property string dbPath: db && db.path ? String(db.path) : ""
  readonly property int recordCount: db ? Number(db.records || 0) : 0
  readonly property int supersededCount: db ? Number(db.superseded || 0) : 0
  readonly property int liveCount: db ? Number(db.live || 0) : 0
  readonly property var kinds: status && Array.isArray(status.kinds)
    ? status.kinds : []
  readonly property var recent: status && Array.isArray(status.recent)
    ? status.recent : []

  // This panel's settings, as persisted by bin/mem-state
  // (defaults merged there). Null until the first probe lands;
  // the panel falls back to the documented defaults meanwhile.
  readonly property var settings: status && status.settings
    ? status.settings : null
  readonly property int contextBudget: settings
    && settings.contextBudget !== undefined && settings.contextBudget !== null
    ? Number(settings.contextBudget) : 4000
  readonly property int contextTopK: settings
    && settings.contextTopK !== undefined && settings.contextTopK !== null
    ? Number(settings.contextTopK) : 5
  readonly property bool expanded: !!(settings && settings.expanded)
  readonly property string activeTab: settings
    && settings.activeTab ? String(settings.activeTab) : "log"

  // State-tab surface (SOM-DOC-11037): the plugin's identity
  // from its shipped manifest, the state footprint, the last
  // verdicts, and the import bridge's state — all fields the
  // probe read, none invented here.
  readonly property var plugin: status && status.plugin
    ? status.plugin : null
  readonly property string pluginVersion: plugin && plugin.version
    ? String(plugin.version) : ""
  readonly property var footprint: status && status.footprint
    ? status.footprint : null
  readonly property var verdicts: status
    && Array.isArray(status.verdicts) ? status.verdicts : []
  readonly property var importState: status && status.import
    ? status.import : null
}
