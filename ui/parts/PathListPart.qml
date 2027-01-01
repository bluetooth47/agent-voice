import QtQuick
import "values.js" as Values

// `path-list`: files and folders. Under a "never touch" stand the ones the
// person keeps from every agent, which are changed on Communal.
EntryList {
  id: part

  readonly property string ruleName: slot.def.rule === undefined ? "" : String(slot.def.rule)

  add: "Add a file or folder"
  hint: "~/folder or file"
  most: 64
  check: Values.tidyPath
  // An empty "only here" list is not "everywhere".
  none: slot.board.defaultsOnly ? "" : ruleName === "paths.only" ? "Nothing on it: it may look nowhere."
        : ruleName === "paths.never" && others.length > 0 ? "" : "Nothing yet."
  others: ruleName !== "paths.never" ? []
          : Values.list(slot.board.shared ? slot.board.shared.neverTouch : []).filter(function(x) { return typeof x === "string" }).map(function(x) {
              return { words: x, aside: slot.board.agent.held && slot.board.agent.held.shared === "enforced" ? "every agent" : "every agent, only told" } })
}
