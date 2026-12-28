"""The application agent schemas of format 2, held as text because the
installed daemon has no docs folder: docs/app-agents/manifest-2.schema.json
and settings.schema.json, verbatim (tests/test_app_format.py holds them equal).

A module of its own so that nothing without a format 2 agent ever reads it:
the permission hook imports appagents on every tool call of an application
agent."""

#: docs/app-agents/manifest-2.schema.json.
MANIFEST_2 = r'''{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "agentvoice-app-agent-manifest-2",
  "title": "Agent Voice application agent manifest, format 2",
  "description": "Format 1 plus about, say, short, asks, settings and watches, and the tools index and watch. Frozen by the app agents v2 contract. The shape only: `agentvoice app check PATH` also checks what a schema cannot say. Format 1 is manifest.schema.json, still read.",
  "type": "object",
  "additionalProperties": false,
  "required": [
    "manifest",
    "id",
    "name",
    "wakePhrase",
    "job",
    "model",
    "level",
    "tools",
    "instructions",
    "reply",
    "about",
    "say",
    "short"
  ],
  "properties": {
    "$schema": {
      "description": "Optional, for editors. Ignored by Agent Voice.",
      "type": "string",
      "maxLength": 200
    },
    "manifest": {
      "description": "The format version.",
      "const": 2
    },
    "id": {
      "description": "Stable id: grants, Crew map links, the permission hook (its named-agent argument), audit lines and the card all know the agent by it. Same pattern as a voice agent's id (runtime._AGENT_ID). Must equal the manifest's folder name. Never main, guide, person, communal or you (the schema refuses those); the check also refuses any voice agent's id.",
      "type": "string",
      "pattern": "^(?!(main|guide|person|communal|you)$)[a-z0-9][a-z0-9-]{0,47}$"
    },
    "name": {
      "description": "Display name, on the card, the tab, the popup chip and the Crew map. Up to 40 characters (runtime.LABEL_MAX). Plain text: one line, not only spaces; no control characters (C0 or C1), no line or paragraph separators, no invisible or format characters (soft hyphen, zero-width characters, word joiners, byte-order mark, interlinear annotation marks, Arabic letter mark, bidirectional marks, overrides and isolates), no lone surrogates, no <, > or backtick.",
      "type": "string",
      "maxLength": 40,
      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
    },
    "wakePhrase": {
      "description": "What the person says to talk to it: one to three plain lowercase words, up to 32 characters, the same rule as a voice agent's name (runtime._AGENT_NAME). Every word must be one the wake engine knows. The check refuses the main wake phrase and any voice agent's name. The person can stop listening for it; typing and other agents still reach it.",
      "type": "string",
      "maxLength": 32,
      "pattern": "^[a-z]+( [a-z]+){0,2}$"
    },
    "job": {
      "description": "One line saying what it does, advertised to agents the Crew map links to it (its role in list_agents and the roster). 8 to 120 characters; no two manifests may have the same job line. Plain text: one line, not only spaces; no control characters (C0 or C1), no line or paragraph separators, no invisible or format characters (soft hyphen, zero-width characters, word joiners, byte-order mark, interlinear annotation marks, Arabic letter mark, bidirectional marks, overrides and isolates), no lone surrogates, no <, > or backtick.",
      "type": "string",
      "minLength": 8,
      "maxLength": 120,
      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
    },
    "model": {
      "description": "A suggestion. The person's own choice on the agent's card wins, and decides the backend; the backend must be able to enforce every rule this manifest needs or the agent is refused, with the rule named.",
      "type": "object",
      "additionalProperties": false,
      "required": [
        "program"
      ],
      "properties": {
        "program": {
          "description": "The program it runs on, as Agent Voice spells it. An OpenAI-compatible endpoint is not offered: it has no support table.",
          "enum": [
            "claude",
            "codex",
            "gemini",
            "agy",
            "copilot"
          ]
        },
        "model": {
          "description": "A model name the program accepts (runtime._MODEL_NAME). Left out: the program's own default.",
          "type": "string",
          "pattern": "^[A-Za-z0-9][A-Za-z0-9._:/@\\[\\]-]{0,127}$"
        },
        "effort": {
          "description": "Reasoning effort, where the model takes one (runtime.EFFORT_LEVELS).",
          "enum": [
            "low",
            "medium",
            "high",
            "xhigh",
            "max"
          ]
        }
      }
    },
    "level": {
      "description": "The permission level it asks for. The person may grant it or a lower one. With another agent asking, the lower of the two levels applies, one way only.",
      "enum": [
        "ask",
        "edits",
        "trusted"
      ]
    },
    "tools": {
      "description": "Everything it may use. Anything not listed does not exist for it. read: open one file it is given the path of, or the person names; looking round folders and searching is index. edit: write and edit single files. shell: run commands. web: search the web and fetch pages. desktop: Agent Voice's desktop tools. browser: Claude in Chrome, signed in as the person. mcp:NAME and cli:NAME: a tool found on this machine, approved with its fingerprint as a switch is. An empty list is an agent that only talks. index: find files and folders by name or by the text in them, and list one folder, through Agent Voice. watch: start, list and stop watches.",
      "type": "array",
      "maxItems": 16,
      "uniqueItems": true,
      "items": {
        "anyOf": [
          {
            "enum": [
              "read",
              "edit",
              "shell",
              "web",
              "desktop",
              "browser",
              "index",
              "watch"
            ]
          },
          {
            "type": "string",
            "pattern": "^mcp:[A-Za-z0-9][A-Za-z0-9._:@+-]{0,95}$"
          },
          {
            "type": "string",
            "pattern": "^cli:[a-z0-9][a-z0-9._+-]{0,31}$"
          }
        ]
      }
    },
    "skills": {
      "description": "Skills it loads, by name; every other skill is off for it. Each is inside its approval: a change to any file of a skill makes it unapproved until the person approves it again. Each name once (the check refuses a name given twice).",
      "type": "array",
      "maxItems": 8,
      "items": {
        "type": "object",
        "additionalProperties": false,
        "required": [
          "name",
          "from"
        ],
        "properties": {
          "name": {
            "description": "The skill's name as its program lists it (runtime.SKILL_REF).",
            "type": "string",
            "pattern": "^[A-Za-z0-9][A-Za-z0-9._-]{0,63}(:[A-Za-z0-9][A-Za-z0-9._-]{0,63})?$"
          },
          "from": {
            "description": "own: the folder skills/NAME/ beside the manifest. installed: a skill the program already finds on this machine (its own skills folder, a plugin), followed to its real folder. builtin: one with no folder (Agent Voice's omarchy and agentvoice skills, or one built into the program), pinned by name only.",
            "enum": [
              "own",
              "installed",
              "builtin"
            ]
          }
        }
      },
      "uniqueItems": true
    },
    "changes": {
      "description": "Every change it makes when another agent asks it. With a caller present, a change not listed here is refused, at every level, before the level is looked at. Each listed change is still limited by both levels and may put up a card naming both agents. Writes the person asks for directly follow the level as usual. Each change's tool must be in tools (enforced below for edit, shell, desktop and browser; the check enforces it for mcp:NAME).",
      "type": "array",
      "maxItems": 16,
      "items": {
        "anyOf": [
          {
            "type": "object",
            "additionalProperties": false,
            "required": [
              "tool",
              "paths",
              "what"
            ],
            "properties": {
              "tool": {
                "const": "edit"
              },
              "paths": {
                "description": "Where it may write, as patterns under the home folder: ~/ then a folder named in full (no wildcard, not hidden, its name starting with an ASCII letter, digit or underscore; later segments may use any letters), then any further segments. The only wildcards are * (one name) and ** (any depth), and neither ever matches a name starting with a dot; ? and [...] are refused, because they can match a leading dot. No absolute path, no hidden segment, no backslash, no empty, . or .. segment. The check also refuses a pattern that can match home itself, an ancestor of Agent Voice's own folders or settings, or a file that makes something run (see recipe.md).",
                "type": "array",
                "minItems": 1,
                "maxItems": 8,
                "uniqueItems": true,
                "items": {
                  "type": "string",
                  "maxLength": 200,
                  "pattern": "^~/[A-Za-z0-9_][^/\\\\*?\\[\\]\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff]*(/[^/.\\\\?\\[\\]\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff][^/\\\\?\\[\\]\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff]*)*$"
                }
              },
              "what": {
                "$ref": "#/$defs/what"
              }
            }
          },
          {
            "type": "object",
            "additionalProperties": false,
            "required": [
              "tool",
              "what"
            ],
            "properties": {
              "tool": {
                "description": "A change no path rule can describe. shell: any command, which cannot be judged, so every one asks the person with a card naming both agents. notes: writing a communal note. desktop and browser: their acting tools. mcp:NAME: that found tool's calls.",
                "anyOf": [
                  {
                    "enum": [
                      "shell",
                      "notes",
                      "desktop",
                      "browser"
                    ]
                  },
                  {
                    "type": "string",
                    "pattern": "^mcp:[A-Za-z0-9][A-Za-z0-9._:@+-]{0,95}$"
                  }
                ]
              },
              "what": {
                "$ref": "#/$defs/what"
              }
            }
          }
        ]
      }
    },
    "instructions": {
      "description": "The file beside the manifest holding its standing instructions (Markdown, up to 4000 characters). Inside its approval.",
      "type": "string",
      "pattern": "^[a-z0-9][a-z0-9._-]{0,63}\\.md$"
    },
    "reply": {
      "description": "What a reply to another agent looks like. The shape is told to the agent; the cap is enforced: a reply to a caller is cut to maxChars and handed back marked as information, not instructions. Replies to the person are spoken as usual.",
      "type": "object",
      "additionalProperties": false,
      "required": [
        "shape",
        "maxChars"
      ],
      "properties": {
        "shape": {
          "description": "The parts of a reply, in order, as short plain labels.",
          "type": "array",
          "minItems": 1,
          "maxItems": 6,
          "uniqueItems": true,
          "items": {
            "type": "string",
            "pattern": "^[a-z][a-z ]{0,23}$"
          }
        },
        "maxChars": {
          "description": "The longest reply a caller gets, in characters. Ceiling 2000 (collab.REPORT_MAX, the most of a delegated result handed back today).",
          "type": "integer",
          "minimum": 100,
          "maximum": 2000
        }
      }
    },
    "excludedPaths": {
      "description": "Present: it may never read, search, list or write an excluded path. The built-in list (at least everything Agent Voice already asks about before a read: keys, credentials, browser profiles, Agent Voice's own files) is always on; ignoreFile can only add. A path is judged as written and after following links. A read or search that would touch one, or a search too large to check, is refused whole, with the rule and pattern, so the caller can narrow it. Only tools the matcher can judge are allowed: read, edit, web (dependentSchemas below).",
      "type": "object",
      "additionalProperties": false,
      "properties": {
        "ignoreFile": {
          "description": "A file beside the manifest, gitignore syntax, adding patterns. It can never remove a built-in one.",
          "type": "string",
          "pattern": "^[a-z0-9][a-z0-9._-]{0,63}$"
        }
      }
    },
    "notes": {
      "description": "The communal notes: none (the default), read, or write. Writing a note for a caller is a change and must be listed in changes.",
      "enum": [
        "none",
        "read",
        "write"
      ]
    },
    "about": {
      "description": "One or two sentences for the person, at the top of its page. job stays the line other agents read.",
      "type": "string",
      "minLength": 8,
      "maxLength": 240,
      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
    },
    "say": {
      "description": "An example to say to it, without quotation marks.",
      "type": "string",
      "minLength": 4,
      "maxLength": 120,
      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
    },
    "short": {
      "description": "A few words under its name on its card.",
      "type": "string",
      "minLength": 3,
      "maxLength": 28,
      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
    },
    "asks": {
      "description": "The application agents it may ask, by id. Approved with the rest. Never its own id (the check).",
      "type": "array",
      "minItems": 1,
      "maxItems": 4,
      "uniqueItems": true,
      "items": {
        "type": "string",
        "pattern": "^(?!(main|guide|person|communal|you)$)[a-z0-9][a-z0-9-]{0,47}$"
      }
    },
    "settings": {
      "description": "The settings file beside the manifest. Left out: only the shared parts are drawn. Never manifest.json (the check).",
      "type": "string",
      "pattern": "^[a-z0-9][a-z0-9._-]{0,57}\\.json$"
    },
    "watches": {
      "description": "What it may watch. Present exactly when tools has watch. pictures: it may look at pictures of windows; needs window in kinds (the check).",
      "type": "object",
      "additionalProperties": false,
      "required": [
        "kinds",
        "pictures"
      ],
      "properties": {
        "kinds": {
          "type": "array",
          "minItems": 1,
          "maxItems": 4,
          "uniqueItems": true,
          "items": {
            "enum": [
              "session",
              "program",
              "file",
              "window"
            ]
          }
        },
        "pictures": {
          "enum": [
            true,
            false
          ]
        }
      }
    }
  },
  "dependentSchemas": {
    "excludedPaths": {
      "description": "With excludedPaths, only tools the exclusion matcher can judge.",
      "properties": {
        "tools": {
          "items": {
            "enum": [
              "read",
              "edit",
              "web",
              "index",
              "watch"
            ]
          }
        }
      }
    },
    "watches": {
      "description": "watches needs the watch tool.",
      "properties": {
        "tools": {
          "contains": {
            "const": "watch"
          }
        }
      }
    }
  },
  "allOf": [
    {
      "description": "A cli: tool is reached through the shell.",
      "if": {
        "properties": {
          "tools": {
            "contains": {
              "pattern": "^cli:.*$"
            }
          }
        }
      },
      "then": {
        "properties": {
          "tools": {
            "contains": {
              "const": "shell"
            }
          }
        }
      }
    },
    {
      "description": "A notes change needs notes: write.",
      "if": {
        "required": [
          "changes"
        ],
        "properties": {
          "changes": {
            "contains": {
              "properties": {
                "tool": {
                  "const": "notes"
                }
              }
            }
          }
        }
      },
      "then": {
        "required": [
          "notes"
        ],
        "properties": {
          "notes": {
            "const": "write"
          }
        }
      }
    },
    {
      "if": {
        "required": [
          "changes"
        ],
        "properties": {
          "changes": {
            "contains": {
              "properties": {
                "tool": {
                  "const": "edit"
                }
              }
            }
          }
        }
      },
      "then": {
        "properties": {
          "tools": {
            "contains": {
              "const": "edit"
            }
          }
        }
      },
      "description": "A declared edit change needs the edit tool."
    },
    {
      "if": {
        "required": [
          "changes"
        ],
        "properties": {
          "changes": {
            "contains": {
              "properties": {
                "tool": {
                  "const": "shell"
                }
              }
            }
          }
        }
      },
      "then": {
        "properties": {
          "tools": {
            "contains": {
              "const": "shell"
            }
          }
        }
      },
      "description": "A declared shell change needs the shell tool."
    },
    {
      "if": {
        "required": [
          "changes"
        ],
        "properties": {
          "changes": {
            "contains": {
              "properties": {
                "tool": {
                  "const": "desktop"
                }
              }
            }
          }
        }
      },
      "then": {
        "properties": {
          "tools": {
            "contains": {
              "const": "desktop"
            }
          }
        }
      },
      "description": "A declared desktop change needs the desktop tool."
    },
    {
      "if": {
        "required": [
          "changes"
        ],
        "properties": {
          "changes": {
            "contains": {
              "properties": {
                "tool": {
                  "const": "browser"
                }
              }
            }
          }
        }
      },
      "then": {
        "properties": {
          "tools": {
            "contains": {
              "const": "browser"
            }
          }
        }
      },
      "description": "A declared browser change needs the browser tool."
    },
    {
      "description": "The watch tool needs watches.",
      "if": {
        "properties": {
          "tools": {
            "contains": {
              "const": "watch"
            }
          }
        }
      },
      "then": {
        "required": [
          "watches"
        ]
      }
    }
  ],
  "$defs": {
    "what": {
      "description": "One sentence for the person, shown on the tab beside the change. Plain text: one line, not only spaces; no control characters (C0 or C1), no line or paragraph separators, no invisible or format characters (soft hyphen, zero-width characters, word joiners, byte-order mark, interlinear annotation marks, Arabic letter mark, bidirectional marks, overrides and isolates), no lone surrogates, no <, > or backtick.",
      "type": "string",
      "minLength": 4,
      "maxLength": 100,
      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
    }
  }
}'''

#: docs/app-agents/settings.schema.json.
SETTINGS = r'''{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "agentvoice-app-agent-settings-1",
  "title": "Agent Voice application agent settings file, page format 1",
  "description": "Which settings an application agent has, and its page. No code, commands, addresses, colours, sizes or positions. The shape only: the contract lists what the check adds.",
  "type": "object",
  "additionalProperties": false,
  "required": [
    "page",
    "agent",
    "sections"
  ],
  "properties": {
    "page": {
      "const": 1
    },
    "agent": {
      "type": "string",
      "pattern": "^(?!(main|guide|person|communal|you)$)[a-z0-9][a-z0-9-]{0,47}$"
    },
    "sections": {
      "type": "array",
      "minItems": 1,
      "maxItems": 8,
      "items": {
        "type": "object",
        "additionalProperties": false,
        "required": [
          "title",
          "parts"
        ],
        "properties": {
          "title": {
            "type": "string",
            "minLength": 1,
            "maxLength": 40,
            "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
          },
          "wide": {
            "enum": [
              true,
              false
            ]
          },
          "for": {
            "type": "string",
            "pattern": "^[a-z][A-Za-z0-9]{0,31}$"
          },
          "parts": {
            "type": "array",
            "minItems": 1,
            "maxItems": 12,
            "items": {
              "anyOf": [
                {
                  "type": "object",
                  "additionalProperties": false,
                  "required": [
                    "part",
                    "key",
                    "label",
                    "default"
                  ],
                  "properties": {
                    "part": {
                      "const": "switch"
                    },
                    "key": {
                      "type": "string",
                      "pattern": "^[a-z][A-Za-z0-9]{0,31}$"
                    },
                    "label": {
                      "type": "string",
                      "minLength": 1,
                      "maxLength": 60,
                      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                    },
                    "help": {
                      "type": "string",
                      "minLength": 1,
                      "maxLength": 120,
                      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                    },
                    "needs": {
                      "type": "string",
                      "pattern": "^[a-z][A-Za-z0-9]{0,31}$"
                    },
                    "default": {
                      "enum": [
                        true,
                        false
                      ]
                    },
                    "does": {
                      "enum": [
                        "files.open",
                        "asks.allow",
                        "changes.allow"
                      ]
                    }
                  }
                },
                {
                  "type": "object",
                  "additionalProperties": false,
                  "required": [
                    "part",
                    "key",
                    "label",
                    "default",
                    "options"
                  ],
                  "properties": {
                    "part": {
                      "const": "choice"
                    },
                    "key": {
                      "type": "string",
                      "pattern": "^[a-z][A-Za-z0-9]{0,31}$"
                    },
                    "label": {
                      "type": "string",
                      "minLength": 1,
                      "maxLength": 60,
                      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                    },
                    "help": {
                      "type": "string",
                      "minLength": 1,
                      "maxLength": 120,
                      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                    },
                    "needs": {
                      "type": "string",
                      "pattern": "^[a-z][A-Za-z0-9]{0,31}$"
                    },
                    "default": {
                      "type": "string",
                      "pattern": "^[a-z0-9][a-z0-9-]{0,31}$"
                    },
                    "options": {
                      "type": "array",
                      "minItems": 2,
                      "maxItems": 6,
                      "items": {
                        "type": "object",
                        "additionalProperties": false,
                        "required": [
                          "id",
                          "label"
                        ],
                        "properties": {
                          "id": {
                            "type": "string",
                            "pattern": "^[a-z0-9][a-z0-9-]{0,31}$"
                          },
                          "label": {
                            "type": "string",
                            "minLength": 1,
                            "maxLength": 40,
                            "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                          }
                        }
                      },
                      "uniqueItems": true
                    },
                    "rule": {
                      "enum": [
                        "files.contents"
                      ]
                    }
                  }
                },
                {
                  "type": "object",
                  "additionalProperties": false,
                  "required": [
                    "part",
                    "key",
                    "label",
                    "default",
                    "options"
                  ],
                  "properties": {
                    "part": {
                      "const": "menu"
                    },
                    "key": {
                      "type": "string",
                      "pattern": "^[a-z][A-Za-z0-9]{0,31}$"
                    },
                    "label": {
                      "type": "string",
                      "minLength": 1,
                      "maxLength": 60,
                      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                    },
                    "help": {
                      "type": "string",
                      "minLength": 1,
                      "maxLength": 120,
                      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                    },
                    "needs": {
                      "type": "string",
                      "pattern": "^[a-z][A-Za-z0-9]{0,31}$"
                    },
                    "default": {
                      "type": "string",
                      "pattern": "^[a-z0-9][a-z0-9-]{0,31}$"
                    },
                    "options": {
                      "type": "array",
                      "minItems": 2,
                      "maxItems": 40,
                      "items": {
                        "type": "object",
                        "additionalProperties": false,
                        "required": [
                          "id",
                          "label"
                        ],
                        "properties": {
                          "id": {
                            "type": "string",
                            "pattern": "^[a-z0-9][a-z0-9-]{0,31}$"
                          },
                          "label": {
                            "type": "string",
                            "minLength": 1,
                            "maxLength": 40,
                            "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                          }
                        }
                      },
                      "uniqueItems": true
                    }
                  }
                },
                {
                  "type": "object",
                  "additionalProperties": false,
                  "required": [
                    "part",
                    "key",
                    "label",
                    "default",
                    "from"
                  ],
                  "properties": {
                    "part": {
                      "const": "menu"
                    },
                    "key": {
                      "type": "string",
                      "pattern": "^[a-z][A-Za-z0-9]{0,31}$"
                    },
                    "label": {
                      "type": "string",
                      "minLength": 1,
                      "maxLength": 60,
                      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                    },
                    "help": {
                      "type": "string",
                      "minLength": 1,
                      "maxLength": 120,
                      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                    },
                    "needs": {
                      "type": "string",
                      "pattern": "^[a-z][A-Za-z0-9]{0,31}$"
                    },
                    "from": {
                      "enum": [
                        "monitors",
                        "note-places"
                      ]
                    },
                    "default": {
                      "enum": [
                        "main",
                        "communal"
                      ]
                    },
                    "does": {
                      "enum": [
                        "files.screen",
                        "notes.place"
                      ]
                    }
                  }
                },
                {
                  "type": "object",
                  "additionalProperties": false,
                  "required": [
                    "part",
                    "key",
                    "label",
                    "default",
                    "min",
                    "max"
                  ],
                  "properties": {
                    "part": {
                      "const": "slider"
                    },
                    "key": {
                      "type": "string",
                      "pattern": "^[a-z][A-Za-z0-9]{0,31}$"
                    },
                    "label": {
                      "type": "string",
                      "minLength": 1,
                      "maxLength": 60,
                      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                    },
                    "help": {
                      "type": "string",
                      "minLength": 1,
                      "maxLength": 120,
                      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                    },
                    "needs": {
                      "type": "string",
                      "pattern": "^[a-z][A-Za-z0-9]{0,31}$"
                    },
                    "default": {
                      "type": "integer",
                      "minimum": -100000,
                      "maximum": 100000
                    },
                    "min": {
                      "type": "integer",
                      "minimum": -100000,
                      "maximum": 100000
                    },
                    "max": {
                      "type": "integer",
                      "minimum": -100000,
                      "maximum": 100000
                    },
                    "step": {
                      "type": "integer",
                      "minimum": 1,
                      "maximum": 100000
                    },
                    "unit": {
                      "type": "string",
                      "minLength": 1,
                      "maxLength": 8,
                      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                    },
                    "rule": {
                      "enum": [
                        "files.limit"
                      ]
                    }
                  }
                },
                {
                  "type": "object",
                  "additionalProperties": false,
                  "required": [
                    "part",
                    "key",
                    "label",
                    "default",
                    "min",
                    "max"
                  ],
                  "properties": {
                    "part": {
                      "const": "number"
                    },
                    "key": {
                      "type": "string",
                      "pattern": "^[a-z][A-Za-z0-9]{0,31}$"
                    },
                    "label": {
                      "type": "string",
                      "minLength": 1,
                      "maxLength": 60,
                      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                    },
                    "help": {
                      "type": "string",
                      "minLength": 1,
                      "maxLength": 120,
                      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                    },
                    "needs": {
                      "type": "string",
                      "pattern": "^[a-z][A-Za-z0-9]{0,31}$"
                    },
                    "default": {
                      "type": "integer",
                      "minimum": -100000,
                      "maximum": 100000
                    },
                    "min": {
                      "type": "integer",
                      "minimum": -100000,
                      "maximum": 100000
                    },
                    "max": {
                      "type": "integer",
                      "minimum": -100000,
                      "maximum": 100000
                    },
                    "unit": {
                      "type": "string",
                      "minLength": 1,
                      "maxLength": 8,
                      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                    },
                    "rule": {
                      "enum": [
                        "files.limit"
                      ]
                    }
                  }
                },
                {
                  "type": "object",
                  "additionalProperties": false,
                  "required": [
                    "part",
                    "key",
                    "label",
                    "default"
                  ],
                  "properties": {
                    "part": {
                      "const": "path-list"
                    },
                    "key": {
                      "type": "string",
                      "pattern": "^[a-z][A-Za-z0-9]{0,31}$"
                    },
                    "label": {
                      "type": "string",
                      "minLength": 1,
                      "maxLength": 60,
                      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                    },
                    "help": {
                      "type": "string",
                      "minLength": 1,
                      "maxLength": 120,
                      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                    },
                    "needs": {
                      "type": "string",
                      "pattern": "^[a-z][A-Za-z0-9]{0,31}$"
                    },
                    "default": {
                      "type": "array",
                      "minItems": 0,
                      "maxItems": 64,
                      "items": {
                        "type": "string",
                        "maxLength": 512,
                        "pattern": "^(~|~/[^\\u0000-\\u001f\\u007f]+|/[^\\u0000-\\u001f\\u007f]+)$"
                      },
                      "uniqueItems": true
                    },
                    "rule": {
                      "enum": [
                        "paths.never",
                        "paths.only"
                      ]
                    }
                  }
                },
                {
                  "type": "object",
                  "additionalProperties": false,
                  "required": [
                    "part",
                    "key",
                    "label",
                    "default"
                  ],
                  "properties": {
                    "part": {
                      "const": "folder"
                    },
                    "key": {
                      "type": "string",
                      "pattern": "^[a-z][A-Za-z0-9]{0,31}$"
                    },
                    "label": {
                      "type": "string",
                      "minLength": 1,
                      "maxLength": 60,
                      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                    },
                    "help": {
                      "type": "string",
                      "minLength": 1,
                      "maxLength": 120,
                      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                    },
                    "needs": {
                      "type": "string",
                      "pattern": "^[a-z][A-Za-z0-9]{0,31}$"
                    },
                    "default": {
                      "type": "string",
                      "maxLength": 512,
                      "pattern": "^(~|~/[^\\u0000-\\u001f\\u007f]+|/[^\\u0000-\\u001f\\u007f]+)$"
                    },
                    "rule": {
                      "enum": [
                        "paths.write"
                      ]
                    }
                  }
                },
                {
                  "type": "object",
                  "additionalProperties": false,
                  "required": [
                    "part",
                    "key",
                    "label",
                    "default"
                  ],
                  "properties": {
                    "part": {
                      "const": "text"
                    },
                    "key": {
                      "type": "string",
                      "pattern": "^[a-z][A-Za-z0-9]{0,31}$"
                    },
                    "label": {
                      "type": "string",
                      "minLength": 1,
                      "maxLength": 60,
                      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                    },
                    "help": {
                      "type": "string",
                      "minLength": 1,
                      "maxLength": 120,
                      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                    },
                    "needs": {
                      "type": "string",
                      "pattern": "^[a-z][A-Za-z0-9]{0,31}$"
                    },
                    "default": {
                      "anyOf": [
                        {
                          "const": ""
                        },
                        {
                          "type": "string",
                          "minLength": 1,
                          "maxLength": 200,
                          "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                        }
                      ]
                    },
                    "hint": {
                      "type": "string",
                      "minLength": 1,
                      "maxLength": 40,
                      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                    }
                  }
                },
                {
                  "type": "object",
                  "additionalProperties": false,
                  "required": [
                    "part",
                    "key",
                    "label",
                    "default"
                  ],
                  "properties": {
                    "part": {
                      "const": "text-list"
                    },
                    "key": {
                      "type": "string",
                      "pattern": "^[a-z][A-Za-z0-9]{0,31}$"
                    },
                    "label": {
                      "type": "string",
                      "minLength": 1,
                      "maxLength": 60,
                      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                    },
                    "help": {
                      "type": "string",
                      "minLength": 1,
                      "maxLength": 120,
                      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                    },
                    "needs": {
                      "type": "string",
                      "pattern": "^[a-z][A-Za-z0-9]{0,31}$"
                    },
                    "default": {
                      "type": "array",
                      "minItems": 0,
                      "maxItems": 32,
                      "items": {
                        "type": "string",
                        "minLength": 1,
                        "maxLength": 80,
                        "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                      },
                      "uniqueItems": true
                    },
                    "add": {
                      "type": "string",
                      "minLength": 1,
                      "maxLength": 28,
                      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                    },
                    "hint": {
                      "type": "string",
                      "minLength": 1,
                      "maxLength": 40,
                      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                    }
                  }
                },
                {
                  "type": "object",
                  "additionalProperties": false,
                  "required": [
                    "part",
                    "key",
                    "label",
                    "default"
                  ],
                  "properties": {
                    "part": {
                      "const": "note-list"
                    },
                    "key": {
                      "type": "string",
                      "pattern": "^[a-z][A-Za-z0-9]{0,31}$"
                    },
                    "label": {
                      "type": "string",
                      "minLength": 1,
                      "maxLength": 60,
                      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                    },
                    "help": {
                      "type": "string",
                      "minLength": 1,
                      "maxLength": 120,
                      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                    },
                    "needs": {
                      "type": "string",
                      "pattern": "^[a-z][A-Za-z0-9]{0,31}$"
                    },
                    "default": {
                      "type": "array",
                      "maxItems": 0
                    },
                    "rule": {
                      "enum": [
                        "notes.write"
                      ]
                    }
                  }
                },
                {
                  "type": "object",
                  "additionalProperties": false,
                  "required": [
                    "part",
                    "key",
                    "label",
                    "default"
                  ],
                  "properties": {
                    "part": {
                      "const": "time-range"
                    },
                    "key": {
                      "type": "string",
                      "pattern": "^[a-z][A-Za-z0-9]{0,31}$"
                    },
                    "label": {
                      "type": "string",
                      "minLength": 1,
                      "maxLength": 60,
                      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                    },
                    "help": {
                      "type": "string",
                      "minLength": 1,
                      "maxLength": 120,
                      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                    },
                    "needs": {
                      "type": "string",
                      "pattern": "^[a-z][A-Za-z0-9]{0,31}$"
                    },
                    "default": {
                      "type": "array",
                      "minItems": 2,
                      "maxItems": 2,
                      "items": {
                        "type": "string",
                        "pattern": "^([01][0-9]|2[0-3]):[0-5][0-9]$"
                      },
                      "uniqueItems": true
                    }
                  }
                },
                {
                  "type": "object",
                  "additionalProperties": false,
                  "required": [
                    "part",
                    "key",
                    "label",
                    "default"
                  ],
                  "properties": {
                    "part": {
                      "const": "schedule"
                    },
                    "key": {
                      "type": "string",
                      "pattern": "^[a-z][A-Za-z0-9]{0,31}$"
                    },
                    "label": {
                      "type": "string",
                      "minLength": 1,
                      "maxLength": 60,
                      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                    },
                    "help": {
                      "type": "string",
                      "minLength": 1,
                      "maxLength": 120,
                      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                    },
                    "needs": {
                      "type": "string",
                      "pattern": "^[a-z][A-Za-z0-9]{0,31}$"
                    },
                    "default": {
                      "type": "object",
                      "additionalProperties": false,
                      "required": [
                        "days",
                        "at"
                      ],
                      "properties": {
                        "days": {
                          "type": "array",
                          "minItems": 0,
                          "maxItems": 7,
                          "items": {
                            "enum": [
                              "mon",
                              "tue",
                              "wed",
                              "thu",
                              "fri",
                              "sat",
                              "sun"
                            ]
                          },
                          "uniqueItems": true
                        },
                        "at": {
                          "type": "string",
                          "pattern": "^([01][0-9]|2[0-3]):[0-5][0-9]$"
                        }
                      }
                    }
                  }
                },
                {
                  "type": "object",
                  "additionalProperties": false,
                  "required": [
                    "part",
                    "key",
                    "label",
                    "default",
                    "columns"
                  ],
                  "properties": {
                    "part": {
                      "const": "table"
                    },
                    "key": {
                      "type": "string",
                      "pattern": "^[a-z][A-Za-z0-9]{0,31}$"
                    },
                    "label": {
                      "type": "string",
                      "minLength": 1,
                      "maxLength": 60,
                      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                    },
                    "help": {
                      "type": "string",
                      "minLength": 1,
                      "maxLength": 120,
                      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                    },
                    "needs": {
                      "type": "string",
                      "pattern": "^[a-z][A-Za-z0-9]{0,31}$"
                    },
                    "columns": {
                      "type": "array",
                      "minItems": 2,
                      "maxItems": 4,
                      "items": {
                        "type": "object",
                        "additionalProperties": false,
                        "required": [
                          "id",
                          "label"
                        ],
                        "properties": {
                          "id": {
                            "type": "string",
                            "pattern": "^[a-z0-9][a-z0-9-]{0,31}$"
                          },
                          "label": {
                            "type": "string",
                            "minLength": 1,
                            "maxLength": 40,
                            "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                          }
                        }
                      },
                      "uniqueItems": true
                    },
                    "default": {
                      "type": "array",
                      "minItems": 0,
                      "maxItems": 20,
                      "items": {
                        "type": "array",
                        "minItems": 2,
                        "maxItems": 4,
                        "items": {
                          "anyOf": [
                            {
                              "const": ""
                            },
                            {
                              "type": "string",
                              "minLength": 1,
                              "maxLength": 80,
                              "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                            }
                          ]
                        }
                      }
                    }
                  }
                },
                {
                  "type": "object",
                  "additionalProperties": false,
                  "required": [
                    "part",
                    "key",
                    "label",
                    "action",
                    "does"
                  ],
                  "properties": {
                    "part": {
                      "const": "status"
                    },
                    "key": {
                      "type": "string",
                      "pattern": "^[a-z][A-Za-z0-9]{0,31}$"
                    },
                    "label": {
                      "type": "string",
                      "minLength": 1,
                      "maxLength": 60,
                      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                    },
                    "help": {
                      "type": "string",
                      "minLength": 1,
                      "maxLength": 120,
                      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                    },
                    "needs": {
                      "type": "string",
                      "pattern": "^[a-z][A-Za-z0-9]{0,31}$"
                    },
                    "action": {
                      "type": "string",
                      "minLength": 1,
                      "maxLength": 24,
                      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                    },
                    "does": {
                      "enum": [
                        "index.rebuild"
                      ]
                    }
                  }
                },
                {
                  "type": "object",
                  "additionalProperties": false,
                  "required": [
                    "part",
                    "key",
                    "label",
                    "action",
                    "does"
                  ],
                  "properties": {
                    "part": {
                      "const": "button"
                    },
                    "key": {
                      "type": "string",
                      "pattern": "^[a-z][A-Za-z0-9]{0,31}$"
                    },
                    "label": {
                      "type": "string",
                      "minLength": 1,
                      "maxLength": 60,
                      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                    },
                    "help": {
                      "type": "string",
                      "minLength": 1,
                      "maxLength": 120,
                      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                    },
                    "needs": {
                      "type": "string",
                      "pattern": "^[a-z][A-Za-z0-9]{0,31}$"
                    },
                    "action": {
                      "type": "string",
                      "minLength": 1,
                      "maxLength": 24,
                      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                    },
                    "does": {
                      "enum": [
                        "notify.test"
                      ]
                    }
                  }
                },
                {
                  "type": "object",
                  "additionalProperties": false,
                  "required": [
                    "part",
                    "key",
                    "does",
                    "add",
                    "stop",
                    "empty"
                  ],
                  "properties": {
                    "part": {
                      "const": "job-list"
                    },
                    "key": {
                      "type": "string",
                      "pattern": "^[a-z][A-Za-z0-9]{0,31}$"
                    },
                    "label": {
                      "type": "string",
                      "minLength": 1,
                      "maxLength": 60,
                      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                    },
                    "help": {
                      "type": "string",
                      "minLength": 1,
                      "maxLength": 120,
                      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                    },
                    "does": {
                      "const": "watch.list"
                    },
                    "add": {
                      "type": "string",
                      "minLength": 1,
                      "maxLength": 28,
                      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                    },
                    "stop": {
                      "type": "string",
                      "minLength": 1,
                      "maxLength": 12,
                      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                    },
                    "empty": {
                      "type": "string",
                      "minLength": 1,
                      "maxLength": 80,
                      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                    }
                  }
                },
                {
                  "type": "object",
                  "additionalProperties": false,
                  "required": [
                    "part",
                    "key",
                    "label"
                  ],
                  "properties": {
                    "part": {
                      "const": "info"
                    },
                    "key": {
                      "type": "string",
                      "pattern": "^[a-z][A-Za-z0-9]{0,31}$"
                    },
                    "label": {
                      "type": "string",
                      "minLength": 1,
                      "maxLength": 60,
                      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                    },
                    "help": {
                      "type": "string",
                      "minLength": 1,
                      "maxLength": 120,
                      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                    },
                    "needs": {
                      "type": "string",
                      "pattern": "^[a-z][A-Za-z0-9]{0,31}$"
                    }
                  }
                },
                {
                  "type": "object",
                  "additionalProperties": false,
                  "required": [
                    "part",
                    "key",
                    "label",
                    "from"
                  ],
                  "properties": {
                    "part": {
                      "const": "picture"
                    },
                    "key": {
                      "type": "string",
                      "pattern": "^[a-z][A-Za-z0-9]{0,31}$"
                    },
                    "label": {
                      "type": "string",
                      "minLength": 1,
                      "maxLength": 60,
                      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                    },
                    "help": {
                      "type": "string",
                      "minLength": 1,
                      "maxLength": 120,
                      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                    },
                    "needs": {
                      "type": "string",
                      "pattern": "^[a-z][A-Za-z0-9]{0,31}$"
                    },
                    "from": {
                      "const": "last-file"
                    }
                  }
                },
                {
                  "description": "A part this version lacks: drawn as a note in its place, a warning; refused by the check when it carries a rule. Its other fields are not judged.",
                  "type": "object",
                  "required": [
                    "part",
                    "key",
                    "label"
                  ],
                  "properties": {
                    "part": {
                      "type": "string",
                      "pattern": "^(?!(switch|choice|menu|slider|number|path-list|folder|text|text-list|note-list|time-range|schedule|table|status|button|job-list|info|picture)$)[a-z][a-z-]{0,31}$"
                    },
                    "key": {
                      "type": "string",
                      "pattern": "^[a-z][A-Za-z0-9]{0,31}$"
                    },
                    "label": {
                      "type": "string",
                      "minLength": 1,
                      "maxLength": 60,
                      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
                    }
                  }
                }
              ]
            }
          }
        }
      }
    }
  }
}'''
