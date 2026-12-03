#!/usr/bin/env python3
# The QML load gate for somacomarchy.imbuuid-mem.
#
# Fleet law (founder order, 2026-12-03 ~04:28 PT): every
# panel ships with a load gate, after somacomarchy.forma's
# panel failed to launch on the founder's box for a type-
# mismatched QML initializer (`property string
# noticeIsError: false` — Panel.qml[75:34]: Invalid property
# assignment: string expected) that no structural test could
# see. Forma 0.4.3 proved the pattern: load the surfaces
# under a real Qt6 runtime and fail on the warning class
# that kills instantiation. This gate is that pattern,
# applied to somacomarchy.imbuuid-mem.
#
# It LOADS the tree's loadable QML surfaces (Panel.qml, Service.qml, Content.qml)
# under the fleet qml-rig's venv, stubs and registered
# types, and fails on any captured warning of the
# invalid-assignment class, and on any component that
# errors or fails to create. A warning that kills
# instantiation is a failing check, never a note.
#
# Run under the RIG's venv python (PySide6 lives there):
#
#   <rig>/venv/bin/python tests/qml_load_gate.py [FILE...]
#
# With no FILE arguments it loads the surfaces from this
# tree. Exit 0 = every surface created with no
# invalid-assignment warning; exit 1 = a failure, named
# per file on stdout as one JSON object per surface.
#
# Environment: MEM_QML_RIG names the rig dir; otherwise the
# dev sibling ../qml-rig relative to this tree. HOME is the
# caller's — the suite points it at a fixture dir so the
# surfaces' probe/autostart processes run against fixture
# state, never the operator's.

import json
import os
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")
os.environ.setdefault("QSG_RHI_BACKEND", "software")

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)

SURFACES = ("Panel.qml", "Service.qml", "Content.qml")

# The warning class this gate exists to catch. Qt phrases
# it exactly: "Invalid property assignment: <type> expected".
INVALID_ASSIGNMENT = "Invalid property assignment"


def find_rig():
    env = os.environ.get("MEM_QML_RIG")
    candidates = []
    if env:
        candidates.append(env)
    candidates.append(os.path.join(
        os.path.dirname(PLUGIN), "qml-rig"))
    for path in candidates:
        if os.path.isfile(os.path.join(path, "render.py")):
            return path
    return None


def main(argv):
    rig = find_rig()
    if rig is None:
        print(json.dumps({
            "gate": "qml-load", "ok": False,
            "error": "no qml-rig reachable (MEM_QML_RIG unset "
                     "and no ../qml-rig sibling)"}))
        return 2
    sys.path.insert(0, rig)

    from PySide6.QtCore import (QUrl, QCoreApplication,
                                qInstallMessageHandler, QtMsgType)
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQml import QQmlEngine, QQmlComponent
    try:
        import PySide6.QtQuickControls2  # noqa: F401
    except Exception:
        pass
    import rig_types

    messages = []

    def handler(mode, _ctx, text):
        if mode in (QtMsgType.QtWarningMsg, QtMsgType.QtCriticalMsg,
                    QtMsgType.QtFatalMsg):
            messages.append(text)

    files = argv[1:] or [os.path.join(PLUGIN, name)
                         for name in SURFACES]

    qInstallMessageHandler(handler)
    app = QGuiApplication([argv[0]])
    rig_types.register_types()

    engine = QQmlEngine()
    engine.addImportPath(os.path.join(rig, "stubs"))

    ok = True
    for path in files:
        before = len(messages)
        component = QQmlComponent(
            engine, QUrl.fromLocalFile(os.path.abspath(path)))
        errors = [e.toString() for e in component.errors()]
        created = False
        if not component.isError():
            root = component.create()
            created = root is not None
            if not created:
                errors += [e.toString() for e in component.errors()]
            else:
                # Let deferred binding evaluation and the
                # surfaces' own first processes land; the
                # invalid-assignment warning fires at create.
                end = time.time() + 0.6
                while time.time() < end:
                    app.processEvents()
                    time.sleep(0.02)
        warnings = messages[before:]
        invalid = [w for w in warnings + errors
                   if INVALID_ASSIGNMENT in w]
        passed = created and not errors and not invalid
        ok = ok and passed
        print(json.dumps({
            "file": os.path.basename(path),
            "created": created,
            "errors": errors,
            "invalidAssignments": invalid,
            "warnings": warnings,
            "ok": passed,
        }))
        sys.stdout.flush()
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
