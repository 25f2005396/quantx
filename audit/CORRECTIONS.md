# Corrections after the audit, 24 December 2026

All eight corrections in the [audit report](REPORT.md) are applied. **No acceptance gate, strategy rule or parameter changed, and all ten strategies are still rejected.** Everything as it was before, including both paper accounts, is in `data/backup-2026-12-24-before-corrections/`. That folder is not tracked by git, so copy it elsewhere if you want to keep it.

## What changed

| Findings | Correction |
|---|---|
| 1, 2 | The desk's test now averages results over 63-session blocks, three times the longest trade. In tests it passes noise at close to its stated rate. The bar is t ≥ 3.2 instead of 2, set by simulating noise (`threshold.py`) so that any of four worthless setups has a 5% chance of *ever* passing in 20 years of re-testing |
| 3 | Evidence replays the desk's own trade: next open, stop, 20-session limit, costs, compared with cash. A setup must *also* beat the average stock, so a rising market alone cannot qualify it. The weaker of the two scores counts |
| 4 | The desk refuses to continue an account whose sessions differ from the exchange calendar. It caught the faulty NIFTY 50 account, which was then restarted |
| 5, 10, 11 | A post-only order that would trade after a modify is rejected and left as it was. Quantities above 10¹² and negative prices are refused. The lack of self-trade prevention is documented |
| 6 | Cash earns, and Sharpe ratios subtract, India's 3-month rate for the previous month, by calendar day. Source: OECD, January 2016 to November 2026, no gaps |
| 7 | Annual figures use 247 sessions |
| 8 | The desk is compared with the monthly basket after costs, invested from day one, and with cash |
| 9 | Documented, deliberately not changed |
| Section 4 | Rejections say "loses to benchmark" or "unproven". Beta and alpha are shown |
| Section 5 | The benchmark reports the median and range of nine runs, idle operations and timer overhead |

## Research results, before → after

Differences come only from findings 6 and 7.

| | CAGR | Sharpe | Active t | Deflated Sharpe | Overfitting | Verdict |
|---|---|---|---|---|---|---|
| NIFTY 200 momentum | 26.3% → 25.7% | 0.85 → 0.86 | 1.61 → 1.61 | 0.14 → 0.13 | 0.95 → 0.95 | Rejected → unproven |
| NIFTY 200 low volatility | 13.1% → 12.9% | 0.59 → 0.62 | −1.21 → −1.20 | 0.00 → 0.00 | 0.81 → 0.81 | Rejected → unproven |
| NIFTY 200 breakout | 12.2% → 11.9% | 0.44 → 0.46 | −2.19 → −2.17 | 0.00 → 0.00 | 0.06 → 0.07 | Rejected → loses to benchmark |
| NIFTY 200 reversal | 5.4% → 5.3% | 0.06 → 0.07 | −2.29 → −2.28 | 0.00 → 0.00 | 0.15 → 0.15 | Rejected → loses to benchmark |
| NIFTY 200 pairs | 4.7% → 4.3% | −0.50 → −0.49 | −1.29 → −1.28 | 0.00 → 0.00 | 0.87 → 0.87 | Rejected → unproven |
| NIFTY 200 *equal-weight universe* | 17.3% → 16.9% | 0.72 → 0.73 | | | | |
| NIFTY 200 *price index* | 11.9% → 11.6% | 0.43 → 0.45 | | | | |
| NIFTY 200 *today's members, with hindsight* | 27.1% → 26.5% | 1.19 → 1.20 | | | | |
| NIFTY 50 low volatility | 11.9% → 11.6% | 0.48 → 0.50 | −1.24 → −1.24 | 0.00 → 0.00 | 0.81 → 0.81 | Rejected → unproven |
| NIFTY 50 momentum | 10.0% → 9.7% | 0.29 → 0.31 | −1.64 → −1.66 | 0.00 → 0.00 | 0.30 → 0.31 | Rejected → unproven |
| NIFTY 50 pairs | 7.1% → 6.6% | 0.36 → 0.36 | 0.97 → 0.98 | 0.03 → 0.03 | 0.01 → 0.01 | Rejected → unproven |
| NIFTY 50 breakout | 4.6% → 4.4% | −0.05 → −0.03 | −3.70 → −3.73 | 0.00 → 0.00 | 0.19 → 0.19 | Rejected → loses to benchmark |
| NIFTY 50 reversal | 2.9% → 2.8% | −0.15 → −0.13 | −3.60 → −3.61 | 0.00 → 0.00 | 0.29 → 0.29 | Rejected → loses to benchmark |
| NIFTY 50 *equal-weight universe* | 16.1% → 15.7% | 0.70 → 0.72 | | | | |
| NIFTY 50 *price index* | 10.2% → 10.0% | 0.33 → 0.35 | | | | |
| NIFTY 50 *today's members, with hindsight* | 22.1% → 21.6% | 1.04 → 1.05 | | | | |

## Paper accounts, 250 sessions to 22 December 2026

| | Before | After |
|---|---|---|
| NIFTY 200 account | +6.13%, no trades | +5.64%, no trades |
| NIFTY 50 account | +6.13%, one false session | +5.64%, no trades |
| NIFTY 200 basket shown beside it | +1.5% (free, rebalanced daily) | +1.7% (after costs, monthly) |
| NIFTY 50 basket shown beside it | +4.2%, one day out of step | +3.7% |

Both accounts were restarted, because interest at the new rate applies to every session. The highest score any setup has ever reached, checked every fifth session, is 1.28 (NIFTY 200 momentum), so nothing would have traded.

## An error in the audit itself

The audit gave the NIFTY 200 basket's 250-session return as +0.3%. That calculation left the basket in cash until the next month began. Invested from day one it is +1.7%. No finding depended on it.

## Verification

- 129 Python tests pass, up from 116. The engine's own tests pass, including in a build that stops on undefined behaviour. Its random test now leaves reduced orders in the queue.
- A separately written simulator matches all ten new results to the rupee, and hiding the future changed no signal.
- Both accounts rebuild exactly from their records.

`rebuild.py`, `backtest_check.py` and `ledger_check.py` now check the corrected code. The other scripts describe the project before the corrections; the originals of all of them are in the backup.

# Later correction: index closes, 24 December 2026

**Why.** The price vendor had left out some index closes, and `load` repeated the previous day's value without saying so. NSE's figures for 23 December did not agree with the stored close for the 22nd, which exposed it. Share prices had always been checked against NSE; index closes had not.

**What was wrong.** All 12,345 stored closes (five indices, 2,469 sessions) were compared with NSE's daily index files:

| Index | Missing | Wrong | Largest error among the wrong ones |
|---|---|---|---|
| NIFTY 50 | 5 | 0 | |
| NIFTY 200 | 5 | 1 | 0.01% |
| Bank Nifty | 4 | 1 | 0.13% |
| NIFTY IT | 4 | 1 | 0.06% |
| India VIX | 20 | 3 | 4.4% |

**Correction.** `fetch` now fills and corrects index closes from NSE and logs each one in `corrections.json`. A gap that NSE cannot fill is logged as carried forward. Filled days have a close only; open, high and low stay blank.

**Effect, on the same sessions as before.** Every number in the two research files was compared. Only the price-index rows changed:

| Price index, out of sample | CAGR | Sharpe |
|---|---|---|
| NIFTY 200 | 11.62% → 11.54% | 0.453 → 0.447 |
| NIFTY 50 | 9.95% → 9.88% | 0.353 → 0.348 |

- No strategy result, verdict, benchmark basket or market-phase label changed.
- Both paper accounts were replayed from the start in a separate copy: same equity every day, no trades, and the same decisions in the same order. Some notes written on 22 December (36 of 11,187 log entries for the NIFTY 200, 9 of 2,685 for the NIFTY 50) would quote a slightly different index trend or volatility. The accounts were therefore left as they are, and their logs were not rewritten.

The earlier data, research files and accounts are in `data/backup-2026-12-24-before-index-fix`.

## A missing share price blanked the pattern results, 26 December 2026

**Finding.** Eleven NIFTY 200 shares have no price for 23 December 2026 in the vendor's data. The typical trading cost was a plain median over all members, so one missing cost made it undefined. The summary results of all four setups then came out empty, and the daily report showed a score of 0.0 and a cost of "nan%".

**Correction.** The dashboard and the daily report now share `Scanner.typical_cost`, which leaves out members with no price that day.

**Effect.** For the five sessions before the gap, the cost is identical to before. On 23 December it is 0.29%, and the scores are momentum 0.6, breakout -2.4, reversal -0.2 and volume thrust -2.2, against the 3.2 needed. All four verdicts stay NO-TRADE. No trading rule, threshold, account or stored forecast changed. The missing prices themselves are not filled in, and the report of 24 December keeps its original text.

## The newest price was never filled in, and a gap could stop a sale, 26 December 2026

**Finding 1.** This corrects the entry above. NSE's file for 23 December 2026, already downloaded, held the prices the vendor lacked. `reconcile` filled gaps only between two vendor bars, so a gap on a share's newest day was skipped. It affected 21 shares, 11 of them NIFTY 200 members.

**Correction 1.** Gaps are now filled up to NSE's latest session. After the vendor's last bar nothing shows whether a jump is a split or bonus, so a share that opens more than 5% from its last close is left without a price, and that is logged. The 21 shares opened within 1.1%.

**Finding 2.** One missing price blanks a share's 20-day volume and volatility averages. If the paper desk then tried to sell that share, for any reason including a stop or the kill switch, the step failed with an error. No account was affected, because neither has held a share.

**Correction 2.** The desk uses the last known averages from before the sale. When they are finite, the calculation is the same as before. An order for a share with no known average is refused and logged. On a day without a price the holding keeps its last price, and the sale waits for the next price.

**Effect, measured in a separate copy with only the 21 prices added.** Every strategy verdict is the same. Active returns move by at most 0.02 points a year and t-statistics by at most 0.007. All four setups stay NO-TRADE. The stored prices, research, forecasts and accounts were not changed; the prices are filled in at the next `fetch`. No trading rule or limit changed.

## Three pages measured "a year" three ways, 26 December 2026

**Finding.** The dashboard compared an index with its close about 358 days earlier, Market overview and the share pages went back 252 sessions, and the company analysis panel went back 247. The NIFTY 50 was therefore shown as -3.2% on one page and -2.9% on another.

**Correction.** All three use `market.year_before`: the last close on or before the same date a year earlier. If there is none within a week of that date, no figure is shown. Quotes now download two years of history, because one year does not always reach back that far.

**Effect on Market overview, prices to 24 December 2026.**

| Index | Year, before | Year, after |
|---|---|---|
| NIFTY 50 | -2.87% | -3.30% |
| NIFTY 200 | -1.16% | -1.59% |
| Bank Nifty | 5.91% | 6.41% |
| NIFTY IT | -17.72% | -18.97% |
| India VIX | 21.73% | 37.76% |

The yearly figures of sectors and shares changed for the same reason, by up to 21.4 points for one share. These figures are shown only: no strategy, score, verdict, forecast or risk rule reads them, and no other field of the page changed. The two pages use different sources, so a small rounding difference can remain (India VIX is 37.70% from the dashboard's quote). Reports already stored keep the figures they were written with.
