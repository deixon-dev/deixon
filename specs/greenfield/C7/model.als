module c7

sig Server {}
sig Schema {}

-- @req R1
sig Tool {
  server: one Server,
  schema: one Schema
}

-- @req R2
sig Call {
  tool: one Tool,
  arg: set Argument
}

-- @req R3
sig Argument {
  definedIn: one Schema
}

-- @req R4
fact ArgumentsComeFromTheToolsSchema {
  all c: Call | all a: c.arg | a.definedIn = c.tool.schema
}

-- @req R4
assert CallArgumentsMatchToolsSchema {
  no c: Call | some a: c.arg | a.definedIn != c.tool.schema
}

run Witness { some c: Call | some c.arg } for 4
check CallArgumentsMatchToolsSchema for 4
