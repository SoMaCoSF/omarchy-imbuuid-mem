// Ghost Catalog: SOM-DOC-11009, SOM-DOC-11037 | somacomarchy.imbuuid-mem | SoMaCoSF
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import qs.Commons

// somacomarchy.imbuuid-mem panel: the provenance workbench —
// the window onto the stack's memory DB, the IMBUUID-keyed,
// append-only store every stack element writes to and reads
// from (founder directive, 2026-12-02).
//
// v0.2.0 (SOM-DOC-11037) makes it the workbench the panel
// standard (SOM-DOC-11033 Part 3) designs: five tabs, each a
// capability seat declaring its controls, its records, and its
// state —
//   Log        the home view: the recent-records stream
//              (superseded shown, marked), the kind registry,
//              the import/export bridge. This is the v0.1.0
//              panel's content, promoted to a tab.
//   DB View    browse/search by provenance fields; the
//              primary gesture is the exact-set pull
//              (mem-pull): pick provenance values, get exactly
//              that set, its count + digest stated before it
//              is shown. Keyword search stays, labeled as a
//              content ranking, never a substitute for a pull.
//   Provenance the provops language (pull / replay / audit /
//              validate) run as flows: pulled set -> gate ->
//              kept / superseded / decayed / blocked ports ->
//              the conservation line as the verdict's spine.
//   State      this panel's own current truth (the standard's
//              reference implementation): identity + update
//              state, store health, state footprint, records
//              by kind, last verdicts, and the panel's
//              settings — all rendered from the probe.
//   Docs       the shipped docs (README, BUILD, LEANN note)
//              read in-panel from the shipped files.
// The active tab persists (bin/mem-state), so the panel
// reopens as it was left.
//
// The store is append-only: nothing in this panel edits or
// deletes a record. A correction is a new record that
// supersedes, written through mem-add by whichever element
// owns the fact. Provops never writes either — each op
// receipts itself as a kind `panel` record and that receipt
// is its only write.
Item {
  id: root

  property var settings: ({})

  // Host-injected by the panel Loader (shell.pluginShellFor
  // facade): summon/hide/toggle scoped to this plugin.
  property var shell: null
  property bool closingFromHost: false

  readonly property bool opened: window.visible
  property string notice: ""

  readonly property string pluginDir: {
    var url = String(Qt.resolvedUrl("."))
    return url.replace(/^file:\/\//, "")
  }
  readonly property string binDir: pluginDir + "bin/"
  readonly property string statePath: binDir + "mem-state"

  property bool settingsLoaded: false
  property int contextBudget: 4000
  property int contextTopK: 5
  property bool expanded: false
  property string activeTab: "log"

  // Last search: results array plus the line that says what
  // happened (count, or the real reason nothing came back).
  property var searchResults: null
  property string searchNote: ""

  // DB View pull: the last mem-pull result, whole.
  property var pullResult: null
  property string pullNote: ""

  // Provenance tab: the last provop result, whole, plus the
  // op that produced it.
  property var provResult: null
  property string provOp: ""
  property string provNote: ""

  // Docs seat: the shipped doc list and the open document.
  property var docList: []
  property string docName: ""
  property string docText: ""

  // Update (contract SOM-DOC-11016): the typed check result,
  // the gloss readout, and the apply verdict line.
  property var updateCheck: null
  property string updateState: ""
  property string updateNote: ""
  property string updateVerdict: ""

  function open(payloadJson) {
    window.visible = true
    probe.refresh()
  }

  // Host-initiated close (`shell hide`): flip visibility without
  // notifying the host back; it already knows.
  function close() {
    closingFromHost = true
    window.visible = false
    closingFromHost = false
  }

  // User-initiated close (window chrome / Esc): tell the shell so
  // its open-state map stays consistent.
  function requestClose() {
    if (shell && typeof shell.hide === "function")
      shell.hide("somacomarchy.imbuuid-mem")
    else window.visible = false
  }

  function applySettings() {
    if (settingsLoaded || !probe.settings) return
    settingsLoaded = true
    contextBudget = probe.contextBudget
    contextTopK = probe.contextTopK
    expanded = probe.expanded
    if (["log", "db", "provenance", "state", "docs"]
        .indexOf(probe.activeTab) >= 0)
      activeTab = probe.activeTab
  }

  function saveSetting(key, value) {
    stateProcess.command = [statePath, "set", key, String(value)]
    stateProcess.running = true
  }

  function selectTab(name) {
    if (root.activeTab === name) return
    root.activeTab = name
    root.saveSetting("activeTab", name)
    if (name === "docs" && root.docList.length === 0) loadDocList()
  }

  // One JSON object back from an action script (mem-kind,
  // mem-import, mem-export): an "error" field is a failure with
  // its real reason; anything else is reported by `okText`.
  function onActionDone(text, okText) {
    var parsed = null
    try {
      parsed = JSON.parse(String(text || ""))
    } catch (e) {
      parsed = null
    }
    if (!parsed) {
      root.notice = "the action returned nothing readable"
    } else if (parsed.error) {
      root.notice = String(parsed.error)
    } else {
      root.notice = okText(parsed)
    }
    probe.refresh()
  }

  function addKind() {
    var name = kindNameField.text.trim()
    if (name === "" || kindProcess.running) return
    kindProcess.command = [binDir + "mem-kind", "add", name,
                           kindDescField.text.trim()]
    kindProcess.running = true
  }

  function runSearch() {
    var query = searchField.text.trim()
    if (searchProcess.running) return
    root.searchNote = "searching…"
    searchProcess.command = [binDir + "mem-search", query, "--limit", "12"]
    searchProcess.running = true
  }

  function onSearchDone(text) {
    var parsed = null
    try {
      parsed = JSON.parse(String(text || ""))
    } catch (e) {
      parsed = null
    }
    if (!parsed || !parsed.results) {
      root.searchResults = null
      root.searchNote = "search returned nothing readable"
      return
    }
    root.searchResults = parsed.results
    root.searchNote = parsed.count === 0
      ? "no records match — superseded records are excluded from search"
      : parsed.count + " record(s), best first — the same ranking mem-context injects into asks"
  }

  // Selector args shared by the DB View pull and the
  // Provenance ops: field=value pairs from whichever fields
  // the operator filled in. Provenance fields only.
  function selectorArgs(kindF, surfaceF, sourceF, threadF) {
    var args = []
    if (kindF.text.trim() !== "") args.push("kind=" + kindF.text.trim())
    if (surfaceF.text.trim() !== "") args.push("surface=" + surfaceF.text.trim())
    if (sourceF.text.trim() !== "") args.push("source=" + sourceF.text.trim())
    if (threadF.text.trim() !== "") args.push("thread=" + threadF.text.trim())
    return args
  }

  function runPull() {
    if (pullProcess.running) return
    var args = selectorArgs(pullKindField, pullSurfaceField,
                            pullSourceField, pullThreadField)
    if (pullSinceField.text.trim() !== "")
      args.push("--since", pullSinceField.text.trim())
    if (pullUntilField.text.trim() !== "")
      args.push("--until", pullUntilField.text.trim())
    root.pullNote = "pulling the exact set…"
    pullProcess.command = [binDir + "mem-pull"].concat(args)
    pullProcess.running = true
  }

  function onPullDone(text) {
    var parsed = null
    try {
      parsed = JSON.parse(String(text || ""))
    } catch (e) {
      parsed = null
    }
    if (!parsed) {
      root.pullResult = null
      root.pullNote = "pull returned nothing readable"
      return
    }
    if (parsed.error) {
      root.pullResult = null
      root.pullNote = String(parsed.error)
      return
    }
    root.pullResult = parsed
    root.pullNote = parsed.verdict + "  ·  digest "
      + String(parsed.set.digest).substring(0, 12) + "…"
    probe.refresh()
  }

  function runProvop(op) {
    if (provProcess.running) return
    var args = selectorArgs(provKindField, provSurfaceField,
                            provSourceField, provThreadField)
    if (op === "validate" && provIdField.text.trim() !== "")
      args.push("--id", provIdField.text.trim())
    root.provOp = op
    root.provNote = "running " + op + "…"
    provProcess.command = [binDir + "mem-" + op].concat(args)
    provProcess.running = true
  }

  function onProvDone(text) {
    var parsed = null
    try {
      parsed = JSON.parse(String(text || ""))
    } catch (e) {
      parsed = null
    }
    if (!parsed) {
      root.provResult = null
      root.provNote = "the op returned nothing readable"
      return
    }
    if (parsed.error) {
      root.provResult = null
      root.provNote = String(parsed.error)
      return
    }
    root.provResult = parsed
    root.provNote = ""
    probe.refresh()
  }

  function loadDocList() {
    if (docListProcess.running) return
    docListProcess.command = [binDir + "mem-doc"]
    docListProcess.running = true
  }

  function openDoc(name) {
    if (docProcess.running) return
    root.docName = name
    root.docText = "reading " + name + "…"
    docProcess.command = [binDir + "mem-doc", name]
    docProcess.running = true
  }

  function runUpdateCheck() {
    if (updateCheckProcess.running) return
    root.updateNote = "checking…"
    updateCheckProcess.command = [binDir + "mem-update-check"]
    updateCheckProcess.running = true
  }

  function onUpdateCheckDone(text) {
    var parsed = null
    try {
      parsed = JSON.parse(String(text || ""))
    } catch (e) {
      parsed = null
    }
    if (!parsed || !parsed.components || !parsed.components.length) {
      root.updateCheck = null
      root.updateState = ""
      root.updateNote = "the check returned nothing readable"
      return
    }
    var comp = parsed.components[0]
    root.updateCheck = parsed
    root.updateState = String(comp.state || "unknown")
    var cur = comp.current && comp.current.version
      ? comp.current.version : "?"
    var up = comp.upstream && comp.upstream.version
      ? comp.upstream.version : null
    if (comp.state === "current")
      root.updateNote = "Up to date (" + cur + ")"
    else if (comp.state === "available")
      root.updateNote = "Update available: " + cur + " → " + up
    else if (comp.state === "ahead")
      root.updateNote = "This build (" + cur + ") is ahead of the published "
        + up + " — nothing to install"
    else
      root.updateNote = "Could not check — "
        + (comp.reason || "no reason given")
  }

  function runUpdate() {
    if (updateProcess.running || root.updateState !== "available") return
    root.updateVerdict = "updating…"
    updateProcess.command = [binDir + "mem-update"]
    updateProcess.running = true
  }

  function onUpdateDone(text) {
    var lines = String(text || "").trim().split("\n")
    var verdict = ""
    for (var i = lines.length - 1; i >= 0; i--) {
      if (lines[i].indexOf("verdict:") === 0) { verdict = lines[i]; break }
    }
    root.updateVerdict = verdict !== "" ? verdict
      : "the update returned no verdict line"
    root.updateState = ""
    root.updateCheck = null
    probe.refresh()
  }

  Probe {
    id: probe
    intervalSec: 15
    onStatusChanged: root.applySettings()
  }

  Process {
    id: stateProcess
    running: false
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: probe.refresh()
    }
  }

  Process {
    id: kindProcess
    running: false
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: function (text) {
        root.onActionDone(text, function (k) {
          kindNameField.text = ""
          kindDescField.text = ""
          return "kind “" + k.name + "” registered — writers can use it now"
        })
      }
    }
  }

  Process {
    id: importProcess
    running: false
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: function (text) {
        root.onActionDone(text, function (r) {
          return r.missing
            ? "no shared mem.jsonl found at " + r.path + " — nothing to import"
            : "import: " + r.imported + " new, " + r.skipped
              + " already present, " + r.badLines + " unreadable lines"
        })
      }
    }
  }

  Process {
    id: exportProcess
    running: false
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: function (text) {
        root.onActionDone(text, function (r) {
          return "exported " + r.count + " records to " + r.path
        })
      }
    }
  }

  Process {
    id: searchProcess
    running: false
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: function (text) { root.onSearchDone(text) }
    }
  }

  Process {
    id: pullProcess
    running: false
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: function (text) { root.onPullDone(text) }
    }
  }

  Process {
    id: provProcess
    running: false
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: function (text) { root.onProvDone(text) }
    }
  }

  Process {
    id: docListProcess
    running: false
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: function (text) {
        var parsed = null
        try {
          parsed = JSON.parse(String(text || ""))
        } catch (e) {
          parsed = null
        }
        root.docList = parsed && parsed.docs ? parsed.docs : []
      }
    }
  }

  Process {
    id: docProcess
    running: false
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: function (text) { root.docText = String(text || "") }
    }
  }

  Process {
    id: updateCheckProcess
    running: false
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: function (text) { root.onUpdateCheckDone(text) }
    }
  }

  Process {
    id: updateProcess
    running: false
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: function (text) { root.onUpdateDone(text) }
    }
  }

  Process {
    id: restartProcess
    running: false
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: function (text) {
        root.notice = String(text || "").trim()
      }
    }
  }

  FloatingWindow {
    id: window
    title: "Memory"
    color: Color.popups.background
    implicitWidth: Math.min(root.expanded ? 860 : 620,
      Screen.width > 0 ? Screen.width - 40 : 620)
    implicitHeight: Math.min(root.expanded ? 900 : 700,
      Screen.height > 0 ? Screen.height - 60 : 700)
    visible: false

    onVisibleChanged: {
      if (!visible && !root.closingFromHost) root.requestClose()
    }

    Rectangle {
      anchors.fill: parent
      color: Color.popups.background
      radius: Style.cornerRadius
      focus: true
      Keys.onEscapePressed: root.requestClose()

      Flickable {
        id: flick
        anchors.fill: parent
        anchors.margins: Style.space(16)
        contentWidth: width
        contentHeight: panelCol.implicitHeight
        clip: true
        interactive: contentHeight > height
        ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

        ColumnLayout {
          id: panelCol
          width: flick.width
          spacing: Style.space(10)

          RowLayout {
            Layout.fillWidth: true
            spacing: Style.space(8)

            // The Imbue hex mark: gold means live/active in
            // estate grammar — here, a store with records in it.
            Canvas {
              id: hexMark
              width: 22
              height: 22
              property bool live: probe.state === "ready" && probe.recordCount > 0
              onLiveChanged: requestPaint()
              onPaint: {
                var ctx = getContext("2d")
                ctx.reset()
                var w = width, h = height, cx = w / 2, cy = h / 2
                var r = Math.min(w, h) / 2 - 1
                ctx.beginPath()
                for (var i = 0; i < 6; i++) {
                  var a = Math.PI / 3 * i - Math.PI / 2
                  var x = cx + r * Math.cos(a), y = cy + r * Math.sin(a)
                  if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y)
                }
                ctx.closePath()
                ctx.fillStyle = live ? "#C9A227"
                  : Qt.darker(Color.foreground, 1.8)
                ctx.fill()
              }
            }

            Text {
              text: "Memory"
              color: Color.foreground
              font.pixelSize: Style.font.title || Style.font.body
              font.bold: true
            }

            Text {
              Layout.fillWidth: true
              text: probe.state === "ready"
                ? probe.recordCount + " records  ·  " + probe.kinds.length
                  + " kinds  ·  " + probe.supersededCount + " superseded"
                : probe.state === "error" ? "store error" : "checking…"
              color: Qt.darker(Color.foreground, 1.5)
              font.pixelSize: Style.font.caption
            }

            Button {
              text: root.expanded ? "Shrink" : "Expand"
              onClicked: {
                root.expanded = !root.expanded
                root.saveSetting("expanded", root.expanded)
              }
            }

            Button {
              text: "Refresh"
              onClicked: probe.refresh()
            }
          }

          Text {
            Layout.fillWidth: true
            visible: root.notice !== ""
            text: root.notice
            color: "#c0392b"
            font.pixelSize: Style.font.caption
            wrapMode: Text.Wrap
          }

          GroupBox {
            Layout.fillWidth: true
            title: "Store error"
            visible: probe.state === "error"

            Text {
              anchors.fill: parent
              text: probe.error
              color: Color.foreground
              font.pixelSize: Style.font.body
              wrapMode: Text.Wrap
            }
          }

          // The tab bar: tabs are capability seats (the tab
          // model, SOM-DOC-11031). The active tab persists, so
          // the panel reopens where it was left.
          RowLayout {
            Layout.fillWidth: true
            spacing: Style.space(6)

            Button {
              text: "Log"
              font.bold: root.activeTab === "log"
              onClicked: root.selectTab("log")
            }

            Button {
              text: "DB View"
              font.bold: root.activeTab === "db"
              onClicked: root.selectTab("db")
            }

            Button {
              text: "Provenance"
              font.bold: root.activeTab === "provenance"
              onClicked: root.selectTab("provenance")
            }

            Button {
              text: "State"
              font.bold: root.activeTab === "state"
              onClicked: root.selectTab("state")
            }

            Button {
              text: "Docs"
              font.bold: root.activeTab === "docs"
              onClicked: root.selectTab("docs")
            }

            Item { Layout.fillWidth: true }
          }

          // ---- Log tab: the home view (the v0.1.0 panel's
          // content, promoted to a tab). ----
          ColumnLayout {
            Layout.fillWidth: true
            visible: root.activeTab === "log"
            spacing: Style.space(10)

            Text {
              Layout.fillWidth: true
              text: "The log: every record the store holds, newest first. Superseded records stay, marked — the tail is the honest history, not a curated view."
              color: Qt.darker(Color.foreground, 1.4)
              font.pixelSize: Style.font.caption
              wrapMode: Text.Wrap
            }

          GroupBox {
            Layout.fillWidth: true
            title: "Database"
            visible: probe.state === "ready"

            ColumnLayout {
              anchors.fill: parent
              spacing: Style.space(6)

              Text {
                Layout.fillWidth: true
                text: probe.dbPath
                color: Qt.darker(Color.foreground, 1.4)
                font.pixelSize: Style.font.caption
                wrapMode: Text.WrapAnywhere
              }

              Text {
                Layout.fillWidth: true
                text: probe.liveCount + " live records ("
                  + probe.supersededCount
                  + " superseded by corrections — kept, never deleted). "
                  + "Append-only: this panel has no edit and no delete."
                color: Color.foreground
                font.pixelSize: Style.font.body
                wrapMode: Text.Wrap
              }

              Text {
                Layout.fillWidth: true
                visible: !!probe.importState
                text: probe.importState
                  ? (probe.importState.exists
                    ? "Import bridge: the shared log is present at " + probe.importState.path
                    : "Import bridge: no shared log at " + probe.importState.path + " yet — the conversation harness writes it when it runs")
                  : ""
                color: Qt.darker(Color.foreground, 1.5)
                font.pixelSize: Style.font.caption
                wrapMode: Text.Wrap
              }

              RowLayout {
                Layout.fillWidth: true
                spacing: Style.space(8)

                Button {
                  text: importProcess.running ? "Importing…" : "Import shared log"
                  enabled: !importProcess.running
                  onClicked: {
                    importProcess.command = [binDir + "mem-import"]
                    importProcess.running = true
                  }
                }

                Button {
                  text: exportProcess.running ? "Exporting…" : "Export JSONL"
                  enabled: !exportProcess.running
                  onClicked: {
                    exportProcess.command = [binDir + "mem-export"]
                    exportProcess.running = true
                  }
                }

                Text {
                  Layout.fillWidth: true
                  text: "import brings the Tessera/conversation mem.jsonl in, once, by id; export dumps every record"
                  color: Qt.darker(Color.foreground, 1.5)
                  font.pixelSize: Style.font.caption
                  wrapMode: Text.Wrap
                }
              }
            }
          }

          GroupBox {
            Layout.fillWidth: true
            title: "Kinds — the registry writers plug into"
            visible: probe.state === "ready"

            ColumnLayout {
              anchors.fill: parent
              spacing: Style.space(6)

              Repeater {
                model: probe.kinds

                delegate: RowLayout {
                  Layout.fillWidth: true
                  spacing: Style.space(8)

                  Text {
                    text: String(modelData.name || "")
                    color: Color.accent
                    font.pixelSize: Style.font.body
                    Layout.preferredWidth: 130
                  }

                  Text {
                    text: String(modelData.count || 0)
                    color: Color.foreground
                    font.pixelSize: Style.font.body
                    Layout.preferredWidth: 40
                  }

                  Text {
                    Layout.fillWidth: true
                    text: String(modelData.description || "")
                    color: Qt.darker(Color.foreground, 1.5)
                    font.pixelSize: Style.font.caption
                    wrapMode: Text.Wrap
                  }
                }
              }

              RowLayout {
                Layout.fillWidth: true
                spacing: Style.space(8)

                TextField {
                  id: kindNameField
                  Layout.preferredWidth: 150
                  placeholderText: "new kind (slug)"
                  color: Color.foreground
                  font.pixelSize: Style.font.body
                  background: Rectangle {
                    color: Color.popups.background
                    radius: Style.cornerRadius
                    border.color: Qt.darker(Color.foreground, 1.8)
                  }
                }

                TextField {
                  id: kindDescField
                  Layout.fillWidth: true
                  placeholderText: "what this kind records"
                  color: Color.foreground
                  font.pixelSize: Style.font.body
                  background: Rectangle {
                    color: Color.popups.background
                    radius: Style.cornerRadius
                    border.color: Qt.darker(Color.foreground, 1.8)
                  }
                }

                Button {
                  text: kindProcess.running ? "…" : "Register kind"
                  enabled: !kindProcess.running
                  onClicked: root.addKind()
                }
              }

              Text {
                Layout.fillWidth: true
                text: "Registering a kind is a registry row, not a schema change — a new stack element can write the moment its kind exists."
                color: Qt.darker(Color.foreground, 1.5)
                font.pixelSize: Style.font.caption
                wrapMode: Text.Wrap
              }
            }
          }

          GroupBox {
            Layout.fillWidth: true
            title: "Recent records"
            visible: probe.state === "ready"

            ColumnLayout {
              anchors.fill: parent
              spacing: Style.space(6)

              ListView {
                Layout.fillWidth: true
                Layout.preferredHeight: root.expanded ? 260 : 180
                clip: true
                spacing: Style.space(6)
                model: probe.recent

                delegate: ColumnLayout {
                  width: ListView.view.width
                  spacing: Style.space(1)

                  Text {
                    Layout.fillWidth: true
                    text: String(modelData.kind || "") + "  ·  "
                      + String(modelData.ts || "").substring(11, 16)
                      + "  ·  " + String(modelData.source || "")
                      + (modelData.superseded ? "  ·  superseded" : "")
                    color: modelData.superseded
                      ? Qt.darker(Color.foreground, 1.7) : Color.accent
                    font.pixelSize: Style.font.caption
                  }

                  TextEdit {
                    Layout.fillWidth: true
                    text: String(modelData.summary || "")
                    readOnly: true
                    selectByMouse: true
                    color: modelData.superseded
                      ? Qt.darker(Color.foreground, 1.6) : Color.foreground
                    font.pixelSize: Style.font.body
                    wrapMode: TextEdit.Wrap
                  }
                }

                Text {
                  anchors.centerIn: parent
                  visible: probe.recent.length === 0
                  text: "No records yet — import the shared log, or the first writer will land here."
                  color: Qt.darker(Color.foreground, 1.5)
                  font.pixelSize: Style.font.body
                }
              }
            }
          }
          }

          // ---- DB View tab: the exact-set pull is the
          // primary gesture; keyword search stays, labeled. ----
          ColumnLayout {
            Layout.fillWidth: true
            visible: root.activeTab === "db"
            spacing: Style.space(10)

            Text {
              Layout.fillWidth: true
              text: "Browse by provenance: name the fields, pull exactly that set — its count and digest are stated before any record is shown. Nothing is ranked and nothing outside the boundary is widened in."
              color: Qt.darker(Color.foreground, 1.4)
              font.pixelSize: Style.font.caption
              wrapMode: Text.Wrap
            }

          GroupBox {
            Layout.fillWidth: true
            title: "Pull — the exact set"
            visible: probe.state === "ready"

            ColumnLayout {
              anchors.fill: parent
              spacing: Style.space(6)

              GridLayout {
                Layout.fillWidth: true
                columns: 4
                columnSpacing: Style.space(8)
                rowSpacing: Style.space(6)

                TextField {
                  id: pullKindField
                  Layout.fillWidth: true
                  placeholderText: "kind ="
                  color: Color.foreground
                  font.pixelSize: Style.font.body
                  background: Rectangle {
                    color: Color.popups.background
                    radius: Style.cornerRadius
                    border.color: Qt.darker(Color.foreground, 1.8)
                  }
                }

                TextField {
                  id: pullSurfaceField
                  Layout.fillWidth: true
                  placeholderText: "surface ="
                  color: Color.foreground
                  font.pixelSize: Style.font.body
                  background: Rectangle {
                    color: Color.popups.background
                    radius: Style.cornerRadius
                    border.color: Qt.darker(Color.foreground, 1.8)
                  }
                }

                TextField {
                  id: pullSourceField
                  Layout.fillWidth: true
                  placeholderText: "source ="
                  color: Color.foreground
                  font.pixelSize: Style.font.body
                  background: Rectangle {
                    color: Color.popups.background
                    radius: Style.cornerRadius
                    border.color: Qt.darker(Color.foreground, 1.8)
                  }
                }

                TextField {
                  id: pullThreadField
                  Layout.fillWidth: true
                  placeholderText: "thread ="
                  color: Color.foreground
                  font.pixelSize: Style.font.body
                  background: Rectangle {
                    color: Color.popups.background
                    radius: Style.cornerRadius
                    border.color: Qt.darker(Color.foreground, 1.8)
                  }
                }

                TextField {
                  id: pullSinceField
                  Layout.fillWidth: true
                  placeholderText: "since (ISO ts)"
                  color: Color.foreground
                  font.pixelSize: Style.font.body
                  background: Rectangle {
                    color: Color.popups.background
                    radius: Style.cornerRadius
                    border.color: Qt.darker(Color.foreground, 1.8)
                  }
                }

                TextField {
                  id: pullUntilField
                  Layout.fillWidth: true
                  placeholderText: "until (ISO ts)"
                  color: Color.foreground
                  font.pixelSize: Style.font.body
                  background: Rectangle {
                    color: Color.popups.background
                    radius: Style.cornerRadius
                    border.color: Qt.darker(Color.foreground, 1.8)
                  }
                }

                Button {
                  text: pullProcess.running ? "Pulling…" : "Pull"
                  enabled: !pullProcess.running
                  onClicked: root.runPull()
                }
              }

              Text {
                Layout.fillWidth: true
                visible: root.pullNote !== ""
                text: root.pullNote
                color: Qt.darker(Color.foreground, 1.4)
                font.pixelSize: Style.font.caption
                wrapMode: Text.Wrap
              }

              ListView {
                Layout.fillWidth: true
                Layout.preferredHeight: root.pullResult ? 220 : 0
                visible: !!root.pullResult
                clip: true
                spacing: Style.space(6)
                model: root.pullResult ? root.pullResult.records : []

                delegate: ColumnLayout {
                  width: ListView.view.width
                  spacing: Style.space(1)

                  Text {
                    Layout.fillWidth: true
                    text: String(modelData.kind || "") + "  ·  "
                      + String(modelData.ts || "")
                      + "  ·  " + String(modelData.source || "")
                      + "  ·  port: " + String(modelData.port || "")
                    color: modelData.port === "blocked" ? "#c0392b"
                      : modelData.port === "kept" ? Color.accent
                      : Qt.darker(Color.foreground, 1.6)
                    font.pixelSize: Style.font.caption
                  }

                  TextEdit {
                    Layout.fillWidth: true
                    text: String(modelData.summary || "")
                    readOnly: true
                    selectByMouse: true
                    color: Color.foreground
                    font.pixelSize: Style.font.body
                    wrapMode: TextEdit.Wrap
                  }
                }
              }

              Text {
                Layout.fillWidth: true
                text: "Empty fields are not selectors — a pull with no fields names the whole store. Ports: kept (live), superseded (replaced, kept as history), decayed (outside the window), blocked (fails the envelope gate)."
                color: Qt.darker(Color.foreground, 1.5)
                font.pixelSize: Style.font.caption
                wrapMode: Text.Wrap
              }
            }
          }

          GroupBox {
            Layout.fillWidth: true
            title: "Search — words, inside the store"
            visible: probe.state === "ready"

            ColumnLayout {
              anchors.fill: parent
              spacing: Style.space(6)

              Text {
                Layout.fillWidth: true
                text: "A content ranking over summaries and bodies — useful for finding words, never a substitute for the pull above: search can only rank records, it cannot state a set's boundary."
                color: Qt.darker(Color.foreground, 1.5)
                font.pixelSize: Style.font.caption
                wrapMode: Text.Wrap
              }

              RowLayout {
                Layout.fillWidth: true
                spacing: Style.space(8)

                TextField {
                  id: searchField
                  Layout.fillWidth: true
                  placeholderText: "words to find in memory… (Enter searches)"
                  color: Color.foreground
                  font.pixelSize: Style.font.body
                  background: Rectangle {
                    color: Color.popups.background
                    radius: Style.cornerRadius
                    border.color: Qt.darker(Color.foreground, 1.8)
                  }
                  Keys.onPressed: function (event) {
                    if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter) {
                      event.accepted = true
                      root.runSearch()
                    }
                  }
                }

                Button {
                  text: searchProcess.running ? "…" : "Search"
                  enabled: !searchProcess.running
                  onClicked: root.runSearch()
                }
              }

              Text {
                Layout.fillWidth: true
                visible: root.searchNote !== ""
                text: root.searchNote
                color: Qt.darker(Color.foreground, 1.4)
                font.pixelSize: Style.font.caption
                wrapMode: Text.Wrap
              }

              ListView {
                Layout.fillWidth: true
                Layout.preferredHeight: root.searchResults ? 170 : 0
                visible: !!root.searchResults
                clip: true
                spacing: Style.space(6)
                model: root.searchResults || []

                delegate: ColumnLayout {
                  width: ListView.view.width
                  spacing: Style.space(1)

                  Text {
                    Layout.fillWidth: true
                    text: String(modelData.kind || "") + "  ·  score "
                      + Number(modelData.score || 0).toFixed(2) + "  ·  "
                      + String(modelData.source || "")
                    color: Color.accent
                    font.pixelSize: Style.font.caption
                  }

                  TextEdit {
                    Layout.fillWidth: true
                    text: String(modelData.summary || "")
                    readOnly: true
                    selectByMouse: true
                    color: Color.foreground
                    font.pixelSize: Style.font.body
                    wrapMode: TextEdit.Wrap
                  }
                }
              }
            }
          }
          }

          // ---- Provenance tab: the provops language, run
          // as flows (11033 §3.3). ----
          ColumnLayout {
            Layout.fillWidth: true
            visible: root.activeTab === "provenance"
            spacing: Style.space(10)

            Text {
              Layout.fillWidth: true
              text: "Operate on the store by provenance. Each run is a flow: the pulled set passes a gate and leaves by exactly one port, the conservation line must balance, and the run receipts itself as a record. Replay re-derives receipts — it never re-executes anything."
              color: Qt.darker(Color.foreground, 1.4)
              font.pixelSize: Style.font.caption
              wrapMode: Text.Wrap
            }

          GroupBox {
            Layout.fillWidth: true
            title: "Run an operation"
            visible: probe.state === "ready"

            ColumnLayout {
              anchors.fill: parent
              spacing: Style.space(6)

              GridLayout {
                Layout.fillWidth: true
                columns: 4
                columnSpacing: Style.space(8)
                rowSpacing: Style.space(6)

                TextField {
                  id: provKindField
                  Layout.fillWidth: true
                  placeholderText: "kind ="
                  color: Color.foreground
                  font.pixelSize: Style.font.body
                  background: Rectangle {
                    color: Color.popups.background
                    radius: Style.cornerRadius
                    border.color: Qt.darker(Color.foreground, 1.8)
                  }
                }

                TextField {
                  id: provSurfaceField
                  Layout.fillWidth: true
                  placeholderText: "surface ="
                  color: Color.foreground
                  font.pixelSize: Style.font.body
                  background: Rectangle {
                    color: Color.popups.background
                    radius: Style.cornerRadius
                    border.color: Qt.darker(Color.foreground, 1.8)
                  }
                }

                TextField {
                  id: provSourceField
                  Layout.fillWidth: true
                  placeholderText: "source ="
                  color: Color.foreground
                  font.pixelSize: Style.font.body
                  background: Rectangle {
                    color: Color.popups.background
                    radius: Style.cornerRadius
                    border.color: Qt.darker(Color.foreground, 1.8)
                  }
                }

                TextField {
                  id: provThreadField
                  Layout.fillWidth: true
                  placeholderText: "thread = (replay needs it)"
                  color: Color.foreground
                  font.pixelSize: Style.font.body
                  background: Rectangle {
                    color: Color.popups.background
                    radius: Style.cornerRadius
                    border.color: Qt.darker(Color.foreground, 1.8)
                  }
                }

                TextField {
                  id: provIdField
                  Layout.fillWidth: true
                  placeholderText: "id = (validate one record)"
                  color: Color.foreground
                  font.pixelSize: Style.font.body
                  background: Rectangle {
                    color: Color.popups.background
                    radius: Style.cornerRadius
                    border.color: Qt.darker(Color.foreground, 1.8)
                  }
                }
              }

              RowLayout {
                Layout.fillWidth: true
                spacing: Style.space(8)

                Button {
                  text: "Pull"
                  enabled: !provProcess.running
                  onClicked: root.runProvop("pull")
                }

                Button {
                  text: "Replay"
                  enabled: !provProcess.running
                  onClicked: root.runProvop("replay")
                }

                Button {
                  text: "Audit"
                  enabled: !provProcess.running
                  onClicked: root.runProvop("audit")
                }

                Button {
                  text: "Validate"
                  enabled: !provProcess.running
                  onClicked: root.runProvop("validate")
                }

                Text {
                  Layout.fillWidth: true
                  text: provProcess.running ? "running " + root.provOp + "…"
                    : "pull = the exact set · replay = re-derive one thread's receipts · audit = integrity, reports never repairs · validate = envelope + kind shapes"
                  color: Qt.darker(Color.foreground, 1.5)
                  font.pixelSize: Style.font.caption
                  wrapMode: Text.Wrap
                }
              }

              Text {
                Layout.fillWidth: true
                visible: root.provNote !== ""
                text: root.provNote
                color: "#c0392b"
                font.pixelSize: Style.font.caption
                wrapMode: Text.Wrap
              }
            }
          }

          GroupBox {
            Layout.fillWidth: true
            title: "Flow — the last run"
            visible: !!root.provResult

            ColumnLayout {
              anchors.fill: parent
              spacing: Style.space(6)

              Text {
                Layout.fillWidth: true
                text: root.provResult
                  ? root.provResult.op + "  ·  set of " + root.provResult.set.count
                    + "  ·  digest " + String(root.provResult.set.digest).substring(0, 12) + "…"
                    + "  ·  watermark " + root.provResult.watermark.records + " records"
                  : ""
                color: Color.accent
                font.pixelSize: Style.font.body
                wrapMode: Text.Wrap
              }

              Text {
                Layout.fillWidth: true
                text: root.provResult
                  ? "PARSE → GATE → kept " + root.provResult.ports.kept
                    + "  ·  superseded " + root.provResult.ports.superseded
                    + "  ·  decayed " + root.provResult.ports.decayed
                    + "  ·  blocked " + root.provResult.ports.blocked
                  : ""
                color: Color.foreground
                font.pixelSize: Style.font.body
                wrapMode: Text.Wrap
              }

              Text {
                Layout.fillWidth: true
                text: root.provResult
                  ? "conservation: in " + root.provResult.conservation.in
                    + " = kept + superseded + decayed + blocked = "
                    + root.provResult.conservation.accounted
                    + (root.provResult.conservation.balanced
                      ? " — balanced" : " — IMBALANCE: the ports do not sum to the pulled count")
                  : ""
                color: root.provResult && !root.provResult.conservation.balanced
                  ? "#c0392b" : Color.foreground
                font.pixelSize: Style.font.body
                font.bold: root.provResult && !root.provResult.conservation.balanced
                wrapMode: Text.Wrap
              }

              Text {
                Layout.fillWidth: true
                text: root.provResult ? "verdict: " + root.provResult.verdict : ""
                color: Color.foreground
                font.pixelSize: Style.font.body
                font.bold: true
                wrapMode: Text.Wrap
              }

              Text {
                Layout.fillWidth: true
                visible: !!(root.provResult && root.provResult.limit)
                text: root.provResult && root.provResult.limit
                  ? root.provResult.limit : ""
                color: Qt.darker(Color.foreground, 1.5)
                font.pixelSize: Style.font.caption
                wrapMode: Text.Wrap
              }

              ListView {
                Layout.fillWidth: true
                Layout.preferredHeight: 200
                clip: true
                spacing: Style.space(4)
                model: root.provResult ? root.provResult.lines : []

                delegate: TextEdit {
                  width: ListView.view.width
                  text: String(modelData || "")
                  readOnly: true
                  selectByMouse: true
                  color: Color.foreground
                  font.pixelSize: Style.font.caption
                  wrapMode: TextEdit.Wrap
                }
              }

              Text {
                Layout.fillWidth: true
                text: root.provResult
                  ? "receipt: this run wrote itself as a kind “panel” record (" + String(root.provResult.receipt.id).substring(0, 12) + "…) — the workbench's own work is inside the provenance it audits"
                  : ""
                color: Qt.darker(Color.foreground, 1.5)
                font.pixelSize: Style.font.caption
                wrapMode: Text.Wrap
              }
            }
          }
          }

          // ---- State tab: this panel's own current truth,
          // rendered from the probe (ST1–ST5). ----
          ColumnLayout {
            Layout.fillWidth: true
            visible: root.activeTab === "state"
            spacing: Style.space(10)

            Text {
              Layout.fillWidth: true
              text: "Current state: what this panel is, what it owns, and what it last decided — read from its own probe, nothing re-measured here."
              color: Qt.darker(Color.foreground, 1.4)
              font.pixelSize: Style.font.caption
              wrapMode: Text.Wrap
            }

          GroupBox {
            Layout.fillWidth: true
            title: "Identity and update"

            ColumnLayout {
              anchors.fill: parent
              spacing: Style.space(6)

              Text {
                Layout.fillWidth: true
                text: "somacomarchy.imbuuid-mem"
                  + (probe.pluginVersion ? "  ·  installed " + probe.pluginVersion : "")
                  + "  ·  repo SoMaCoSF/omarchy-imbuuid-mem"
                color: Color.foreground
                font.pixelSize: Style.font.body
                wrapMode: Text.Wrap
              }

              RowLayout {
                Layout.fillWidth: true
                spacing: Style.space(8)

                Button {
                  text: updateCheckProcess.running ? "Checking…" : "Check for updates"
                  enabled: !updateCheckProcess.running
                  onClicked: root.runUpdateCheck()
                }

                Button {
                  text: updateProcess.running ? "Updating…" : "Update"
                  enabled: !updateProcess.running && root.updateState === "available"
                  onClicked: root.runUpdate()
                }

                Button {
                  text: "Restart shell"
                  enabled: !restartProcess.running
                  onClicked: {
                    restartProcess.command = [binDir + "mem-restart"]
                    restartProcess.running = true
                  }
                }
              }

              Text {
                Layout.fillWidth: true
                visible: root.updateNote !== ""
                text: root.updateNote
                color: Qt.darker(Color.foreground, 1.4)
                font.pixelSize: Style.font.caption
                wrapMode: Text.Wrap
              }

              Text {
                Layout.fillWidth: true
                visible: root.updateVerdict !== ""
                text: root.updateVerdict
                color: Color.foreground
                font.pixelSize: Style.font.caption
                wrapMode: Text.Wrap
              }

              Text {
                Layout.fillWidth: true
                text: "Update is enabled only when the check reads “available” — a build ahead of the published one is stated, never overwritten. Snapshots land in this panel's state dir backups/, never in the plugins dir."
                color: Qt.darker(Color.foreground, 1.5)
                font.pixelSize: Style.font.caption
                wrapMode: Text.Wrap
              }
            }
          }

          GroupBox {
            Layout.fillWidth: true
            title: "Health and footprint"
            visible: probe.state === "ready"

            ColumnLayout {
              anchors.fill: parent
              spacing: Style.space(6)

              Text {
                Layout.fillWidth: true
                text: "Store: " + probe.dbPath
                color: Color.foreground
                font.pixelSize: Style.font.body
                wrapMode: Text.WrapAnywhere
              }

              Text {
                Layout.fillWidth: true
                text: probe.recordCount + " records — " + probe.liveCount
                  + " live, " + probe.supersededCount + " superseded"
                color: Color.foreground
                font.pixelSize: Style.font.body
                wrapMode: Text.Wrap
              }

              Text {
                Layout.fillWidth: true
                visible: !!probe.footprint
                text: probe.footprint
                  ? "State dir: " + probe.footprint.stateDir
                    + "  ·  DB " + probe.footprint.dbBytes + " bytes"
                    + "  ·  backups " + probe.footprint.backupsCount
                    + " file(s), " + probe.footprint.backupsBytes + " bytes"
                  : ""
                color: Qt.darker(Color.foreground, 1.4)
                font.pixelSize: Style.font.caption
                wrapMode: Text.Wrap
              }

              Text {
                Layout.fillWidth: true
                text: "Records by kind: "
                  + probe.kinds.map(function (k) {
                      return k.name + " " + k.count
                    }).join("  ·  ")
                color: Qt.darker(Color.foreground, 1.4)
                font.pixelSize: Style.font.caption
                wrapMode: Text.Wrap
              }
            }
          }

          GroupBox {
            Layout.fillWidth: true
            title: "Last verdicts"
            visible: probe.state === "ready"

            ColumnLayout {
              anchors.fill: parent
              spacing: Style.space(6)

              Repeater {
                model: probe.verdicts

                delegate: Text {
                  Layout.fillWidth: true
                  text: String(modelData.ts || "").substring(0, 16)
                    + "  ·  " + String(modelData.summary || "")
                  color: Color.foreground
                  font.pixelSize: Style.font.caption
                  wrapMode: Text.Wrap
                }
              }

              Text {
                Layout.fillWidth: true
                visible: probe.verdicts.length === 0
                text: "No verdicts yet — provop runs and updates receipt themselves here."
                color: Qt.darker(Color.foreground, 1.5)
                font.pixelSize: Style.font.caption
                wrapMode: Text.Wrap
              }
            }
          }

          GroupBox {
            Layout.fillWidth: true
            title: "Settings — context this store lends to asks"

            ColumnLayout {
              anchors.fill: parent
              spacing: Style.space(6)

              RowLayout {
                Layout.fillWidth: true
                spacing: Style.space(8)

                Text {
                  text: "Context budget"
                  color: Color.foreground
                  font.pixelSize: Style.font.body
                  Layout.preferredWidth: 130
                }

                SpinBox {
                  id: contextBudgetBox
                  from: 200
                  to: 40000
                  stepSize: 200
                  editable: true
                  value: root.contextBudget
                  onValueModified: {
                    root.contextBudget = value
                    root.saveSetting("contextBudget", value)
                  }
                }

                Text {
                  Layout.fillWidth: true
                  text: "characters of memory context per ask — the conversation panel's asks inject up to this much"
                  color: Qt.darker(Color.foreground, 1.5)
                  font.pixelSize: Style.font.caption
                  wrapMode: Text.Wrap
                }
              }

              RowLayout {
                Layout.fillWidth: true
                spacing: Style.space(8)

                Text {
                  text: "Context records"
                  color: Color.foreground
                  font.pixelSize: Style.font.body
                  Layout.preferredWidth: 130
                }

                SpinBox {
                  id: contextTopKBox
                  from: 1
                  to: 20
                  stepSize: 1
                  editable: true
                  value: root.contextTopK
                  onValueModified: {
                    root.contextTopK = value
                    root.saveSetting("contextTopK", value)
                  }
                }

                Text {
                  Layout.fillWidth: true
                  text: "records per context block, best matches first"
                  color: Qt.darker(Color.foreground, 1.5)
                  font.pixelSize: Style.font.caption
                  wrapMode: Text.Wrap
                }
              }

              Text {
                Layout.fillWidth: true
                text: "Settings are stored by this panel itself (bin/mem-state) and read by mem-context on every ask. The active tab is a setting too — the panel reopens where it was left. No file editing."
                color: Qt.darker(Color.foreground, 1.5)
                font.pixelSize: Style.font.caption
                wrapMode: Text.Wrap
              }
            }
          }
          }

          // ---- Docs seat: the shipped docs, read in-panel
          // from the shipped files (DC1–DC4). ----
          ColumnLayout {
            Layout.fillWidth: true
            visible: root.activeTab === "docs"
            spacing: Style.space(10)

            Text {
              Layout.fillWidth: true
              text: "This panel's own record, shipped in its tree and read from the shipped files — no panel-side copy that can drift. Rendering is plain text: the source's own line breaks carry its structure."
              color: Qt.darker(Color.foreground, 1.4)
              font.pixelSize: Style.font.caption
              wrapMode: Text.Wrap
            }

            RowLayout {
              Layout.fillWidth: true
              spacing: Style.space(8)

              Repeater {
                model: root.docList

                delegate: Button {
                  text: String(modelData.name || "")
                  font.bold: root.docName === modelData.name
                  onClicked: root.openDoc(String(modelData.name))
                }
              }

              Button {
                text: "List docs"
                visible: root.docList.length === 0
                onClicked: root.loadDocList()
              }
            }

            TextEdit {
              Layout.fillWidth: true
              Layout.preferredHeight: root.expanded ? 560 : 420
              visible: root.docName !== ""
              text: root.docText
              readOnly: true
              selectByMouse: true
              color: Color.foreground
              font.pixelSize: Style.font.caption
              wrapMode: TextEdit.Wrap
            }

            Text {
              Layout.fillWidth: true
              visible: root.docName === ""
              text: "Pick a document above. Mermaid diagrams in the sources read as their diagram source text — labeled as such there, per the standard's honest-rendering clause."
              color: Qt.darker(Color.foreground, 1.5)
              font.pixelSize: Style.font.caption
              wrapMode: Text.Wrap
            }
          }

          Text {
            Layout.fillWidth: true
            text: "Append-only on the IMBUUID substrate: record ids are PROVISIONAL IMBUUIDs keying this local store (minting stays gated). Writers: mem-add. Readers: mem-search, mem-context, mem-tail. Provenance: mem-pull, mem-replay, mem-audit, mem-validate. Nothing here phones out."
            color: Qt.darker(Color.foreground, 1.6)
            font.pixelSize: Style.font.caption
            wrapMode: Text.Wrap
          }
        }
      }
    }
  }
}
