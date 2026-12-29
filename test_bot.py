#!/usr/bin/env python3
"""Offline checks for Calm Harbor Perps (no network, no orders)."""

import math
from datetime import datetime, timezone

import bind
import bot


def series(start, drift, wiggle, n=200):
    return [start * math.exp(drift * i) * (1 + wiggle * math.sin(i / 5))
            for i in range(n)]


def main():
    up = series(50000, 0.001, 0.002)
    down = series(50000, -0.001, 0.002)
    flat = series(50000, 0.0, 0.001)
    assert bot.coin_score(up) > 0.3, bot.coin_score(up)
    assert bot.coin_score(down) < -0.3, bot.coin_score(down)
    assert abs(bot.coin_score(flat)) < 0.6

    now = datetime(2026, 12, 30, tzinfo=timezone.utc)
    closes = {s: up for s in bot.COINS}
    weights = bot.target_weights(closes, now)
    gross = sum(abs(w) for w in weights.values())
    assert gross <= bot.MAX_GROSS_WEIGHT + 1e-9, gross
    assert all(abs(w) <= bot.MAX_WEIGHT_PER_COIN + 1e-9 for w in weights.values())

    late = datetime(2027, 1, 2, 13, 0, tzinfo=timezone.utc)
    late_gross = sum(abs(w) for w in bot.target_weights(closes, late).values())
    assert late_gross <= bot.MAX_GROSS_WEIGHT / 2 + 1e-9, late_gross

    nonce = bind.bind_nonce("predicted-perps-week-01", "acct", "agent")
    assert nonce.startswith("mf1:") and len(nonce) == 44, nonce
    assert nonce == bind.bind_nonce("predicted-perps-week-01", "acct", "agent")
    assert nonce != bind.bind_nonce("predicted-forex-week-01", "acct", "agent")

    assert bot.split_key(datetime(2027, 1, 2, 23, 0, tzinfo=timezone.utc)) == "2027-01-02"
    print("all offline checks passed")


if __name__ == "__main__":
    main()
