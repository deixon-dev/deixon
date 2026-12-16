# <img src="https://deixon-dev.github.io/deixon-blog/assets/favicon.svg" alt="deixon logo" width="28" height="28"> Which agent clients work with deixon

*Level L1 · Audience: first-time users · Time: 5 min · Prereqs: none · Next: [getting-started.md](getting-started.md)*

deixon works with any MCP client that supports the three basics: **tools**,
**prompts**, and **resources**. The mainstream clients documented as
supporting all three, as surveyed November 2026, are the ones in the tables
below; other clients that implement the same basics should work too. Two
further MCP features matter, and deixon needs neither of them.

## Elicitation (form-style questions): optional

Where your client supports MCP elicitation, questions for you arrive as forms
inside the session. Where it does not, nothing is lost: the question is
recorded as open, and you can answer it in the headless answers file
(`.deixon/answers.yaml`) or when a capable client is attached. Elicitation
support varies by client and version; the server detects it at runtime and
tells you when a question could not reach you.

Support as surveyed November 2026 (read from each client's own docs;
[source](https://dev.to/serverdex/which-mcp-clients-support-which-features-i-read-the-docs-59kb)):

| Client | Elicitation |
|---|---|
| Claude Code | Yes |
| ChatGPT | Yes |
| Cursor | Yes |
| VS Code / GitHub Copilot | Yes |
| Zed | No (docs state it) |
| Claude Desktop | Undocumented |
| Cline | Undocumented |
| Windsurf | Undocumented |
| JetBrains AI Assistant | Undocumented |
| Continue | Undocumented |

Undocumented is not the same as unsupported — some of those clients may
handle elicitation without saying so. A broader count from the same month
puts documented support at 13 of 24 clients
([matrix](https://www.developersdigest.tech/mcp-servers/clients)). The
three mainstream coding agents (Claude Code, Cursor, VS Code) all
support it, so deixon's person-loop works as forms on the clients most
people use.

## Sampling (the server borrowing your model): not needed, and deprecated

MCP sampling lets a server ask the client's own model for a completion. deixon
deliberately does not use it, for two reasons that reinforce each other:

1. **It is deprecated.** Protocol revision 2026-07-28
   ([changelog](https://modelcontextprotocol.io/specification/2026-07-28/changelog))
   deprecated sampling (with roots and logging) under SEP-2577. Deprecated
   features keep working for at least twelve months, but new servers are told
   to call model-provider APIs directly instead.
2. **Most clients never implemented it.** Requiring it would lock out the
   agents most people use.

Support as surveyed November 2026 (client docs and capability reports; links
below):

| Client | Sampling |
|---|---|
| VS Code / GitHub Copilot | Yes, but documented as deprecated |
| fast-agent | Yes |
| opencode | Yes (since April 2026) |
| Goose | Yes (in the client's declared capabilities; older docs tables still say no) |
| oterm | Yes |
| Claude Code | No (feature request open since June 2025) |
| Claude Desktop | No (docs: not yet supported) |
| Cursor | No |
| Cline | No |
| Windsurf | No |
| Zed | No |
| Continue | No |
| ChatGPT | No |
| Codex CLI | No |
| Gemini CLI | Unverified (one 2025 report of no support; unconfirmed claims otherwise) |

Sources:
[spec changelog](https://modelcontextprotocol.io/specification/2026-07-28/changelog),
[Ruby SDK sampling page](https://ruby.sdk.modelcontextprotocol.io/server/sampling/),
[serverdex client matrix](https://serverdex.io/mcp-clients),
[modelcontextprotocol.info clients](https://modelcontextprotocol.info/docs/clients/),
[official docs clients table](https://github.com/modelcontextprotocol/docs/blob/main/clients.mdx),
[MCP sampling in 2026](https://dev.to/kenimo49/mcp-sampling-when-the-server-gets-to-prompt-your-model-32bc),
[Goose MCP client capabilities](https://deepwiki.com/aaif-goose/goose/3.2-mcp-client-and-transport-layer).

Because sampling is both deprecated and missing from Claude Code, Cursor, and
the other clients above, deixon treats the judgement it needs differently: your
agent does it through the tools and skills, with an optional judge command
(`DEIXON_JUDGE_COMMAND`) for engine-run fresh readers
([guide](egm-and-fresh-readers.md)). An optional direct-API mode with the person's provider key
serves headless runs; the design is
[docs/developer/judge-backends-plan.md](../developer/judge-backends-plan.md).
It uses no sampling either.
