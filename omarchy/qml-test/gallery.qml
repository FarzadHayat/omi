import QtQuick
import Quickshell
import "plugin" as Omi

// Renders every mascot look in every phase to a PNG, offscreen, for checking by eye:
//   python3 omarchy/qml-test/gallery.py [out.png] [--only owl,cat] [--light]
// One row per look: a large hero, then each phase, then the 18 px bar size.
ShellRoot {
  id: shell
  readonly property var looks: (Quickshell.env("OMI_GALLERY_ONLY") || "omi,owl,terminal,butler,sticky,cat,ghost,dog").split(",")
  readonly property var phases: ["idle", "listening", "thinking", "speaking", "acting", "confirming", "offline"]
  readonly property bool light: Quickshell.env("OMI_GALLERY_THEME") === "light"
  readonly property color bg: light ? "#eff1f5" : "#1a1b26"
  readonly property color fg: light ? "#4c4f69" : "#c0caf5"
  readonly property color accent: light ? "#1e66f5" : "#7aa2f7"
  readonly property color urgent: light ? "#d20f39" : "#f7768e"
  readonly property color warm: light ? "#df8e1d" : "#e0af68"
  readonly property string heroPhase: Quickshell.env("OMI_GALLERY_HERO") || "idle"

  FloatingWindow {
    id: window
    visible: true
    implicitWidth: sheet.width
    implicitHeight: sheet.height
    color: shell.bg

    Rectangle {
      id: sheet
      color: shell.bg
      width: col.width + 32
      height: col.height + 32
      Column {
        id: col
        x: 16; y: 16
        spacing: 14
        Repeater {
          model: shell.looks
          Row {
            id: row
            required property string modelData
            spacing: 14
            Omi.OmiMascot {
              persona: row.modelData; phase: shell.heroPhase; size: 150
              foreground: shell.fg; accent: shell.accent; urgent: shell.urgent; background: shell.bg; warm: shell.warm
              showHalo: true
            }
            Repeater {
              model: shell.phases
              Column {
                id: cell
                required property string modelData
                spacing: 4
                anchors.verticalCenter: parent.verticalCenter
                Omi.OmiMascot {
                  persona: row.modelData; phase: cell.modelData; size: 72
                  foreground: shell.fg; accent: shell.accent; urgent: shell.urgent; background: shell.bg; warm: shell.warm
                }
                Text { text: cell.modelData; color: shell.fg; font.pixelSize: 10; anchors.horizontalCenter: parent.horizontalCenter }
              }
            }
            Rectangle {
              anchors.verticalCenter: parent.verticalCenter
              width: 60; height: 26; radius: 6
              color: Qt.darker(shell.bg, shell.light ? 1.05 : 1.25)
              Row {
                anchors.centerIn: parent
                spacing: 8
                Omi.OmiMascot {
                  persona: row.modelData; phase: "idle"; size: 18
                  foreground: shell.fg; accent: shell.accent; urgent: shell.urgent; background: shell.bg; warm: shell.warm
                }
                Omi.OmiMascot {
                  persona: row.modelData; phase: "listening"; size: 18
                  foreground: shell.fg; accent: shell.accent; urgent: shell.urgent; background: shell.bg; warm: shell.warm
                }
              }
            }
          }
        }
      }
    }
  }

  Timer {
    interval: Number(Quickshell.env("OMI_GALLERY_DELAY") || 1200)
    running: true
    onTriggered: sheet.grabToImage(function(result) {
      result.saveToFile(Quickshell.env("OMI_GALLERY_OUT"))
      console.log("GALLERY SAVED")
      Qt.quit()
    })
  }
}
