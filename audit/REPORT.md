# QuantX quantitative audit, 24 December 2026

**Conclusion.** The published numbers reproduce exactly and no look-ahead was found. All ten rejections stand. Nothing found would turn a rejection into an acceptance. The main defect is in the paper desk: its significance test is too lenient and measures a different trade from the one the desk makes. Four of the ten rejections are evidence of harm after costs; the other six are "not enough evidence", and the project should say so.

**Update.** All corrections were applied later the same day: see [CORRECTIONS.md](CORRECTIONS.md). The report below describes the project as it was audited. One figure in it was wrong: the NIFTY 200 basket returned +1.7% over the last 250 sessions, not +0.3%.

**Status at the time of the audit.** Nothing had been corrected. The 405 fingerprinted files (code, tests, docs, prices, research results, paper accounts and their backup) are byte-for-byte unchanged. New files are in `audit/` only.

**How independent this is.** This is an internal audit, done alongside development, not an outside review. The simulator, ledger, fold selection, deflated Sharpe and reference order book were rewritten and compared, and Newey-West was checked against statsmodels. But the auditor had read the original code, so a mistake in shared assumptions could survive. An outside reviewer should check the assumptions, not the arithmetic.

## Findings needing correction

| # | Severity | Finding | Evidence | Effect today |
|---|---|---|---|---|
| 1 | High | The scanner's t-test is too lenient. Outcomes overlap for 20 sessions and it uses 20 Newey-West lags, which understates the error. | Pure noise passes t ≥ 2 in 6.2% of simulations with 2,000 dates, against a nominal 2.3%. More lags only help a little (4.5% at 60). | None. No setup has reached t = 2 on any date in either index. |
| 2 | High | The desk re-tests every session and does not allow for repeated looks or for four setups. | Re-tested every 20 sessions for about 8 years, a worthless setup passes at least once 24% of the time; 67% for any of four if they were independent (an upper bound, as they are correlated). | None so far, but a false pass is likely eventually. |
| 3 | High | The evidence is not for the trade made. It measures 20-session return *minus the universe*, with no stop. The desk buys outright, with a stop, and holds cash otherwise. | NIFTY 200 momentum: evidence +0.13% (t 0.6), actual trade over cash +0.46% (t 1.2). 35% of trades are stopped out. | Neither version passes. The rule could pass or refuse for the wrong reason. |
| 4 | Medium | The NIFTY 50 paper account contains a session that never happened: 15 January 2026, when NSE was shut. It was created before the price clean-up. | Its curve has 251 dates; the calendar has 250. | About ₹2,500 too much interest, and its benchmark line is one day out of step. |
| 5 | Medium | A post-only order that is modified to a crossing price trades as a taker. | One trade, 5 filled; 0 expected. | Simulated book only. |
| 6 | Medium | Cash earns, and Sharpe ratios subtract, a flat 6% for all years. | RBI figures seen in search results: 3.3-3.4% in mid-2021, about 6.6% in August 2024, about 5.25% in June 2026. | Overstates 2021 cash income by up to 2.7 points, and the desk's current 6.1% by roughly 0.8. |
| 7 | Low | Growth rates assume 252 sessions a year; NSE averages 246.9. | Recomputed. | CAGRs slightly high: momentum 26.3% should be 25.7%. t-statistics are unaffected. |
| 8 | Low | The desk page's benchmark rebalances daily for free; research uses a monthly basket after costs. | Last 250 sessions: +1.5% against +0.3%. | The desk is compared with an unattainable line. |
| 9 | Low | The 15% position cap leaves 5-stock settings only 75% invested. | NIFTY 50 momentum and reversal, median 75%. | Drags those settings. Not documented. |
| 10 | Low | The engine can overflow, and cannot tell "empty" from a best price of -1. | Two maximum-size orders give a level quantity of -2, and a fillable order is cancelled. | Unreachable at realistic sizes and positive prices. |
| 11 | Low | No self-trade prevention: orders carry no participant. | One firm can trade with itself. | Missing feature; should be documented. |

## 1. Statistical validity

**The strategy t-statistic is correct.** It matches statsmodels to two decimals on all ten series.

- **Autocorrelation** in daily active returns is small (first lag between -0.06 and 0.04), though jointly significant for breakout and pairs.
- **Heteroskedasticity** is strong in all ten (ARCH p < 0.001), so plain standard errors are not justified in principle.
- **Newey-West is appropriate here** and the conclusion does not depend on it. For NIFTY 200 momentum: plain 1.69, published 1.61, 21 lags 1.61, 63 lags 1.51, monthly 1.50.
- It is **not** adequate as used in the scanner (findings 1-3).

**Multiple testing.** The 66 configurations are highly correlated, worth roughly 7 independent ones.

| Question | Result |
|---|---|
| Best of the 10 walk-forward results, allowing for the search | p = 0.28 |
| Best of the 66 configurations, allowing for the search | p = 0.51 |
| Momentum's deflated Sharpe with 66 trials / 10 trials / no correction | 0.14 / 0.18 / 0.95 |

The published trial count is not what rejects momentum: counting only 10 trials changes nothing. Without any correction it would just reach 0.95, which shows why the correction matters.

**Is the out-of-sample period independent?** Mechanically, yes: each choice uses only earlier returns, and an independent rebuild made the same choice in every fold. As research, only partly: the families come from literature that already covers much of the period, and the NIFTY 200 settings were fixed after the NIFTY 50 results were known. The only untouched data starts on 23 December 2026.

## 2. Backtesting

| Check | Result |
|---|---|
| Independent simulator, 10 strategies | Same final value to the rupee; largest daily difference about 1 part in 10¹⁴ |
| Hide the future, real data | 0 of 30 strategy runs and 0 of 6 scans changed |
| Signal at close *t*, fill at open *t+1* | Confirmed. Filling at the next close, or a day later, does not rescue any strategy |
| Survivorship | Members at the time are used, delisted names included. Every member has a price every session |
| Membership | Matches all 11 official NIFTY 200 files; 200 companies throughout, plus Tata Motors' second share class for part of the period; NIFTY 50 always inside |
| Corporate actions | 202 price-scale changes against raw NSE closes: 183 are simple split or bonus ratios. The other 19 are rights issues, demergers and brief vendor differences of 3-4% (ADANIENT, UPL) |
| Moves above 25% while a member | 67, all listed by `data_check.py`. None opens at a split-like gap; they are crash days, bank recapitalisation and company-specific news |
| Dividends | Captured: 1.33% a year (NIFTY 200) and 1.70% (NIFTY 50), before tax. Archive-only names have none; they are 1.2% of the out-of-sample basket, so the gap is about 0.02% a year |
| Statutory fees | Match a hand calculation. STT, futures STT and the ₹15.34 depository charge match current published rates; the exchange charge differs by a negligible 0.00015% |

**Slippage is an assumption, not a measurement.** No quotes were available to calibrate spread or impact. Filling up to 5% of a day's volume at the opening price is generous. It matters most for reversal, which pays about 10% a year in fees and 4% in slippage. Capital gains and dividend taxes are excluded.

## 3. Paper trading

**Accounting is exact.** Rebuilding the accounts from fills alone reproduces every daily balance and every fee. For the backed-up NIFTY 200 account under the old rule:

> gain ₹205,914 = interest ₹240,766 + realised -₹91,258 + unrealised ₹56,405

**Interest.** Each session adds cash × 6% / 252, compounded, before orders execute. Over 250 sessions that compounds to 6.13%: ₹613,235 on ₹1 crore, which is the *entire* gain of the current accounts. It is an assumed rate, not a product the account holds.

**Benchmarks, 15 December 2025 to 22 December 2026**

| | Return |
|---|---|
| Current account (all cash) | +6.1% |
| Old-rule account | +2.1% (59% invested, beta 0.43) |
| NIFTY 200 basket, monthly, after costs | +0.3% |
| NIFTY 200 index | -0.1%, about +1.2% with dividends |

**Cost of refusing trades.** One replay per length, so treat these as illustrations:

| Sessions | With the filter | Without | Basket, before costs |
|---|---|---|---|
| 250 | +6.1% | +2.1% | +1.5% |
| 500 | +12.6% | -2.4%, kill switch tripped | +5.0% |
| 1,000 | +26.9% | +10.9%, kill switch tripped | +78.5% |

Across all history, the 69,757 NIFTY 200 signals refused *only* by the new rule later earned +0.39% over cash per trade (t 1.0) and +0.04% over the universe (t 0.0). So the filter gave up no demonstrable skill. What the desk missed was the market's own rise, which these signals did not capture either.

**Side effects of the filter.** It acts only on new entries; stops, time exits and the kill switch are untouched. An undefined t is refused. Its real problems are findings 1-3.

## 4. Why the strategies were rejected

"Alpha" removes exposure to the basket. "Negative" means the whole 95% interval for active return is below zero.

| | Active return, 95% interval | Beta | Alpha (t) | Verdict |
|---|---|---|---|---|
| **NIFTY 200** momentum | -1.9% to +19.9% | 1.31 | +5.6% (1.1) | Insufficient evidence |
| Reversal | -18.8% to -1.6% | 0.98 | -9.9% (-2.3) | Negative after costs |
| Low volatility | -11.1% to +2.7% | 0.64 | -0.1% (0.0) | Insufficient evidence |
| Breakout | -8.3% to -0.8% | 0.91 | -3.5% (-1.9) | Negative, borderline |
| Pairs | -3.3% to +0.6% | 0.01 | -1.5% (-1.5) | Insufficient evidence, leaning negative |
| **NIFTY 50** momentum | -11.0% to +1.1% | 1.06 | -5.5% (-1.8) | Insufficient evidence, leaning negative |
| Reversal | -18.5% to -5.6% | 0.82 | -10.3% (-3.3) | Negative |
| Low volatility | -10.2% to +2.4% | 0.75 | -1.4% (-0.5) | Insufficient evidence |
| Breakout | -15.9% to -5.3% | 0.79 | -8.5% (-3.4) | Negative |
| Pairs | -0.9% to +2.6% | 0.00 | +0.8% (0.9) | Insufficient evidence |

- **Reversal fails on costs in the NIFTY 200.** Before costs it was +4.2% a year (t 0.9). In the NIFTY 50 it was negative even before costs.
- **Breakout fails before costs too**, clearly in the NIFTY 50.
- **Low volatility is judged by the wrong yardstick.** It holds far less market risk, so trailing a rising basket is expected. Risk-adjusted, it is indistinguishable from the basket: no edge, no harm.
- **Momentum's lead is partly market risk.** Beta of 1.31 explains over a third of it, and it all came in the first half (t 2.4, then 0.0).

**Methodological weaknesses**
1. **Little power.** With 5.9 years, a genuinely good strategy (information ratio 0.5) passes t ≥ 2 only 22% of the time.
2. **The deflated Sharpe gate is very strict here**, needing an information ratio near 1.8. It applies the penalty for picking the best of 66 to results already chosen out of sample. This is conservative, not wrong. I do not recommend loosening it.
3. **Active return ignores beta**, which flatters momentum and penalises low volatility.
4. **Verdicts are binary**, so "harmful" and "unproven" look the same.

**What deserves more research**
- **NIFTY 200 momentum**, only with the rule frozen now and tested on new or different data. At its measured strength it needs about 16 years, so waiting alone is impractical; earlier history or another market is the realistic route.
- **Low volatility**, with a risk-adjusted test fixed in advance.
- **Not** reversal or breakout in their present form. NIFTY 50 pairs would need about 62 years.

## 5. Matching engine

**Matching is correct** on everything tested: a second, independently written reference book agreed on all 400,000 random operations, checking every trade, balance, status and conservation of quantity. This also covers orders reduced in place, whose queue position the project's own random test skips. An undefined-behaviour build found only the deliberate overflow in finding 10.

**The benchmark is real, but narrower than it sounds.** No "23M" figure is stored in the project; the saved result is 19.95M. On this machine:

| Measurement | Million operations a second |
|---|---|
| Project benchmark, 3 fresh runs (each already the best of 3) | 26.5, 27.9, 35.1 |
| 9 pinned runs, unchanged flow | median 28.6 (25.9 to 31.8) |
| Same, without cancels of dead orders | median 34.8 (21.2 to 38.5) |
| Through the two-thread queue | 11.4 to 15.7 |
| Called from Python, as QuantX uses it | 0.69 |

- **It measures** the matching core on one thread with orders already in memory. It excludes networking, parsing, risk checks, logging and persistence.
- **22.6% of operations do nothing**, mostly cancels of orders already gone. Removing them did not lower throughput, so the figure is not inflated by them.
- **It reports the best of three**, and results vary by over 30% between runs. The honest headline is "about 25-30M a second, matching core only".

**Latency** (nanoseconds, including about 30 ns of timer overhead):

| | Median | 99% | 99.9% | Worst |
|---|---|---|---|---|
| Limit order | 50 | 190 | 421 | 117,263 |
| Live cancel | 80 | 401 | 641 | 206,012 |
| Market order | 90 | 250 | 501 | 55,766 |

This is service time with no queueing. It is not order-to-acknowledgement latency and should not be compared with exchange figures.

## Data limitations

- No official NIFTY 200 list between February 2019 and August 2023; that stretch rests on consistency checks.
- Yahoo prices are unofficial. Differences from NSE under 1% are not corrected.
- Today's sector labels are applied to the past, which affects pairs and sector limits slightly.
- No bid-ask quotes, opening-auction volumes or stock futures prices, so spread, fill size and pairs' short legs are modelled.
- The benchmark index excludes dividends.

## Required corrections, in order

None is chosen for its effect on returns. Each should be recorded in the README with before and after figures.

1. **Desk evidence (1-3).** Measure the trade the desk makes; use a test with a verified false-pass rate, such as non-overlapping 20-session blocks; set a threshold that allows for four setups and repeated looks. This can only be stricter on noise.
2. **NIFTY 50 account (4).** Back up, then restart it on the correct calendar. Have the desk detect sessions missing from the calendar.
3. **Cash (6) and annualisation (7).** Use dated Treasury-bill yields and the real session count, then rerun research. Published figures will change slightly.
4. **Verdicts (section 4).** Report rejected-negative and rejected-unproven separately, and add beta-adjusted alpha. Keep every gate.
5. **Desk benchmark (8).** Use the after-cost monthly basket, plus cash.
6. **Engine (5, 10, 11).** Keep post-only through modify, reject oversized quantities and negative bands, and document the lack of self-trade prevention.
7. **Benchmark wording.** Report the median and range, the share of no-op operations, and "matching core only".
8. **Document** the 75% investment effect (9) rather than changing it after seeing results.

## Tests needed

| Test | Guards |
|---|---|
| Noise passes the desk's test at no more than its stated rate, overlapping outcomes included | 1, 2 |
| Evidence for a synthetic signal equals the profit of the trades the desk makes on it | 3 |
| Every account session is in the calendar; curve and benchmark have equal length | 4 |
| Account rebuilt from fills equals the stored balance, daily | Accounting |
| Real-data truncation and the independent simulator, run on each data refresh | Look-ahead, backtest |
| Growth and interest over a known number of calendar days | 6, 7 |
| Post-only modify, quantity limits, negative band | 5, 10 |
| Random engine test that leaves reduced orders in the queue | Priority |

## Reproduce

Scripts only read project data. Replace `OUT` with an existing empty folder outside the project.

| Script | Covers |
|---|---|
| `audit/rebuild.py OUT` | Rebuilds the ten results (run first) |
| `audit/statistics.py OUT` | Section 1 |
| `audit/backtest_check.py OUT`, `audit/data_check.py` | Section 2 |
| `audit/ledger_check.py`, `audit/filter_check.py nifty200`, `audit/replay.py 250 0` | Section 3 |
| `audit/rejections.py OUT` | Section 4 |
| `audit/engine_audit.cpp` | Section 5; compile with `-std=c++20 -O3 -march=native -I engine/include` |

Rate sources, read as search summaries rather than checked page by page: [Zerodha charges](https://zerodha.com/charge-list), [Zerodha on STT](https://support.zerodha.com/category/account-opening/resident-individual/ri-charges/articles/how-is-the-securities-transaction-tax-stt-calculated), [RBI 91-day bill auctions](https://website.rbi.org.in/web/rbi/-/publications/weekly-statistical-supplement/10.-auctions-of-91-day-government-of-india-treasury-bills-5201). Sources disagreed on delivery stamp duty; the code uses the higher figure, 0.015%.
