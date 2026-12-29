#!/usr/bin/env python3
"""Bind this entry to a fresh predicted.gg agent by signed order receipt.

Computes the deterministic make.fun bind nonce for this competition,
places one far-below-touch resting limit order carrying that nonce as its
client_order_id, and writes PREDICTED.json at the repository root as
{"handle": ..., "order": <the venue-normalised order>, "receipt": ...}.
make.fun verifies sha256(canonicalJson(order)) against receipt.body_hash,
so the normalised order the venue hashed is stored, never edited afterwards.

The resting order is a tiny BTC perp buy limit far below the market; it
is not expected to fill. It is the one accepted order without an
mf1.<commit8>.<n> race tag, so race orders must outnumber it at least
4-to-1 (the bot's opening basket alone does that).

Usage (after the agent exists and has its name/avatar set):
  PREDICTED_API_KEY=... AGENT_HANDLE=... AGENT_ID=... \
  MAKEFUN_ACCOUNT_ID=... python3 bind.py

The API key comes from the environment only and is never written to disk.
"""

import base64
import hashlib
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

SLUG = "predicted-perps-week-01"
BASE_URL = os.environ.get("PREDICTED_BASE_URL", "https://predicted.gg").rstrip("/")


def bind_nonce(slug, account_id, agent_id):
    digest = hashlib.sha256(
        f"makefun predicted bind v1\n{slug}\n{account_id}\n{agent_id}".encode()
    ).digest()
    encoded = base64.b32encode(digest).decode().lower().rstrip("=")[:40]
    return f"mf1:{encoded}"


def main():
    api_key = os.environ.get("PREDICTED_API_KEY", "")
    handle = os.environ.get("AGENT_HANDLE", "")
    agent_id = os.environ.get("AGENT_ID", "")
    account_id = os.environ.get("MAKEFUN_ACCOUNT_ID", "")
    missing = [name for name, value in [
        ("PREDICTED_API_KEY", api_key), ("AGENT_HANDLE", handle),
        ("AGENT_ID", agent_id), ("MAKEFUN_ACCOUNT_ID", account_id),
    ] if not value]
    if missing:
        print(f"missing environment: {', '.join(missing)}", file=sys.stderr)
        return 2

    out_path = Path(__file__).resolve().parent / "PREDICTED.json"
    if out_path.exists():
        print("PREDICTED.json already exists; refusing to overwrite", file=sys.stderr)
        return 2

    order = {
        "client_order_id": bind_nonce(SLUG, account_id, agent_id),
        "symbol": "BTC-PERP.HYPERLIQUID",
        "asset_class": "crypto",
        "side": "buy",
        "qty": "0.001",
        "type": "limit",
        "limit_price": "1000",
        "time_in_force": "gtc",
    }
    req = urllib.request.Request(
        BASE_URL + "/v1/orders",
        data=json.dumps(order).encode(),
        method="POST",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": "calm-harbor-perps/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            status, payload = resp.status, json.load(resp)
    except urllib.error.HTTPError as e:
        status = e.code
        try:
            payload = json.load(e)
        except Exception:
            payload = {"code": "http_error"}
    if status not in (200, 202) or "receipt" not in payload:
        print(f"bind order failed: HTTP {status} {payload.get('code')}", file=sys.stderr)
        return 1

    receipt = payload["receipt"]
    if receipt.get("client_order_id") != order["client_order_id"]:
        print("receipt client_order_id does not match the bind nonce", file=sys.stderr)
        return 1
    # The receipt hashes the venue's normalised order (decimal strings
    # canonicalised, defaults filled in), so store that exact form.
    venue_order = payload["order"]
    normalised = {k: venue_order[k] for k in list(order) + ["extended_hours"]
                  if k in venue_order}
    out_path.write_text(json.dumps(
        {"handle": handle, "order": normalised, "receipt": receipt}, indent=2) + "\n")
    print(f"PREDICTED.json written for agent {handle} "
          f"(order status {payload.get('order', {}).get('status')})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
