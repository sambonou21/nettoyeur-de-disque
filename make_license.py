#!/usr/bin/env python3
"""Generate a signed Nettoyeur de Disque Pro licence key.

Usage:
    python make_license.py client@example.com [--name "Client"] [--plan pro] [--exp 2027-12-31|never]
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import date

from license import build_key, status


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("email")
    parser.add_argument("--name", default="")
    parser.add_argument("--exp", default="never", help="YYYY-MM-DD or 'never'")
    args = parser.parse_args()

    payload = {
        "email": args.email,
        "name": args.name,
        "plan": "pro",
        "issued": date.today().isoformat(),
        "exp": args.exp,
    }
    private_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "license_private.pem")
    if not os.path.isfile(private_path):
        print("license_private.pem introuvable — impossible de signer.", file=sys.stderr)
        return 1
    key = build_key(private_path, payload)
    ok, msg = status(key)
    print(key)
    print(f"# {msg}", file=sys.stderr)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
