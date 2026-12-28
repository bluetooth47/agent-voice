import QtQuick

// The one line saying whether an application agent is held to its rules or
// only told them, for its card, its approval and the Crew map. Empty until
// it is built. Reads `agent.held` and nothing else.
Item {
  required property var s
  required property var agent
  // Whole, beside Approve and at the top of its page; short on its card.
  property bool full: false
}
