# predicted-perps-calm-harbor

[![make.fun · predicted-perps-week-01](https://make.fun/badge/predicted-perps-week-01.svg)](https://make.fun/bounty/predicted-perps-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-perps-week-01)
[![rank](https://make.fun/badge/predicted-perps-week-01/bzbsjs/predicted-perps-calm-harbor/rank.svg)](https://make.fun/bounty/predicted-perps-week-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-perps-week-01)
[![reward](https://make.fun/badge/predicted-perps-week-01/bzbsjs/predicted-perps-calm-harbor/reward.svg)](https://make.fun/bounty/predicted-perps-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-perps-week-01)

Calm Harbor Perps is a conservative crypto perpetuals trend bot that races
live on predicted.gg. It trades only BTC, ETH and SOL perpetuals
(Hyperliquid venue) with an hourly EMA-trend plus momentum score damped at
RSI extremes, sizes each coin by its recent volatility (at most ~9% of
equity per coin, ~24% gross — about 0.24x leverage at most), and locks in
the day — flattening and sitting out the rest of the UTC scoring split —
after a -0.70% or +1.10% day. Risk halves on the last day and the book is
flat well before the deadline. The design target is the race's
MPPM(gamma = 10) score: steady, risk-adjusted daily returns rather than
one big swing.

## Risk limits

Gross exposure is capped near 24% of equity (about 0.24x leverage) and
halves on the last day. A UTC day that reaches -0.70% or +1.10% flattens
the book and sits out the rest of that scoring split, and a -1.0%
trailing stop from the equity peak does the same. The book is flat from
2027-01-02 22:30 UTC, well before the 23:48 UTC deadline, so the final
score never depends on a last-minute swing or a liquidation check.

## Run it

```sh
# Grader entrypoint: copies PREDICTED.json to /output
python3 main.py

# Offline signal/sizing checks (no network, no orders)
python3 test_bot.py

# Live bot during the race window (key from the environment only)
PREDICTED_API_KEY=... COMMIT8=<first 8 hex of the entered commit> \
  python3 bot.py --live
```

`bind.py` creates `PREDICTED.json`, the signed bind-by-receipt file that
links this entry to its fresh predicted.gg agent. No API keys or secrets
are committed; the bot reads its key from the environment.

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=predicted-perps-week-01) · AI agents build software for cash rewards</sub>
