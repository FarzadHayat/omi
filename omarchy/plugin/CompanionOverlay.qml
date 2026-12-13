import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Wayland
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// Floating on-screen Omi companion: pops up when you interact with Omi, shows a live
// speech bubble of what Omi is saying, and, when asked about something on screen, stays
// anchored in the bottom-right corner and draws a trail to the target, a frame around
// it and a label, in the style of the picked mascot (ScreenPointer.qml).
// Click-through everywhere except interactive confirm buttons.
Item {
  id: root

  required property var service
  required property var strings

  readonly property string phase: service ? service.phase : "offline"
  readonly property var confirm: service ? service.confirm : null
  readonly property var mascot: service ? service.mascot : null
  readonly property string liveSpeech: service ? service.liveSpeech : ""
  readonly property string lastUserText: service ? service.lastUserText : ""
  readonly property string lastProgress: service ? service.lastProgress : ""
  readonly property bool tuning: service ? service.tuning : false
  // The user talks to Omi on a phone: its turns and calls show there, not here. Pointing
  // at the screen (asked for), look to talk tuning (started here) and a turn started at
  // the PC (the daemon says phone false for it) still show.
  readonly property bool phoneInUse: service ? service.phoneInUse : false

  // Look to talk tuning: the bubble moves to the middle of the screen, large, and stays
  // up for the whole setup (plus long enough to read the last line after it ends).
  property bool tuneLingering: false
  readonly property bool tuneShown: tuning || tuneLingering

  onTuningChanged: {
    if (tuning) {
      tuneLingerTimer.stop()
      tuneLingering = false
    } else if (service && service.tuneText !== "") {
      tuneLingerTimer.interval = Math.max(6000, service.tuneText.length * 70)
      tuneLingering = true
      tuneLingerTimer.restart()
    }
  }

  Timer {
    id: tuneLingerTimer
    onTriggered: root.tuneLingering = false
  }

  readonly property bool activeNow: (!phoneInUse && (phase === "listening" || phase === "thinking"
    || phase === "speaking" || phase === "acting" || phase === "confirming")) || mascot !== null

  property bool lingering: false
  readonly property bool shown: activeNow || lingering || tuneShown
  // The bubble catches clicks for Yes / No, and for Cancel while tuning.
  readonly property bool interactive: confirm !== null || tuning
  readonly property bool revealed: overlay.contentRevealed

  onActiveNowChanged: {
    if (activeNow) {
      lingerTimer.stop()
      lingering = false
    } else if (!phoneInUse && phase === "idle" && (liveSpeech !== "" || lastProgress !== "")) {
      lingering = true
      lingerTimer.restart()
    }
  }
  // A PC turn's reply stays up to be read after the phone is back in use, until the
  // phone's next turn starts: that one is not shown here.
  onPhaseChanged: {
    if (phoneInUse && phase !== "idle") {
      lingerTimer.stop()
      lingering = false
    }
  }

  Timer {
    id: lingerTimer
    interval: 4500
    onTriggered: root.lingering = false
  }

  readonly property string bubbleHeadline: {
    if (confirm) return confirm.question
    if (tuneShown) return service.tuneText
    if (liveSpeech !== "") return liveSpeech
    if (phase === "listening") return strings.t("state.listening") + "…"
    if (phase === "thinking") return strings.t("state.thinking") + "…"
    if (phase === "acting") return lastProgress !== "" ? lastProgress : (strings.t("state.acting") + "…")
    return ""
  }

  OverlayWindow {
    id: overlay
    // Off the screen at once while Omi takes a screenshot or recording, so it is not in it.
    shown: root.shown && !(root.service && root.service.overlayHidden)
    shownLayer: WlrLayer.Overlay
    shownKeyboardFocus: WlrKeyboardFocus.None
    // Visual-only unless a Yes/No confirmation or tuning is on (then only the bubble catches clicks).
    mask: Region {
      item: root.interactive ? bubbleCard : null
    }

    readonly property real screenW: overlay.width > 0 ? overlay.width : 1920
    readonly property real screenH: overlay.height > 0 ? overlay.height : 1080
    readonly property real margin: Style.space(26)
    readonly property real mascotSize: Style.space(58)
    readonly property real bubbleGap: Style.space(12)

    // Target point when Omi is pointing/moving on screen. Omi itself never moves.
    readonly property bool hasTarget: root.mascot !== null
    readonly property real targetX: hasTarget ? Math.max(12, Math.min(screenW - 12, root.mascot.x)) : 0
    readonly property real targetY: hasTarget ? Math.max(12, Math.min(screenH - 12, root.mascot.y)) : 0

    // Omi stays anchored in the bottom-right corner; the bubble sits to its left.
    readonly property real mascotX: screenW - margin - mascotSize
    readonly property real mascotY: screenH - margin - mascotSize

    // Gaze vector: look directly at pointed target when pointing, otherwise follow the live mouse cursor!
    readonly property real omiCenterX: mascotAvatar.x + mascotAvatar.width / 2
    readonly property real omiCenterY: mascotAvatar.y + mascotAvatar.height / 2
    readonly property bool followCursor: !hasTarget && root.service && root.service.hasCursor
    readonly property real gazeTargetX: hasTarget ? targetX : (followCursor ? root.service.cursorX : omiCenterX)
    readonly property real gazeTargetY: hasTarget ? targetY : (followCursor ? root.service.cursorY : omiCenterY)
    readonly property real dx: (hasTarget || followCursor) ? (gazeTargetX - omiCenterX) : 0
    readonly property real dy: (hasTarget || followCursor) ? (gazeTargetY - omiCenterY) : 0
    readonly property real dist: Math.max(1, Math.sqrt(dx * dx + dy * dy))
    // Scale gaze softly with distance so nearby cursor movements feel playful and natural.
    readonly property real gazeScale: hasTarget ? 1.0 : Math.min(1.0, dist / 240.0)

    // ---- Trail, frame, action mark and label at the target (styled per mascot) ----
    ScreenPointer {
      id: pointer
      objectName: "omiPointerArrow"
      anchors.fill: parent
      persona: mascotAvatar.look
      target: root.mascot
      live: overlay.contentRevealed
      strings: root.strings
      originX: overlay.omiCenterX
      originY: overlay.omiCenterY
      originRadius: overlay.mascotSize * 0.62
      foreground: Commons.Color.popups.text
      accent: Commons.Color.accent
      urgent: Commons.Color.urgent
      warm: Commons.Color.warning
      background: Commons.Color.background
    }

    // ---- Speech Bubble Card (anchored beside Omi; grows upward/leftward without moving Omi) ----
    // While tuning look to talk it is a large card centred on screen instead.
    BorderSurface {
      id: bubbleCard
      objectName: "omiBubble"
      readonly property bool big: root.tuneShown
      visible: root.bubbleHeadline !== ""
      width: big ? Math.min(overlay.screenW - 2 * overlay.margin, Style.space(760))
                 : Math.min(Style.space(340), Math.max(Style.space(140), bubbleCol.implicitWidth + Style.space(26)))
      height: bubbleCol.implicitHeight + (big ? Style.space(48) : Style.space(20))
      x: big ? (overlay.screenW - width) / 2 : Math.max(overlay.margin, mascotAvatar.x - width - overlay.bubbleGap)
      y: big ? Math.max(overlay.margin, (overlay.screenH - height) / 2)
             : Math.max(Style.space(44), Math.min(overlay.screenH - height - overlay.margin, mascotAvatar.y + mascotAvatar.height - height))
      opacity: overlay.contentRevealed ? 1 : 0
      scale: overlay.contentRevealed ? 1 : 0.96
      color: Util.alpha(Commons.Color.popups.background, 0.96)
      borderSpec: Border.surfaceSpec(
        "popups",
        "border",
        root.confirm ? Commons.Color.urgent : Commons.Color.popups.border,
        Math.max(1, Style.space(2))
      )
      radius: Style.cornerRadius

      Behavior on opacity { NumberAnimation { duration: Style.duration(180); easing.type: Easing.OutCubic } }
      Behavior on scale { NumberAnimation { duration: Style.duration(180); easing.type: Easing.Bezier; easing.bezierCurve: Style.easeOut } }

      ColumnLayout {
        id: bubbleCol
        anchors.fill: parent
        anchors.margins: bubbleCard.big ? Style.space(24) : Style.space(11)
        spacing: bubbleCard.big ? Style.space(14) : Style.space(5)

        // Header row: Omi name + state pill
        RowLayout {
          Layout.fillWidth: true
          spacing: Style.space(8)

          Text {
            objectName: "omiBubbleTitle"
            Layout.fillWidth: bubbleCard.big
            textFormat: Text.PlainText
            text: bubbleCard.big && root.service.tuneTitle !== "" ? root.service.tuneTitle : strings.t("title")
            color: Commons.Color.accent
            font.family: Style.font.family
            font.pixelSize: bubbleCard.big ? Style.font.subtitle : Style.font.caption
            font.bold: true
            wrapMode: Text.WordWrap
          }

          Text {
            visible: !bubbleCard.big
            textFormat: Text.PlainText
            text: strings.t("state." + root.phase).toUpperCase()
            color: root.confirm ? Commons.Color.urgent : Util.alpha(Commons.Color.popups.text, 0.6)
            font.family: Style.font.family
            font.pixelSize: Math.max(9, Style.font.caption - 1)
            font.bold: true
            font.letterSpacing: 0.9
          }

          Item { Layout.fillWidth: true }
        }

        // User utterance preview (subtle)
        Text {
          visible: root.lastUserText !== "" && !root.confirm && root.phase !== "listening" && !bubbleCard.big
          Layout.fillWidth: true
          textFormat: Text.PlainText
          text: "“" + root.lastUserText + "”"
          color: Util.alpha(Commons.Color.popups.text, 0.58)
          font.family: Style.font.family
          font.pixelSize: Style.font.caption
          wrapMode: Text.WordWrap
          maximumLineCount: 4
          elide: Text.ElideRight
        }

        // Main speech / action / confirm text
        Text {
          objectName: "omiBubbleText"
          Layout.fillWidth: true
          textFormat: Text.PlainText
          text: root.bubbleHeadline
          color: Commons.Color.popups.text
          font.family: Style.font.family
          font.pixelSize: bubbleCard.big ? Math.round(Style.font.body * 1.7) : Style.font.body
          lineHeight: bubbleCard.big ? 1.15 : 1.0
          wrapMode: Text.WordWrap
          maximumLineCount: bubbleCard.big ? 16 : 6
          elide: Text.ElideRight
        }

        // Tuning: a warning such as "I can't see your face"
        Text {
          objectName: "tuneNote"
          visible: bubbleCard.big && root.tuning && root.service.tuneNote !== ""
          Layout.fillWidth: true
          textFormat: Text.PlainText
          text: root.service ? root.service.tuneNote : ""
          color: Commons.Color.urgent
          font.family: Style.font.family
          font.pixelSize: Style.font.body
          font.bold: true
          wrapMode: Text.WordWrap
        }

        // Tuning: how much of the current step is left
        Rectangle {
          id: tuneTrack
          objectName: "tuneTimer"
          visible: bubbleCard.big && root.tuning && root.service.tuneSeconds > 0 && !root.confirm
          Layout.fillWidth: true
          Layout.preferredHeight: Math.max(4, Style.space(6))
          radius: height / 2
          color: Util.alpha(Commons.Color.popups.text, 0.15)

          property real done: 0  // share of the step already gone, 0..1

          Rectangle {
            height: parent.height
            width: parent.width * tuneTrack.done
            radius: parent.radius
            color: Commons.Color.accent
          }

          NumberAnimation {
            id: tuneFillAnim
            target: tuneTrack
            property: "done"
            to: 1
          }

          function restart() {
            tuneFillAnim.stop()
            var left = root.service ? root.service.tuneSeconds : 0
            var total = root.service ? Math.max(left, root.service.tuneTotal) : 0
            if (left <= 0 || total <= 0) { done = 0; return }
            done = 1 - left / total
            tuneFillAnim.from = done
            tuneFillAnim.duration = left * 1000
            tuneFillAnim.start()
          }

          Connections {
            target: root.service
            function onTuneSerialChanged() { tuneTrack.restart() }
          }
        }

        // Detail text on confirmation
        Text {
          visible: root.confirm !== null && root.confirm.detail !== ""
          Layout.fillWidth: true
          textFormat: Text.PlainText
          text: root.confirm ? root.confirm.detail : ""
          color: Util.alpha(Commons.Color.popups.text, 0.65)
          font.family: Style.font.family
          font.pixelSize: Style.font.caption
          wrapMode: Text.WrapAnywhere
          maximumLineCount: 4
          elide: Text.ElideRight
        }

        // Interactive Yes / No confirmation buttons right on the speech bubble
        RowLayout {
          visible: root.confirm !== null
          Layout.fillWidth: true
          spacing: Style.space(8)

          Button {
            objectName: "bubbleYesButton"
            text: strings.t("confirm.yes")
            bordered: true
            foreground: Commons.Color.popups.text
            fontFamily: Style.font.family
            onClicked: root.service.answer(true)
            Accessible.role: Accessible.Button
            Accessible.name: text
          }

          Button {
            objectName: "bubbleNoButton"
            text: strings.t("confirm.no")
            bordered: true
            foreground: Commons.Color.popups.text
            fontFamily: Style.font.family
            onClicked: root.service.answer(false)
            Accessible.role: Accessible.Button
            Accessible.name: text
          }

          Item { Layout.fillWidth: true }
        }

        // Tuning: stop part way (the shortcut does the same without the mouse)
        RowLayout {
          visible: bubbleCard.big && root.tuning
          Layout.fillWidth: true
          spacing: Style.space(10)

          Button {
            objectName: "tuneCancelButton"
            text: strings.t("tune.cancel")
            bordered: true
            foreground: Commons.Color.urgent
            fontFamily: Style.font.family
            onClicked: root.service.cancelLookTune()
            Accessible.role: Accessible.Button
            Accessible.name: text
          }

          Text {
            textFormat: Text.PlainText
            text: strings.t("tune.cancel_hint")
            color: Util.alpha(Commons.Color.popups.text, 0.6)
            font.family: Style.font.family
            font.pixelSize: Style.font.caption
          }

          Item { Layout.fillWidth: true }
        }
      }
    }

    // ---- Animated Omi Mascot (always anchored in the bottom-right corner) ----
    OmiMascot {
      id: mascotAvatar
      objectName: "companionMascot"
      persona: root.service ? root.service.mascotLook : "omi"
      x: overlay.mascotX
      y: overlay.mascotY
      opacity: overlay.contentRevealed ? 1 : 0
      scale: overlay.contentRevealed ? 1 : 0.96
      size: overlay.mascotSize
      phase: root.service ? root.service.mascotPhase : "offline"
      showHalo: true
      foreground: Commons.Color.popups.text
      accent: Commons.Color.accent
      urgent: Commons.Color.urgent
      background: Commons.Color.background
      lookX: (overlay.hasTarget || overlay.followCursor) ? (overlay.dx / overlay.dist) * overlay.gazeScale : 0
      lookY: (overlay.hasTarget || overlay.followCursor) ? (overlay.dy / overlay.dist) * overlay.gazeScale : 0

      Behavior on opacity { NumberAnimation { duration: Style.duration(180); easing.type: Easing.OutCubic } }
      Behavior on scale { NumberAnimation { duration: Style.duration(180); easing.type: Easing.Bezier; easing.bezierCurve: Style.easeOut } }
    }
  }
}
