#!/usr/bin/env python3
"""Read Cloudflare's D1 list response and print a safe staging database UUID."""
import json
import sys

from scripts.deploy.safety_guards import select_d1_database_id

try:
    payload = json.load(sys.stdin)
    database_id = select_d1_database_id(payload)
except (ValueError, json.JSONDecodeError) as exc:
    print(f"D1 inventory rejected: {exc}", file=sys.stderr)
    raise SystemExit(1)

print(database_id or "")
