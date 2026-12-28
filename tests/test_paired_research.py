from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest

import email_report_v2 as email
import outcome_audit as audit
import reporting_integrity as integrity
import shadow_trials as trials
import value_screener as core
import value_screener_v2 as v2


PICK = date(2026, 11, 16)
TODAY = date(2026, 12, 28)


class Provider:
    def __init__(self):
        self.calls = []

    def outcome_history(self, ticker, start, end):
        self.calls.append(ticker)
        data = [(13, 110.62625, 0), (20, 79.24, 8), (23, 87.71, 0)]
        if ticker != "SNDK":
            data = [(13, 50, 0), (23, 51, 0)]
        return SimpleNamespace(iterrows=lambda: (
            (datetime(2026, 11, d), {"Close": px, "Stock Splits": split})
            for d, px, split in data
        ))


def record():
    return dict(ticker="SNDK", pick_price=885.01, pick_date=PICK.isoformat(),
                outcomes={"1w": -89.54}, outcomes_bench={}, bench_at_pick=50)


def test_repair_is_idempotent_preserves_signals_and_retries_unavailable_prices():
    p = Provider()
    r = record()
    data = {"candidates": [r]}
    v2.update_candidate_outcomes(p, data, TODAY)
    assert r["outcomes"]["1w"] == round((87.71 * 8 / 885.01 - 1) * 100, 2)
    assert r["outcomes_bench"]["1w"] == 2
    assert r["split_audit"]["outcomes"]["1w"]["previous"] == -89.54
    assert r["pick_price"] == 885.01 and "1m" not in r["outcomes"]
    assert v2.update_candidate_outcomes(p, data, TODAY) == 0
    assert p.calls == ["SNDK", "SPY"]
    assert r["split_audit"]["outcomes"]["1w"]["previous"] == -89.54
    again = record()
    core.update_outcomes(p, {"picks": [again]}, TODAY)
    assert again == r


def test_legacy_corrected_only_and_tsx():
    p = Provider()
    r = record()
    r["corrected_outcomes"] = {"1w": -89.54}
    tsx = dict(record(), ticker="ABC.TO", pick_price=50)
    integrity.backfill_legacy_exact_horizons(p, {"picks": [r, tsx]}, TODAY)
    assert r["legacy_outcomes_snapshot"]["1w"] == r["outcomes"]["1w"] == -89.54
    assert r["corrected_outcomes"]["1w"] == -20.72
    assert tsx["corrected_benchmark"] == "XIU.TO"
    assert tsx["corrected_outcomes_bench"]["1w"] == 2
    assert sorted(p.calls) == ["ABC.TO", "SNDK", "SPY", "XIU.TO"]


def test_reverse_split_after_exit_does_not_inflate_return_or_accept_wrong_basis():
    prices = [(PICK - timedelta(days=3), 100, 0), (PICK + timedelta(days=7), 110, 0),
              (PICK + timedelta(days=10), 95, 0.1)]
    assert audit.measure(prices, PICK, PICK + timedelta(days=7), 10)[0] == 10
    assert audit.measure(prices, PICK, PICK + timedelta(days=7), 99) is None
    assert audit.measure(prices, PICK, PICK + timedelta(days=12), 10) is None


def test_failed_fetch_no_mutation_then_recovery():
    r = record()
    bad = SimpleNamespace(outcome_history=lambda *a: None)
    assert audit.reconcile(bad, [r], TODAY, {"1w": 7})["pending"] == 2
    assert r == record()
    assert audit.reconcile(Provider(), [r], TODAY, {"1w": 7})["repaired"] == 1


def test_earnings_ignore_forecast_unreported_and_same_day(monkeypatch):
    p = object.__new__(core.YFinanceProvider)
    stamps = {datetime(2026, 11, day): eps for day, eps in
              [(22, 1), (16, 2), (14, float("nan")), (11, 0), (9, 1)]}
    monkeypatch.setattr(p, "_t", lambda t: SimpleNamespace(
        get_earnings_dates=lambda limit: {"Reported EPS": stamps}))
    assert p.last_reported("ABC", PICK) == date(2026, 11, 11)
    assert p.last_reported("ABC", date(2026, 11, 1)) is None


def candidate(name, score=70, bonus=20):
    return SimpleNamespace(fund=SimpleNamespace(ticker=name), paired_v1=70,
                           tech=SimpleNamespace(pullback_pct=.2, rsi=45,
                                                score_parts={"stabilization": bonus}),
                           composite=score, vetoed_for=None)


@pytest.mark.parametrize("age", [1, 7, 8, 14, 15, 30, 31, None])
def test_window_boundaries_and_unknowns(age):
    c = candidate("ABC")
    p = SimpleNamespace(last_reported=lambda t, d: d - timedelta(days=age) if age else None)
    trials.assign(p, [c], PICK)
    ranks = c.trial["ranks"]
    for version in ("V1", "V2"):
        assert ranks[version] == ranks[version + " common"] == 1
        for days in trials.WINDOWS:
            assert (f"{version} wait {days}d" in ranks) == (not age or age > days)
    assert c.trial["half_score"] == 68 and c.composite == c.paired_v1 == 70
    assert "V1 half stabilization" not in ranks


def test_rank_before_outcomes_and_report():
    candidates = [candidate(str(i), 75-i, 20 if i == 0 else 0) for i in range(11)]
    trials.assign(Provider(), candidates, PICK)
    assert candidates[1].trial["ranks"]["V2 half stabilization"] == 1
    assert candidates[0].trial["ranks"]["V2"] == 1
    assert "V2" not in candidates[-1].trial["ranks"]
    rows = [dict(screen_date=str(PICK), ticker=str(i), official=True, benchmark="SPY",
                 trial_v1=c.trial, outcomes={"1w": 4 if i else float("nan")},
                 outcomes_bench={"1w": 1}) for i, c in enumerate(candidates)]
    log = {"candidates": rows + [dict(rows[1], official=False), dict(rows[1], benchmark="XIU.TO")]}
    s = trials.summary(log, "1w")["V2"]
    assert s == dict(n=9, dates=1, known=0, avg=3, median=3, win=100)
    body, plain = email.build(TODAY, [], [], [], {"trials": trials.report(log)})
    for part in body, plain:
        assert "V2 half stabilization" in part and "small sample" in part
        assert "1m: awaiting" in part


def test_original_v1_veto_distinct_from_trial_control():
    f = core.SyntheticProvider().fundamentals("JNJ")
    f.next_earnings = PICK - timedelta(days=12)
    def score(legacy):
        c = core.Candidate(f, core.TechnicalSignals(.2, 40, True, False, score=80),
                           cat=core.CatalystVerdict("market", True, "dip", "source"))
        return core.evaluate(c, [], today=PICK, legacy_blackout=legacy)
    assert score(True).vetoed_for == "earnings in -12d"
    assert score(False).composite > 0
    f.next_earnings = PICK + timedelta(days=3)
    assert score(False).vetoed_for == "earnings in 3d"
