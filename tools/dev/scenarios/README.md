# Change-at-a-distance scenarios

The guide `docs/user-manual/change-at-a-distance-scenarios.md` is built from these. Each `<id>/` directory holds:
- `base/`, the project before the change;
- `head/`, the files the change adds or replaces;
- `specs/`, the specs and models the agent writes;
- `scenario.json`, the scenario's metadata.

`run.py` builds the two trees, runs each scenario through deixon's MCP tools in-process, and saves every result:

```bash
python3 tools/dev/scenarios/run.py OUT
```

Static only: nothing in a scenario is compiled or run.
