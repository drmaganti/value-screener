"""Prospective, paired screen experiments. Never change official selections."""
from collections import defaultdict
from statistics import mean, median

import value_screener as core
import value_screener_v2 as v2
from outcome_audit import valid

WINDOWS = (7, 14, 30)
ARMS = ("V1", "V2", "V1 common", "V2 common", "V2 half stabilization") + tuple(
    f"{model} wait {days}d" for model in ("V1", "V2") for days in WINDOWS
)


def assign(provider, candidates, today):
    """Freeze ranks before outcomes. Controls share universe, news and open bets."""
    rankings = defaultdict(list)
    lookup = getattr(provider, "last_reported", None)
    for c in candidates:
        a, b = getattr(c, "paired_v1", None), c.composite
        first = valid(a) and a >= core.THRESHOLDS["min_composite"]
        second = not c.vetoed_for and valid(b) and b >= v2.V2["min_composite"]
        if not (first or second) or not valid(c.tech.pullback_pct) or not valid(c.tech.rsi):
            continue
        ticker = c.fund.ticker
        previous = lookup(ticker, today) if lookup else None
        age = (today - previous).days if previous and previous < today else None
        c.trial = {
            "v1_score": a, "last_reported": previous.isoformat() if age else None,
            "days_after_report": age, "ranks": {},
        }
        for model, score, eligible in (("V1", a, first), ("V2", b, second)):
            if not eligible:
                continue
            rankings[model].append((score, ticker, c))
            if first and second:
                rankings[model + " common"].append((score, ticker, c))
            for days in WINDOWS:
                # Unknown histories pass through in every arm, including control.
                if age is None or age > days:
                    rankings[f"{model} wait {days}d"].append((score, ticker, c))
        if second and "stabilization" in getattr(c.tech, "score_parts", {}):
            penalty = 0.5 * core.WEIGHTS["technical"] * c.tech.score_parts["stabilization"]
            reduced = round(b - penalty, 1)
            c.trial["half_score"] = reduced
            if reduced >= v2.V2["min_composite"]:
                rankings["V2 half stabilization"].append((reduced, ticker, c))

    for arm, entries in rankings.items():
        # Stable: V2 controls retain the actual run's ordering at the cutoff.
        entries.sort(key=lambda item: -item[0])
        for rank, (_, _, c) in enumerate(entries[:core.THRESHOLDS["max_picks_per_run"]], 1):
            c.trial["ranks"][arm] = rank


def summary(log, horizon):
    """No backfilling ranks or promoting substitutes when an outcome is missing."""
    groups = defaultdict(lambda: defaultdict(list))
    for r in log.get("candidates", []):
        trial = r.get("trial_v1")
        if not trial or not r.get("official"):
            continue
        if r.get("benchmark") != v2.benchmark_for_ticker(r["ticker"]):
            continue
        stock = r["outcomes"].get(horizon)
        bench = r["outcomes_bench"].get(horizon)
        if not (valid(stock) and valid(bench)):
            continue
        for arm in trial["ranks"]:
            groups[arm][r["screen_date"]].append(
                (round(stock - bench, 6), trial["last_reported"] is not None)
            )

    # Compare only dates represented by every arm. Never borrow legacy results.
    dates = set.intersection(*(set(groups[arm]) for arm in ARMS))
    if not dates:
        return {}
    result = {}
    for arm in ARMS:
        rows = [item for day in sorted(dates) for item in groups[arm][day]]
        values = [v for v, _ in rows]
        result[arm] = dict(
            dates=len(dates), n=len(rows), known=sum(known for _, known in rows),
            win=100 * mean(v > 0 for v in values), avg=mean(values), median=median(values),
        )
    return result


def report(log):
    lines = ["Paired research only: win rate, mean and median excess (points).",
             "Known = confirmed earnings dates. Unknown dates pass through."]
    for horizon in core.HORIZONS:
        stats = summary(log, horizon)
        if not stats:
            lines.append(f"{horizon}: awaiting matched outcomes.")
            continue
        dates = stats["V1"]["dates"]
        caution = " — small sample" if dates < 12 or min(s["n"] for s in stats.values()) < 100 else ""
        lines.append(f"{horizon}: {dates} matched screens{caution}")
        for arm, s in stats.items():
            lines.append(f"{arm}: n={s['n']} known={s['known']} | {s['win']:.1f}% | "
                         f"{s['avg']:+.2f} | {s['median']:+.2f}")
    return "\n".join(lines)
