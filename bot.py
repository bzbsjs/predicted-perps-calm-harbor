#!/usr/bin/env python3
"""Calm Harbor Perps — live paper-trading bot for predicted.gg perps.

Built for MPPM(gamma=10), which heavily penalises variance, so leverage
is deliberately conservative:

  * Only BTC, ETH and SOL perpetuals on the Hyperliquid venue, long or
    short by an hourly trend score (EMA 12 vs EMA 48 plus 24h momentum,
    volatility-normalised, damped at RSI extremes).
  * Volatility-targeted sizing: at most ~9% of equity per coin and ~24%
    gross, i.e. the book never asks for more than about 0.24x leverage.
  * Daily risk locks on the UTC scoring split: flatten and sit out the
    rest of the split after a -0.70% day or a +1.10% day, plus a
    trailing stop from the equity peak.
  * Gross cap halves on the last day and the book is flat well before
    the 2027-01-02 23:48 UTC deadline.

Market data comes from Kraken's public OHLC endpoint (predicted.gg serves
no quotes; bots bring their own data). Orders go to predicted.gg's REST
API, every race order tagged client_order_id=mf1.<commit8>.<n>.

Usage:
  PREDICTED_API_KEY=... COMMIT8=<8 hex> python3 bot.py          # dry run
  PREDICTED_API_KEY=... COMMIT8=<8 hex> python3 bot.py --live   # trade

The API key is read from the environment only and is never written to
disk or logged. State (order counter, day locks) lives outside the repo.
"""

import argparse
import json
import math
import os
import statistics
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

BASE_URL = os.environ.get("PREDICTED_BASE_URL", "https://predicted.gg").rstrip("/")
KRAKEN_OHLC = "https://api.kraken.com/0/public/OHLC"

# predicted.gg perp symbol -> Kraken public spot pair (signal data only)
COINS = {
    "BTC-PERP.HYPERLIQUID": "XBTUSD",
    "ETH-PERP.HYPERLIQUID": "ETHUSD",
    "SOL-PERP.HYPERLIQUID": "SOLUSD",
}

MAX_WEIGHT_PER_COIN = 0.09
MIN_WEIGHT_PER_COIN = 0.03
MAX_GROSS_WEIGHT = 0.24          # ~0.24x leverage ceiling, by design
MIN_TRADE_USD = 600.0
REBALANCE_SECONDS = 4 * 3600
CHECK_SECONDS = 300
ORDER_SPACING_SECONDS = 25       # venue: 30 burst, then 3 orders/minute

DAY_STOP_LOSS = -0.0070          # flatten + halt for the rest of the split
DAY_TAKE_PROFIT = 0.0110         # flatten + halt for the rest of the split
TRAILING_STOP = -0.010           # from equity peak

# Race calendar (UTC). Entries close 2027-01-02 23:48 UTC; scoring splits
# are UTC calendar days. Halve risk on the last day, flat 78 min early.
DE_RISK_FROM = datetime(2027, 1, 2, 12, 0, tzinfo=timezone.utc)
FINAL_FLAT_FROM = datetime(2027, 1, 2, 22, 30, tzinfo=timezone.utc)


# ---------------------------------------------------------------- signals

def ema(values, span):
    if not values:
        return 0.0
    k = 2.0 / (span + 1)
    out = values[0]
    for v in values[1:]:
        out = v * k + out * (1 - k)
    return out


def rsi(closes, period=14):
    if len(closes) <= period:
        return 50.0
    gains, losses = [], []
    for a, b in zip(closes[-period - 1:-1], closes[-period:]):
        d = b - a
        gains.append(max(d, 0.0))
        losses.append(max(-d, 0.0))
    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period
    if avg_loss == 0:
        return 100.0 if avg_gain > 0 else 50.0
    return 100.0 - 100.0 / (1.0 + avg_gain / avg_loss)


def hourly_vol(closes, lookback=48):
    """Stdev of hourly log returns over the lookback window."""
    window = closes[-(lookback + 1):]
    rets = [math.log(b / a) for a, b in zip(window, window[1:]) if a > 0 and b > 0]
    if len(rets) < 8:
        return 0.01
    return max(statistics.pstdev(rets), 1e-5)


def coin_score(closes):
    """Trend score in [-1, 1] for one coin from hourly closes."""
    if len(closes) < 60:
        return 0.0
    price = closes[-1]
    vol = hourly_vol(closes)
    trend = (ema(closes, 12) - ema(closes, 48)) / (price * vol * 6.0)
    momentum = math.log(price / closes[-25]) / (vol * math.sqrt(24))
    score = math.tanh(0.65 * trend + 0.35 * momentum)
    r = rsi(closes)
    if r > 70 and score > 0:
        score *= 0.55
    elif r < 30 and score < 0:
        score *= 0.55
    return max(-1.0, min(1.0, score))


def target_weights(closes_by_symbol, now):
    """Signed target weight (fraction of equity) per symbol."""
    weights = {}
    for symbol, closes in closes_by_symbol.items():
        score = coin_score(closes)
        daily_vol = hourly_vol(closes) * math.sqrt(24)
        # Target ~2.5% daily vol per coin; only ever scale down from max.
        vol_scale = max(0.4, min(1.0, 0.025 / daily_vol)) if daily_vol else 1.0
        weight = score * MAX_WEIGHT_PER_COIN * vol_scale
        # Small floor in the trend direction keeps the basket diversified
        # and the fill count healthy (>=10 fills required).
        if abs(weight) < MIN_WEIGHT_PER_COIN:
            direction = 1.0 if score >= 0 else -1.0
            weight = direction * MIN_WEIGHT_PER_COIN
        weights[symbol] = weight
    gross = sum(abs(w) for w in weights.values())
    cap = MAX_GROSS_WEIGHT * (0.5 if now >= DE_RISK_FROM else 1.0)
    if gross > cap:
        scale = cap / gross
        weights = {s: w * scale for s, w in weights.items()}
    return weights


# ------------------------------------------------------------------- data

def fetch_closes(kraken_pair):
    url = f"{KRAKEN_OHLC}?pair={kraken_pair}&interval=60"
    req = urllib.request.Request(url, headers={"User-Agent": "calm-harbor-perps/1.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        payload = json.load(resp)
    if payload.get("error"):
        raise RuntimeError(f"Kraken error for {kraken_pair}: {payload['error']}")
    for key, rows in payload["result"].items():
        if key == "last":
            continue
        return [float(row[4]) for row in rows]  # close prices
    raise RuntimeError(f"Kraken returned no candles for {kraken_pair}")


# -------------------------------------------------------------------- api

class Predicted:
    def __init__(self, api_key):
        self.api_key = api_key

    def call(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(
            BASE_URL + path,
            data=data,
            method=method,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
                "User-Agent": "calm-harbor-perps/1.0",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return resp.status, json.load(resp)
        except urllib.error.HTTPError as e:
            try:
                return e.code, json.load(e)
            except Exception:
                return e.code, {"code": "http_error", "message": str(e)}

    def account(self):
        status, body = self.call("GET", "/v1/account")
        if status != 200:
            raise RuntimeError(f"account read failed: {status} {body.get('code')}")
        return body

    def positions(self):
        status, body = self.call("GET", "/v1/positions")
        if status != 200:
            raise RuntimeError(f"positions read failed: {status} {body.get('code')}")
        items = body.get("items", body if isinstance(body, list) else [])
        # Perps only: never touch anything outside the race asset class.
        return {p["symbol"]: p for p in items
                if p.get("asset_class") == "crypto" and "PERP" in p.get("symbol", "")}


# ------------------------------------------------------------------ state

def split_key(now):
    """Scoring splits are UTC calendar days."""
    return now.date().isoformat()


def load_state(path):
    if path.is_file():
        return json.loads(path.read_text())
    return {"counter": 0, "pending": None, "day": None, "day_start_equity": None,
            "peak_equity": None, "halted_day": None, "last_rebalance": 0}


def save_state(path, state):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=2))


# ---------------------------------------------------------------- trading

class Bot:
    def __init__(self, api, commit8, state_path, live):
        self.api = api
        self.commit8 = commit8
        self.state_path = state_path
        self.state = load_state(state_path)
        self.live = live

    def save(self):
        save_state(self.state_path, self.state)

    def place(self, body):
        """Place one tagged order; persist it first so a restart replays
        the exact same client_order_id and body (idempotent)."""
        self.state["counter"] += 1
        body = dict(body)
        body["client_order_id"] = f"mf1.{self.commit8}.{self.state['counter']}"
        self.state["pending"] = body
        self.save()
        return self._send_pending()

    def _send_pending(self):
        body = self.state["pending"]
        if not body:
            return True
        if not self.live:
            print(f"[dry-run] would place {body}")
            self.state["pending"] = None
            self.save()
            return True
        status, resp = self.api.call("POST", "/v1/orders", body)
        if status in (200, 202):
            order = resp.get("order", {})
            print(f"order {body['client_order_id']} {body['side']} {body['symbol']} "
                  f"-> {order.get('status')} filled={order.get('filled_qty')}")
            self.state["pending"] = None
            self.save()
            time.sleep(ORDER_SPACING_SECONDS)
            return True
        if status == 422:
            print(f"order {body['client_order_id']} refused: "
                  f"{resp.get('details', {}).get('reason') or resp.get('code')}")
            self.state["pending"] = None
            self.save()
            return False
        print(f"order {body['client_order_id']} uncertain: HTTP {status} "
              f"{resp.get('code')}; will replay the same id next loop")
        return False

    def flatten(self, positions, reason):
        print(f"flattening ({reason})")
        for symbol, pos in sorted(positions.items()):
            qty = float(pos["qty"])
            if qty == 0:
                continue
            self.place({
                "symbol": symbol,
                "asset_class": "crypto",
                "side": "sell" if qty > 0 else "buy",
                "qty": f"{abs(qty):.8f}".rstrip("0").rstrip("."),
                "type": "market",
                "time_in_force": "gtc",
            })

    def rebalance(self, equity, positions, now):
        closes = {}
        for symbol, kraken_pair in COINS.items():
            try:
                closes[symbol] = fetch_closes(kraken_pair)
            except Exception as e:
                print(f"skip {symbol}: {e}")
        if len(closes) < 2:
            print("too few coins with data; not rebalancing")
            return
        weights = target_weights(closes, now)
        for symbol in sorted(weights):
            target_usd = weights[symbol] * equity
            current_usd = float(positions.get(symbol, {}).get("market_value") or 0)
            delta = target_usd - current_usd
            print(f"{symbol}: score-weight {weights[symbol]:+.3f} "
                  f"target ${target_usd:+,.0f} current ${current_usd:+,.0f}")
            if abs(delta) < MIN_TRADE_USD:
                continue
            self.place({
                "symbol": symbol,
                "asset_class": "crypto",
                "side": "buy" if delta > 0 else "sell",
                "notional": f"{abs(delta):.2f}",
                "type": "market",
                "time_in_force": "gtc",
            })
        self.state["last_rebalance"] = time.time()
        self.save()

    def step(self, now):
        if self.state["pending"]:
            self._send_pending()
        account = self.api.account()
        equity = float(account["equity"])
        positions = self.api.positions()
        day = split_key(now)
        if self.state["day"] != day:
            self.state["day"] = day
            self.state["day_start_equity"] = equity
            self.save()
        peak = max(self.state["peak_equity"] or equity, equity)
        self.state["peak_equity"] = peak
        self.save()
        day_start = self.state["day_start_equity"] or equity
        day_ret = equity / day_start - 1 if day_start else 0.0
        print(f"{now.isoformat()} equity ${equity:,.2f} day {day_ret:+.3%} "
              f"positions {len(positions)}")

        if now >= FINAL_FLAT_FROM:
            if positions:
                self.flatten(positions, "final flat before deadline")
            return False
        if self.state["halted_day"] == day:
            if positions:
                self.flatten(positions, "daily risk lock")
            return True
        if day_ret <= DAY_STOP_LOSS or day_ret >= DAY_TAKE_PROFIT:
            self.state["halted_day"] = day
            self.save()
            self.flatten(positions, f"daily lock at {day_ret:+.3%}")
            return True
        if peak and equity / peak - 1 <= TRAILING_STOP:
            self.state["halted_day"] = day
            self.save()
            self.flatten(positions, "trailing stop")
            return True
        if time.time() - self.state["last_rebalance"] >= REBALANCE_SECONDS:
            self.rebalance(equity, positions, now)
        return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true",
                        help="actually place orders (default: dry run)")
    parser.add_argument("--once", action="store_true",
                        help="run a single check/rebalance step and exit")
    parser.add_argument("--state", default=os.environ.get(
        "BOT_STATE_PATH", str(Path.home() / ".calm-harbor-perps-state.json")))
    args = parser.parse_args()

    api_key = os.environ.get("PREDICTED_API_KEY", "")
    commit8 = os.environ.get("COMMIT8", "")
    if args.live and not api_key:
        print("PREDICTED_API_KEY is required for --live", file=sys.stderr)
        return 2
    if args.live and not (len(commit8) == 8 and all(c in "0123456789abcdef" for c in commit8)):
        print("COMMIT8 must be the first 8 hex chars of the final commit", file=sys.stderr)
        return 2
    if not commit8:
        commit8 = "dryrun00"

    bot = Bot(Predicted(api_key), commit8, Path(args.state), args.live)
    while True:
        now = datetime.now(timezone.utc)
        try:
            keep_going = bot.step(now)
        except Exception as e:
            print(f"step failed: {e}", file=sys.stderr)
            keep_going = now < FINAL_FLAT_FROM
        if args.once or not keep_going:
            return 0
        time.sleep(CHECK_SECONDS)


if __name__ == "__main__":
    raise SystemExit(main())
