import QtQuick

// The change an application agent proposes, on its own page: what it heard,
// each setting before and after, yes and no. Empty until it is built. The
// card is the daemon's; its answer goes through `agentvoice permit`.
Item {
  required property var s
  required property var agent
  // The card as `agentvoice pending` gives it, or null for none.
  property var request: null
  // "allow", "allow-loosen" (after its second confirm) or "deny".
  signal answered(string verdict)
}
