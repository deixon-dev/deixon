"""Driver key tooling (runs host-side, with the driver — never in the workspace; a
GOVERNANCE Rule 11 carve-out: the private key must never enter the workspace).

``python -m deixon_engine.driver keygen --out DIR [--key-id ID]``
    write driver.key (0600) + driver.pub; the .pub goes to .deixon/.
``python -m deixon_engine.driver sign --key driver.key --payload payload.json --out driver.json``
    validate the payload, sign it, write the envelope.
``python -m deixon_engine.driver verify --pub driver.pub --envelope driver.json``
    check the envelope against the public key.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    from .envelope import canonical, validate_payload
    from .keys import verify_bytes, write_keypair
    ap = argparse.ArgumentParser(prog="deixon-driver")
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("keygen")
    g.add_argument("--out", required=True)
    g.add_argument("--key-id", default=None)
    s = sub.add_parser("sign")
    s.add_argument("--key", required=True)
    s.add_argument("--payload", required=True)
    s.add_argument("--out", required=True)
    v = sub.add_parser("verify")
    v.add_argument("--pub", required=True)
    v.add_argument("--envelope", required=True)
    args = ap.parse_args(argv)
    if args.cmd == "keygen":
        out = write_keypair(args.out, args.key_id)
        print(json.dumps(out))
        return 0
    if args.cmd == "sign":
        try:
            key = json.loads(Path(args.key).read_text())
            payload = validate_payload(json.loads(Path(args.payload).read_text()))
        except (ValueError, KeyError) as exc:
            print(f"bad input: {exc}", file=sys.stderr)
            return 2
        from .keys import sign_bytes
        try:
            sig = sign_bytes(key["private_key"], canonical(payload))
        except (KeyError, ValueError) as exc:
            print(f"cannot sign: {exc}", file=sys.stderr)
            return 2
        Path(args.out).write_text(json.dumps(
            {"payload": payload, "signature": sig, "key_id": key["key_id"]}, indent=2))
        return 0
    try:
        pub = json.loads(Path(args.pub).read_text())
        env = json.loads(Path(args.envelope).read_text())
    except (ValueError, KeyError) as exc:
        print(f"bad input: {exc}", file=sys.stderr)
        return 2
    try:
        payload = validate_payload(env["payload"])
    except Exception as exc:
        print(f"invalid payload: {exc}", file=sys.stderr)
        return 1
    ok = env.get("key_id") == pub.get("key_id") and verify_bytes(
        pub.get("public_key", ""), canonical(payload), env.get("signature", ""))
    print("valid" if ok else "INVALID")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
