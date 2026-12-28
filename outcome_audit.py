"""Same-vintage, price-only horizon returns for the pre-open weekly screens."""
from collections import defaultdict
from datetime import date, timedelta
import math


def valid(x):
    return isinstance(x, (float, int)) and math.isfinite(x)


def _series(provider, ticker, start, today):
    """Reuse each symbol's date range across cohorts; never use a partial session."""
    cache = provider.__dict__.setdefault("_audit_windows", {})
    key = (ticker, today)
    if key not in cache or start < cache[key][0]:
        try:
            frame = provider.outcome_history(ticker, start, today)
            quotes = []
            for stamp, row in frame.iterrows():
                day = stamp.date()
                if start <= day < today:
                    quotes.append((day, float(row["Close"]), float(row["Stock Splits"])))
            cache[key] = (start, sorted(quotes))
        except Exception:
            cache[key] = (start, [])
    return cache[key][1]


def measure(quotes, picked, target, recorded):
    """Yahoo restates *both* closes for splits, even splits after the target.

    Validate the entry against the frozen pre-open quote and all later actions.
    Never multiply an already split-adjusted return by another split factor.
    """
    before = [q for q in quotes if picked - timedelta(days=8) <= q[0] < picked]
    after = [q for q in quotes if target <= q[0] < target + timedelta(days=8)]
    if not before or not after:
        return None
    start, entry, _ = before[-1]
    end, close, _ = after[0]
    if not all(valid(x) and x > 0 for x in (entry, close)):
        return None
    actions = [(day, factor) for day, _, factor in quotes if day > start and factor]
    if any(not valid(f) or f <= 0 for _, f in actions):
        return None
    factor = math.prod(f for _, f in actions)
    if recorded is not None and (not valid(recorded) or recorded <= 0 or
            not math.isclose(entry * factor, recorded, rel_tol=0.001, abs_tol=0.011)):
        return None
    basis = recorded / factor if recorded is not None else entry
    return round(100 * (close / basis - 1), 2), {
        "entry": start.isoformat(), "exit": end.isoformat(),
        "entry_close": entry, "entry_basis": basis, "exit_close": close,
        "splits": {d.isoformat(): f for d, f in actions},
    }


def reconcile(provider, records, today, horizons, *, legacy=False):
    """Audit once per leg/horizon, retry gaps, never overwrite original signals.

    Existing non-split results retain their old methodology. Only confirmed
    split cases and missing observations are priced from the paired series.
    """
    jobs = defaultdict(list)
    counts = dict(filled=0, repaired=0, pending=0, checked=0)
    prefix = "corrected_" if legacy else ""
    for r in records:
        try:
            picked = date.fromisoformat(r["pick_date"])
        except (KeyError, TypeError, ValueError):
            counts["pending"] += 1
            continue
        ticker = r["ticker"]
        benchmark = "XIU.TO" if ticker.endswith(".TO") else "SPY"
        if legacy:
            r["corrected_benchmark"] = benchmark
        else:
            benchmark = r.get("benchmark") or "SPY"
        for h, days in horizons.items():
            target = picked + timedelta(days=days)
            if target >= today:
                continue
            for symbol, suffix, price in (
                (ticker, "", r.get("pick_price")),
                (benchmark, "_bench", None if legacy else r.get("bench_at_pick")),
            ):
                field = prefix + "outcomes" + suffix
                if not suffix and not (valid(price) and price > 0):
                    counts["pending"] += 1
                    continue
                if suffix and not (valid(price) and price > 0):
                    price = None  # Reconstruct missing benchmark from the same pre-open window.
                if h in r.get("checked_horizons", {}).get(field, []) and valid(r.get(field, {}).get(h)):
                    continue
                jobs[symbol].append((r, field, h, picked, target, price))

    for symbol, tasks in jobs.items():
        start = min(job[3] for job in tasks) - timedelta(days=8)
        quotes = _series(provider, symbol, start, today)
        for r, field, h, picked, target, price in tasks:
            result = measure(quotes, picked, target, price)
            if result is None:
                counts["pending"] += 1
                continue
            value, evidence = result
            values = r.setdefault(field, {})
            old = values.get(h)
            if not valid(old):
                values[h] = value
                counts["filled"] += 1
            elif evidence["splits"] and value != old:
                values[h] = value
                counts["repaired"] += 1
            if evidence["splits"]:
                r.setdefault("split_audit", {}).setdefault(field, {}).setdefault(h, {
                    "previous": old, "symbol": symbol, **evidence,
                })
            checked = r.setdefault("checked_horizons", {}).setdefault(field, [])
            if h not in checked:
                checked.append(h)
            counts["checked"] += 1
    print("  price audit (stock and benchmark legs):", counts, flush=True)
    return counts
