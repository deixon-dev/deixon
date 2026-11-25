"""The bot driver channel: signed requirements-provider inputs.

In bot teams (a driver bot providing requirements, dev bots building) the
"agent MUST NOT" conventions do not hold — the dev bot can write any file
the driver writes. Driver inputs therefore arrive in a signed envelope
(``driver.json``) the engine verifies against a configured public key:

- the private key lives with the driver, host-side, never in the workspace;
- the public key is configured via ``DEIXON_DRIVER_PUBKEY`` (hex) or
  ``.deixon/driver.pub`` — safe to expose, and the dev bot reading it
  gains nothing;
- every applied driver input records its key id, so the audit trail shows
  who decided.

Anti-forgery holds only when the MCP server is orchestrator-hosted (its
environment outside the dev agent's control): an agent-spawned server can
be pointed at the agent's own key. With an agent-spawned server the
signatures still give tamper-evidence (key ids in every record), never
proof. Unsigned runs (no envelope) keep today's human paths unchanged.
"""

from ..errors import Refusal


class DriverRefused(Refusal):
    """A driver input was refused: bad signature, key mismatch, schema error, or conflict."""
