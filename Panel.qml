// Ghost Catalog: SOM-DOC-11009 | somacomarchy.imbuuid-mem | SoMaCoSF
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import qs.Commons

// somacomarchy.imbuuid-mem panel: the window onto the stack's
// memory DB — the IMBUUID-keyed, append-only store every stack
// element writes to and reads from (founder directive,
// 2026-12-02: the connective memory piece for the surface stack).
//
// The shell contract, mirrored from the estate's other panels: a
// panel entry point is an Item exposing open(payloadJson) and
// close(), and the Item must own its own FloatingWindow; a
// user-initiated window close is reported back through the
// injected `shell` facade so the host's open-state stays
// consistent.
//
// What this panel is for:
//   - See the store: totals, the kind registry with counts, the
//     most recent records (superseded ones shown, marked — the
//     tail is the honest history).
//   - Search it: the same deterministic keyword retrieval
//     mem-context injects into conversation asks.
//   - Govern it: the kind registry grows here (a new stack
//     element registers its kind from this panel — no schema
//     migration, no file editing), and the context budget/depth
//     that conversation asks draw on are Settings controls here,
//     because this panel owns them.
//   - Move it: import the shared mem.jsonl history, export a
//     JSONL dump — both are buttons, not terminal work.
// The store is append-only: nothing in this panel edits or
// deletes a record. A correction is a new record that
// supersedes, written through mem-add by whichever element owns
// the fact.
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

  // Last search: results array plus the line that says what
  // happened (count, or the real reason nothing came back).
  property var searchResults: null
  property string searchNote: ""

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
  }

  function saveSetting(key, value) {
    stateProcess.command = [statePath, "set", key, String(value)]
    stateProcess.running = true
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

          GroupBox {
            Layout.fillWidth: true
            title: "Search"
            visible: probe.state === "ready"

            ColumnLayout {
              anchors.fill: parent
              spacing: Style.space(6)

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
                text: "Settings are stored by this panel itself (bin/mem-state) and read by mem-context on every ask. No file editing."
                color: Qt.darker(Color.foreground, 1.5)
                font.pixelSize: Style.font.caption
                wrapMode: Text.Wrap
              }
            }
          }

          Text {
            Layout.fillWidth: true
            text: "Append-only on the IMBUUID substrate: record ids are PROVISIONAL IMBUUIDs keying this local store (minting stays gated). Writers: mem-add. Readers: mem-search, mem-context, mem-tail. Nothing here phones out."
            color: Qt.darker(Color.foreground, 1.6)
            font.pixelSize: Style.font.caption
            wrapMode: Text.Wrap
          }
        }
      }
    }
  }
}
