"""Tests that write a weaker first-look setting as the person's choice.

A first_look value that reads less than the default counts only with the person's elicitation record
(survey/policy.py ``weaker``/``backed``). ``person_chose`` stands in for their yes through ``set_scan_policy``: it
adds a record for every weaker value the file holds.
"""
import yaml

from deixon_engine.layout import state_path
from deixon_engine.survey.policy import weaker

PERSON = {"action": "accept", "request_id": "test-person", "client": "test"}


def person_chose(root) -> None:
    p = state_path(root, "policy.yaml")
    data = yaml.safe_load(p.read_text()) or {}
    fl = data.get("first_look") or {}
    recs = dict(fl.get("decided_by") or {})
    for k, v in fl.items():
        if k != "decided_by" and weaker(k, v):
            recs[k] = {**PERSON, "value": v}
    if recs:
        fl["decided_by"] = recs
        data["first_look"] = fl
        p.write_text(yaml.safe_dump(data, sort_keys=False))
