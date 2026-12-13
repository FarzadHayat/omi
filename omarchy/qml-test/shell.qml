import QtQuick
import QtTest
import Quickshell
import "plugin" as Omi

// Harness for the omi bar widget: loads the real plugin against a fake bar and a
// fake daemon (fake_daemon.py), drives it, and prints one CHECK line per result.
// Run by tests/test_install.py in a separate quickshell on the offscreen platform,
// so it never touches the running Omarchy shell or the screen.
ShellRoot {
  id: shell

  QtObject {
    id: fakeBar
    property color foreground: "#cdd6f4"
    property color barForeground: "#cdd6f4"
    property color background: "#1e1e2e"
    property color urgent: "#f38ba8"
    property string fontFamily: "monospace"
    property string position: "top"
    property bool vertical: false
    property int barSize: 26
    property bool foregroundAnimationEnabled: false
    function showTooltip(target, text) {}
    function hideTooltip(target) {}
    function setCenterHoverRevealSuppressed(value) {}
    function switchPanelFrom(owner, direction) { return false }
  }

  FloatingWindow {
    id: window
    visible: true
    implicitWidth: 120
    implicitHeight: 40

    Omi.Panel {
      id: widget
      bar: fakeBar
      width: 40
      height: 30

      TestEvent { id: keys }
    }
  }

  function check(name, ok, detail) {
    console.log("CHECK " + (ok ? "pass " : "FAIL ") + name + (detail !== undefined ? " " + JSON.stringify(detail) : ""))
  }

  function find(item, name) {
    if (!item) return null
    if (item.objectName === name) return item
    var kids = item.children || []
    for (var i = 0; i < kids.length; i++) {
      var hit = find(kids[i], name)
      if (hit) return hit
    }
    return null
  }

  property var omi: widget.service
  property int step: 0
  property var phasesSeen: []
  property bool spawnChecked: false

  Connections {
    target: shell.omi
    function onPhaseChanged() { shell.phasesSeen = shell.phasesSeen.concat([shell.omi.phase]) }
  }

  Connections {
    target: widget.companion
    function onRevealedChanged() {
      if (widget.companion.revealed && !shell.spawnChecked) {
        shell.spawnChecked = true
        var m = shell.find(widget.companion, "companionMascot")
        var ok = m !== null && m.x > 1700 && m.y > 900
        shell.check("companion spawns in bottom right", ok, m ? [m.x, m.y] : null)
      }
    }
  }

  // The fake daemon plays its script as soon as the widget subscribes; each step
  // waits for what the previous one should have produced.
  Timer {
    interval: 100
    repeat: true
    running: true
    // Simulated key presses process events, so this can fire again mid-step;
    // a step must run once.
    property bool inStep: false
    onTriggered: {
      if (inStep) return
      inStep = true
      try { runStep() } finally { inStep = false }
    }
    function runStep() {
      var h = shell.omi
      if (shell.step === 0 && h.confirm !== null) {
        shell.check("connected", h.connected)
        shell.check("phases", ["listening", "thinking", "speaking", "acting", "confirming"].every(function(p) {
          return shell.phasesSeen.indexOf(p) >= 0
        }), shell.phasesSeen)
        shell.check("transcript", h.lines.length === 2 && h.lines[0].role === "user"
          && h.lines[1].text === "<b>not bold</b>", h.lines)
        shell.check("confirm", h.confirm.id === "q-1" && h.confirm.question === "Delete the file notes.txt?", h.confirm)
        shell.check("mascot point", h.mascot !== null && h.mascot.x === 420 && h.mascot.label === "Save button", h.mascot)
        var pm = shell.find(widget.companion, "companionMascot")
        var arrow = shell.find(widget.companion, "omiPointerArrow")
        shell.check("omi stays bottom right while pointing", pm !== null && pm.x > 1700 && pm.y > 900, pm ? [pm.x, pm.y] : null)
        shell.check("pointer arrow shown", arrow !== null && arrow.visible === true && arrow.drawn === true, arrow ? [arrow.visible, arrow.drawn] : null)
        shell.check("cursor tracked", h.hasCursor === true && h.cursorX === 640 && h.cursorY === 420, [h.hasCursor, h.cursorX, h.cursorY])
        shell.check("wake status", h.wakeEnabled === true, h.wakeEnabled)
        shell.check("look to talk status", h.lookToTalk === true && h.lookCamera === "/dev/video2" && h.cameras.length === 2, [h.lookToTalk, h.lookCamera, h.cameras.length])
        shell.check("settings hydrated", h.talker === "claude" && h.sttEngine === "nemotron" && h.ttsEngine === "kokoro" && h.voice === "af_heart" && h.ttsSpeed === 1.15 && h.wakeCallMode === "auto" && h.wakeSensitivity === "medium" && widget.installedProviders.length === 2, [h.talker, h.sttEngine, h.ttsEngine, h.voice, h.ttsSpeed, h.wakeCallMode])
        shell.check("companion shown", widget.companion.shown === true && widget.companion.interactive === true, widget.companion.shown)
        shell.check("accessible label", widget.accessibleLabel === "Omi: Waiting for your answer", widget.accessibleLabel)
        widget.open()
        shell.step = 1
      } else if (shell.step === 1 && widget.opened) {
        shell.check("cursor on yes", widget.currentRow === "yes", widget.currentRow)
        widget.moveCursor(1)
        shell.check("cursor moves to no", widget.currentRow === "no", widget.currentRow)
        widget.moveCursor(-1)
        widget.activate(widget.currentRow)
        shell.check("answered", h.confirm === null)
        shell.step = 2
      } else if (shell.step === 2 && h.phase === "idle") {
        shell.check("rows without question", JSON.stringify(widget.rows) === JSON.stringify(["input", "wake", "look", "settings"]) && !widget.busy, widget.rows)
        widget.setRowCursor("input")
        widget.moveCursor(2)
        var lookButton = shell.find(widget, "lookButton")
        var wakeButton = shell.find(widget, "wakeButton")
        shell.check("look to talk beside wake has keyboard focus", lookButton.visible && lookButton.text === "Look to talk: On"
          && lookButton.y === wakeButton.y && lookButton.x > wakeButton.x && widget.currentRow === "look")
        widget.activate(widget.currentRow)
        shell.step = 7
      } else if (shell.step === 7 && !h.lookToTalk) {
        var lookButton = shell.find(widget, "lookButton")
        shell.check("look to talk shows off after keyboard activation", lookButton.text === "Look to talk: Off")
        lookButton.clicked()
        shell.step = 8
      } else if (shell.step === 8 && h.lookToTalk) {
        shell.check("look to talk shows on after click", shell.find(widget, "lookButton").text === "Look to talk: On")
        h.receive(JSON.stringify({ event: "settings", ui: { mascot: "ghost" } }))
        var barMascot = shell.find(widget, "barMascot")
        shell.check("mascot look follows settings", barMascot.persona === "ghost" && barMascot.look === "ghost"
          && shell.find(widget.companion, "companionMascot").persona === "ghost", barMascot.persona)
        widget.moveCursor(1)
        shell.check("cursor reaches settings", widget.currentRow === "settings", widget.currentRow)
        widget.activate(widget.currentRow)
        var voiceTab = shell.find(widget, "settingsTab_voice")
        var listeningTab = shell.find(widget, "settingsTab_listening")
        var speed = shell.find(widget, "speedDropdown")
        var listening = shell.find(widget, "callModeDropdown")
        shell.check("settings open to Voice", voiceTab.activeFocus && speed.visible && !listening.visible)
        keys.keyClick(Qt.Key_Tab, Qt.NoModifier, 0)
        keys.keyClick(Qt.Key_Return, Qt.NoModifier, 0)
        shell.check("Tab reaches Speech speed first", speed.popupOpen)
        keys.keyClick(Qt.Key_Escape, Qt.NoModifier, 0)
        keys.keyClick(Qt.Key_Backtab, Qt.ShiftModifier, 0)
        keys.keyClick(Qt.Key_Right, Qt.NoModifier, 0)
        shell.check("arrow keys switch sections", listeningTab.activeFocus && listening.visible && !speed.visible)
        shell.find(widget, "settingsTab_brain").clicked()
        shell.check("click switches to Brain", shell.find(widget, "providerDropdown").visible && !listening.visible)
        shell.find(widget, "settingsTab_worker").clicked()
        shell.check("Worker shows background job settings", shell.find(widget, "workerDropdown").visible
          && !shell.find(widget, "providerDropdown").visible)
        shell.find(widget, "settingsTab_mascot").clicked()
        var catTile = shell.find(widget, "look_cat")
        if (catTile) catTile.clicked()
        shell.check("mascot picker switches the look", catTile !== null && h.mascotLook === "cat" && barMascot.look === "cat",
          [catTile !== null, h.mascotLook])
        shell.find(widget, "settingsButton").clicked()
        shell.check("closing Settings restores the cursor", !widget.settingsOpen && widget.currentRow === "settings")
        h.receive(JSON.stringify({ event: "tune", active: true, title: "Step 2 of 3 · Talk to Omi",
          text: "Read this out loud:\n\"Hey Omi, check my day.\"", note: "", seconds: 10, total: 10 }))
        var card = shell.find(widget.companion, "omiBubble")
        var cardText = shell.find(widget.companion, "omiBubbleText")
        var mid = card ? card.x + card.width / 2 : -1
        shell.check("tuning card large and centred", card !== null && card.visible && card.width >= 600
          && Math.abs(mid - 960) < 2 && cardText.text.indexOf("check my day") >= 0, card ? [card.x, card.width, card.visible] : null)
        var cancel = shell.find(widget.companion, "tuneCancelButton")
        shell.check("tuning can be cancelled", cancel !== null && cancel.visible && widget.companion.interactive === true
          && typeof h.cancelLookTune === "function", cancel ? cancel.visible : null)
        h.receive(JSON.stringify({ event: "tune", active: false }))
        shell.check("tuning card stays up to finish reading", widget.companion.shown === true && card.visible && card.width >= 600, [widget.companion.shown, card.visible])
        h.receive(JSON.stringify({ event: "voice_call", phase: "idle", configured: true }))
        shell.check("configured agent adds no button to the main panel", shell.find(widget, "voiceCallButton") === null
          && JSON.stringify(widget.rows) === JSON.stringify(["input", "wake", "look", "settings"]))
        h.receive(JSON.stringify({ event: "voice_call", phase: "active", configured: true }))
        h.receive(JSON.stringify({ event: "transcript", role: "assistant", text: "Hello from ElevenLabs.", source: "elevenlabs" }))
        shell.step = 5
      } else if (shell.step === 5 && h.callPhase === "active" && h.lines.length === 3) {
        var endButton = shell.find(widget, "stopButton")
        shell.check("call can end from the focused row", endButton && endButton.visible && widget.currentRow === "stop")
        shell.check("call caption identifies ElevenLabs", h.lines[2].source === "elevenlabs" && widget.stateLabel === "ElevenLabs call active")
        widget.activate(widget.currentRow)
        shell.step = 6
      } else if (shell.step === 6 && h.callPhase === "idle") {
        shell.check("regular typing restored", shell.find(widget, "requestField").activeFocus)
        h.receive(JSON.stringify({ event: "progress", text: "Reading the logs", job_id: "j1" }))
        shell.check("background job shows the mascot working", h.phase === "idle" && shell.find(widget, "barMascot").phase === "acting", [h.phase, shell.find(widget, "barMascot").phase])
        h.receive(JSON.stringify({ event: "progress", text: "Done", job_id: "j1", done: true, ok: true }))
        shell.check("mascot rests when the job is done", shell.find(widget, "barMascot").phase === "idle", shell.find(widget, "barMascot").phase)
        // A phone's turn: the desktop companion keeps out of it, but still points when asked.
        var c = widget.companion
        h.clearMascot()
        h.receive(JSON.stringify({ event: "phone", in_use: true }))
        h.receive(JSON.stringify({ event: "state", state: "speaking" }))
        h.receive(JSON.stringify({ event: "speech", text: "Said on the phone." }))
        shell.check("companion keeps out of a phone's turn", h.phoneInUse === true && !c.activeNow
          && c.shown === c.tuneShown, [h.phoneInUse, c.activeNow, c.shown])
        h.receive(JSON.stringify({ event: "state", state: "idle" }))
        shell.check("and does not linger after it", !c.activeNow && c.shown === c.tuneShown, [c.activeNow, c.shown])
        h.receive(JSON.stringify({ event: "mascot", action: "point", x: 300, y: 200, label: "Here", duration: 2 }))
        shell.check("pointing still shows while the phone is in use", c.activeNow === true, c.activeNow)
        h.clearMascot()
        // A turn started at the PC while the phone still holds voice mode: the daemon says
        // phone false for it, so it shows with its question card, and its reply stays up to
        // be read once the phone is back in use, until the phone's next turn starts.
        h.receive(JSON.stringify({ event: "phone", in_use: false }))
        h.receive(JSON.stringify({ event: "state", state: "confirming" }))
        h.receive(JSON.stringify({ event: "confirm_request", id: "q1", question: "Delete the old logs?" }))
        var yes = shell.find(c, "bubbleYesButton")
        shell.check("a PC turn shows with its question while the phone holds voice mode", c.shown && c.interactive
          && yes !== null && yes.visible, [c.shown, c.interactive, yes ? yes.visible : null])
        h.receive(JSON.stringify({ event: "state", state: "speaking" }))
        h.receive(JSON.stringify({ event: "speech", text: "Deleted them." }))
        h.receive(JSON.stringify({ event: "state", state: "idle" }))
        h.receive(JSON.stringify({ event: "phone", in_use: true }))
        shell.check("its reply lingers once the phone is back in use", c.lingering && c.shown, [c.lingering, c.shown])
        h.receive(JSON.stringify({ event: "state", state: "thinking" }))
        shell.check("until the phone's next turn starts", !c.lingering && !c.activeNow && c.shown === c.tuneShown,
          [c.lingering, c.activeNow, c.shown])
        h.receive(JSON.stringify({ event: "state", state: "idle" }))
        h.receive(JSON.stringify({ event: "phone", in_use: false }))
        h.receive(JSON.stringify({ event: "state", state: "listening" }))
        shell.check("companion is back once the phone is put down", !h.phoneInUse && c.activeNow === true, [h.phoneInUse, c.activeNow])
        h.receive(JSON.stringify({ event: "state", state: "idle" }))
        shell.check("say", h.say("  open the browser  "))
        h.stop()
        shell.step = 3
      } else if (shell.step === 3 && h.notice !== "") {
        shell.check("refusal shown", h.notice === "a question is waiting for the user's answer", h.notice)
        shell.step = 4
      } else if (shell.step === 4 && !h.connected) {
        shell.check("offline when daemon goes", h.phase === "offline" && widget.accessibleLabel === "Omi: Not running", h.phase)
        console.log("HARNESS DONE")
        Qt.quit()
      }
    }
  }

  Timer {
    interval: 15000
    running: true
    onTriggered: { console.log("HARNESS TIMEOUT at step " + shell.step); Qt.quit() }
  }
}
