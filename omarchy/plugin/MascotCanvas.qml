import QtQuick

// The 100 x 100 drawing space every look uses, scaled to the mascot's size, so a look
// is drawn once and stays sharp from the 18 px bar icon to the floating companion.
Item {
  id: canvas
  required property Item m
  default property alias content: art.data

  Item {
    id: art
    width: 100
    height: 100
    scale: canvas.m.size / 100
    transformOrigin: Item.TopLeft
  }
}
