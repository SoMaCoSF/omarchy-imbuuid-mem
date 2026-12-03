// Ghost Catalog: SOM-DOC-11056 | somacomarchy.imbuuid-mem | SoMaCoSF
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell.Io
import qs.Commons

// somacomarchy.imbuuid-mem as CONTAINER CONTENT
// (SOM-DOC-11054 §3, SOM-DOC-11056): the component the panel
// container loads when a memory instance is displayed. It
// owns no window and no header — the container's chrome
// carries those — and it renders this surface's standing
// from its own probe: the store's counts, its kind registry,
// and the most recent records' summaries.
//
// This surface is the fleet's persistence layer, not a chat
// host (SOM-DOC-11018 §4): the registration declares no
// adapter and no chat fields. Its bin/mem-context serves the
// conversation hub's memory leg on every surface (already
// wired in bin/conversation-ask); a routed `memory` adapter
// is not declared, because the hub's adapter runner calls
// with no query and retrieval needs one — see BUILD.md.
//
// No act rides this seat in v1: the workbench (Log, DB View,
// Provenance with its provops verbs) stays in the standalone
// panel; the declared SOM-DOC-11058 map names those seats'
// keys, and the update pair rides the container's State
// seat. This seat is the store's standing, read-only.
//
// The container hands the instance context in through the
// `containerContext` property ({surface, panelId, instanceId,
// sessionUuid, pluginRoot, capabilities}) after loading.
//
// Every text element is a read-only TextEdit with
// selectByMouse (CT7). QML rendering is UNVERIFIED until the
// box, the fleet's standing grade.
Item {
  id: root

  property var containerContext: null

  Probe {
    id: probe
    intervalSec: 15
  }

  Flickable {
    anchors.fill: parent
    contentWidth: width
    contentHeight: col.implicitHeight
    clip: true
    ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

    ColumnLayout {
      id: col
      width: parent.width
      spacing: Style.space(8)

      TextEdit {
        Layout.fillWidth: true
        text: "Memory — the fleet's append-only record "
          + "store: every surface's acts land here as "
          + "IMBUUID-keyed records. Corrections supersede; "
          + "nothing is edited and nothing is deleted."
        readOnly: true
        selectByMouse: true
        color: Color.foreground
        font.pixelSize: Style.font.body
        wrapMode: TextEdit.Wrap
      }

      TextEdit {
        Layout.fillWidth: true
        visible: root.containerContext !== null
        text: root.containerContext
          ? "instance " + String(root.containerContext.instanceId)
            + " · session "
            + String(root.containerContext.sessionUuid)
            + " · panel " + String(root.containerContext.panelId)
          : ""
        readOnly: true
        selectByMouse: true
        color: Color.accent
        font.pixelSize: Style.font.caption
        wrapMode: TextEdit.Wrap
      }

      TextEdit {
        Layout.fillWidth: true
        text: probe.db
          ? "Store — " + String(probe.recordCount) + " records"
            + " · " + String(probe.liveCount) + " live"
            + " · " + String(probe.supersededCount)
            + " superseded"
            + " · " + String(probe.kinds.length) + " kinds"
          : "Store — no database reading yet (the store "
            + "creates its DB on first run)."
        readOnly: true
        selectByMouse: true
        color: Color.foreground
        font.pixelSize: Style.font.body
        wrapMode: TextEdit.Wrap
      }

      TextEdit {
        Layout.fillWidth: true
        visible: probe.dbPath !== ""
        text: probe.dbPath
          + " · retrieval budget "
          + String(probe.contextBudget) + " chars, top "
          + String(probe.contextTopK)
        readOnly: true
        selectByMouse: true
        color: Color.foreground
        font.pixelSize: Style.font.caption
        wrapMode: TextEdit.Wrap
      }

      TextEdit {
        Layout.fillWidth: true
        visible: probe.kinds.length > 0
        text: "Kinds — " + probe.kinds.map(function (k) {
            return String(k.name || "?") + " "
              + String(k.count || 0)
          }).join(" · ")
        readOnly: true
        selectByMouse: true
        color: Color.foreground
        font.pixelSize: Style.font.caption
        wrapMode: TextEdit.Wrap
      }

      TextEdit {
        Layout.fillWidth: true
        visible: probe.recent.length > 0
        text: "Recent records — newest first:"
        readOnly: true
        selectByMouse: true
        color: Color.foreground
        font.pixelSize: Style.font.caption
        wrapMode: TextEdit.Wrap
      }

      Repeater {
        model: probe.recent.slice(0, 8)
        delegate: TextEdit {
          Layout.fillWidth: true
          text: String(modelData.ts || "") + " · "
            + String(modelData.kind || "") + " · "
            + String(modelData.source || "") + " — "
            + String(modelData.summary || "")
            + (modelData.superseded ? " (superseded)" : "")
          readOnly: true
          selectByMouse: true
          color: Color.foreground
          font.pixelSize: Style.font.caption
          wrapMode: TextEdit.Wrap
        }
      }

      TextEdit {
        Layout.fillWidth: true
        visible: probe.error !== ""
        text: probe.error
        readOnly: true
        selectByMouse: true
        color: Color.accent
        font.pixelSize: Style.font.caption
        wrapMode: TextEdit.Wrap
      }

      TextEdit {
        Layout.fillWidth: true
        text: "The workbench — the Log, the DB View, and "
          + "Provenance with its pull / replay / audit / "
          + "validate verbs — stays in the standalone panel "
          + "in v1; this seat is the store's standing. "
          + "Exports the panel writes (bin/mem-export) are "
          + "this surface's declared artifacts — the "
          + "container's door below lists and opens them. "
          + "The store file itself (mem.db) is deliberately "
          + "not an artifact: it is opened through the mem "
          + "verbs, never handed out as a file."
        readOnly: true
        selectByMouse: true
        color: Color.foreground
        font.pixelSize: Style.font.caption
        wrapMode: TextEdit.Wrap
      }
    }
  }
}
