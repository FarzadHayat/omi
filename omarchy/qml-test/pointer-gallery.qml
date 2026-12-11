import QtQuick
import Quickshell
import "plugin" as Omi

// Renders how every mascot look points at, clicks, types into and scrolls things on
// screen, offscreen, for checking by eye:
//   python3 omarchy/qml-test/gallery.py pointers.png --pointers [--only owl,cat] [--light]
// One row per look, one column per action, each tile a small mock desktop.
ShellRoot {
  id: shell
  readonly property var looks: (Quickshell.env("OMI_GALLERY_ONLY") || "omi,owl,terminal,butler,sticky,cat,ghost,dog").split(",")
  readonly property var scenes: [
    { action: "point", x: 250, y: 120, w: 150, h: 40, label: "Save button" },
    { action: "click", x: 180, y: 230, w: 0, h: 0, label: "" },
    { action: "type", x: 214, y: 277, w: 300, h: 34, label: "Search" },
    { action: "scroll", x: 240, y: 200, w: 0, h: 0, label: "", dy: -1 }
  ]
  readonly property bool light: Quickshell.env("OMI_GALLERY_THEME") === "light"
  readonly property color bg: light ? "#eff1f5" : "#1a1b26"
  readonly property color fg: light ? "#4c4f69" : "#c0caf5"
  readonly property color accent: light ? "#1e66f5" : "#7aa2f7"
  readonly property color urgent: light ? "#d20f39" : "#f7768e"
  readonly property color warm: light ? "#df8e1d" : "#e0af68"
  readonly property color app: light ? "#ffffff" : "#24283b"

  QtObject {
    id: fakeStrings
    readonly property var table: ({ "pointer.clicking": "Clicking %1", "pointer.typing": "Typing in %1" })
    function t(k) { return table[k] || k }
  }

  FloatingWindow {
    visible: true
    implicitWidth: sheet.width
    implicitHeight: sheet.height
    color: shell.bg

    Rectangle {
      id: sheet
      color: shell.bg
      width: col.width + 24
      height: col.height + 24
      Column {
        id: col
        x: 12; y: 12
        spacing: 12
        Repeater {
          model: shell.looks
          Row {
            id: row
            required property string modelData
            spacing: 12
            Repeater {
              model: shell.scenes
              Rectangle {
                id: tile
                required property var modelData
                width: 640; height: 360
                color: shell.light ? "#dce0e8" : "#16161e"
                clip: true

                // A pretend app window to point at.
                Rectangle {
                  x: 40; y: 50; width: 480; height: 250; radius: 8
                  color: shell.app
                  border.color: Qt.darker(color, 1.15)
                  Rectangle { x: 135; y: 50; width: 150; height: 40; radius: 6; color: shell.accent
                    Text { anchors.centerIn: parent; text: "Save"; color: "white"; font.pixelSize: 15 } }
                  Rectangle { x: 24; y: 210; width: 300; height: 34; radius: 5; color: "transparent"; border.color: Qt.rgba(shell.fg.r, shell.fg.g, shell.fg.b, 0.4)
                    Text { x: 10; anchors.verticalCenter: parent.verticalCenter; text: "Search"; color: Qt.rgba(shell.fg.r, shell.fg.g, shell.fg.b, 0.5); font.pixelSize: 14 } }
                  Repeater {
                    model: 4
                    Rectangle { x: 24; y: 115 + index * 24; width: 300 - index * 30; height: 9; radius: 4; color: Qt.rgba(shell.fg.r, shell.fg.g, shell.fg.b, 0.25) }
                  }
                }
                Text { x: 10; y: 8; text: row.modelData + " · " + tile.modelData.action; color: shell.fg; font.pixelSize: 13 }

                Omi.ScreenPointer {
                  id: pointer
                  anchors.fill: parent
                  persona: row.modelData
                  target: tile.modelData
                  strings: fakeStrings
                  originX: tile.width - 26 - 29
                  originY: tile.height - 26 - 29
                  originRadius: 36
                  foreground: shell.fg; accent: shell.accent; urgent: shell.urgent; warm: shell.warm; background: shell.bg
                }

                Omi.OmiMascot {
                  persona: row.modelData; phase: "acting"; size: 58
                  x: tile.width - 26 - 58; y: tile.height - 26 - 58
                  foreground: shell.fg; accent: shell.accent; urgent: shell.urgent; background: shell.bg; warm: shell.warm
                  showHalo: true
                  lookX: -0.7; lookY: -0.7
                }

                // Freeze a click mid-ripple so the sheet shows it.
                Timer {
                  interval: Number(Quickshell.env("OMI_GALLERY_DELAY") || 1600) - 200
                  running: tile.modelData.action === "click"
                  onTriggered: pointer.ripple = 0.35
                }
              }
            }
          }
        }
      }
    }
  }

  Timer {
    interval: Number(Quickshell.env("OMI_GALLERY_DELAY") || 1600)
    running: true
    onTriggered: sheet.grabToImage(function(result) {
      result.saveToFile(Quickshell.env("OMI_GALLERY_OUT"))
      console.log("GALLERY SAVED")
      Qt.quit()
    })
  }
}
