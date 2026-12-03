import QtQuick

// somacomarchy.imbuuid-mem service: the headless owner of the
// memory probe.
//
// Mounted at startup (manifest keepLoaded: true). It keeps the
// probe warm so the panel opens on fresh state, and opening the
// probe is also what creates the memory DB on first run — the
// plugin creates its own store, no hand setup. It owns no other
// lifecycle: writers and readers come and go through the bin/
// API; this service just watches the store.
Item {
  id: root
  visible: false

  property var settings: ({})

  readonly property int refreshIntervalSec: settings
    && settings.refreshIntervalSec ? Number(settings.refreshIntervalSec) : 15

  Probe {
    id: probe
    intervalSec: root.refreshIntervalSec
  }

  // State mirrors, for anything the host lets look this service up.
  readonly property var status: probe.status
  readonly property string state: probe.state
  readonly property int recordCount: probe.recordCount
  readonly property var kinds: probe.kinds

  function refresh() {
    probe.refresh()
  }
}
