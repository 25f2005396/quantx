# Do the strategies show skill?

**No.** None of the 10 strategy runs and none of the 8 paper-desk setups is supported. Four runs lose money against the market by more than chance explains. This page says how that was decided. Numbers are from `python audit/evidence_run.py report`, protocol version 1, data to 24 December 2026.

This is a second layer on top of the [existing protocol](../quantx/validation.py), which is unchanged, as are its published results. The rule and its limits were fixed in `PROTOCOL` in [evidence.py](../quantx/evidence.py) before any of these numbers were computed. The strategies themselves had been studied before.

## Method

| Question | How it is answered |
|---|---|
| Would random picks have done as well? | 499 **twins** of every strategy: the same dates, sizes, holding periods and cost rules, in randomly paired index members (pairs: of the same sector). Each twin goes through the same walk-forward choice of settings. Compared on yearly return after market exposure, per unit of its own risk |
| Is it more than market exposure? | Regression on the equal-weight basket, both over cash. Errors from 9,999 resamples of 21-session blocks |
| Is it luck from trying many things? | Holm's correction for all 18 tradable things; Romano and Wolf's joint test for the 10 runs; Hansen's SPA test for all 66 settings |
| Does it depend on conditions? | Four conditions known the evening before: NIFTY above or below its 200-day average, India VIX above or below its median so far. Also without the best calendar year |
| Would it survive real trading? | Realistic fills and dated charges, pairs on real futures. Then double costs, one session late, and the desk's risk limits |
| Does it use later information? | Everything, the choice of settings included, is repeated with prices, volumes, members and interest scrambled after three dates. Earlier decisions must not change |

A strategy is a **candidate** only if it passes six tests: corrected p below 5% against the market; corrected p below 5% against its twins; positive in all three stress runs; positive without its best year and not clearly negative in any condition; no leak; and the existing gates. It is **harmful** if the whole 95% interval is below zero, otherwise **unproven**.

## Results, 25 January 2021 to 24 December 2026

| | Return a year after market exposure | 95% interval | p alone | p corrected | Twins it beats | p corrected | Verdict |
|---|---|---|---|---|---|---|---|
| **NIFTY 200** momentum | +5.0% | -5.0% to +15.1% | 0.16 | 1.00 | 91% | 0.86 | Unproven |
| Reversal | -9.4% | -18.0% to -0.9% | 0.98 | 1.00 | 99% | 0.08 | Harmful |
| Low volatility | -0.7% | -6.7% to +5.4% | 0.59 | 1.00 | 56% | 1.00 | Unproven |
| Breakout | -3.8% | -7.5% to -0.0% | 0.97 | 1.00 | 71% | 1.00 | Harmful, borderline |
| Pairs (real futures) | -1.5% | -4.1% to +1.2% | 0.86 | 1.00 | 59% | 1.00 | Unproven |
| **NIFTY 50** momentum | -5.3% | -11.1% to +0.6% | 0.96 | 1.00 | 20% | 1.00 | Unproven |
| Reversal | -10.0% | -16.0% to -3.9% | 1.00 | 1.00 | 50% | 1.00 | Harmful |
| Low volatility | -1.6% | -7.1% to +4.0% | 0.72 | 1.00 | 41% | 1.00 | Unproven |
| Breakout | -8.0% | -12.7% to -3.3% | 1.00 | 1.00 | 6% | 1.00 | Harmful |
| Pairs (real futures) | -0.7% | -3.2% to +1.7% | 0.72 | 1.00 | 62% | 1.00 | Unproven |

- **Of the 66 settings searched, none is better than its benchmark** by more than the search explains (p 0.60; 0.67 after market exposure).
- **NIFTY 200 momentum earned 25.5% a year, but not demonstrably by picking shares.** Its exposure to the market is 1.30. After that, 9.6% of random twins did as well. On plain return it beats 99% of twins (p 0.010), which is not enough either once ten strategies are allowed for (0.10). It lost 18.9% a year after market exposure when the NIFTY was below its 200-day average, and NIFTY 50 momentum 21.8%. At its measured strength it would need about 38 years of data.
- **NIFTY 200 reversal picks better than 99% of its twins and still loses.** The weak skill is less than its costs: a random twin loses 14.6% a year, reversal 9.4%. After correction p is 0.08.
- **Changing the amount invested did not help** any strategy (smallest p 0.12).
- **The desk's setups**: NIFTY 200 momentum scores 0.65, where the desk demands 3.2. The other seven are below zero.
- **No leaks** were found, and the independent rewrite of the walk-forward gives all ten published returns exactly.

## Does the test itself work?

| Applied to twins, which have no skill | Wrongly passes |
|---|---|
| Some strategy out of ten, judged one at a time | 7.0% |
| Some strategy out of ten, whole rule | 0.0% |
| The same after handing back their average loss, so that the true edge is exactly zero: one test | 4.4% (5% intended) |
| — some strategy out of ten, judged one at a time | 37.5% |
| — some strategy out of ten, whole rule | 1.0% |

Twins given a true edge before costs show what would be found:

| Edge a year, before costs | N200 momentum | N200 reversal | N200 low vol. | N200 breakout | N200 pairs | N50 momentum | N50 reversal | N50 low vol. | N50 breakout | N50 pairs |
|---|---|---|---|---|---|---|---|---|---|---|
| 5% | 5% | 0% | 21% | 5% | 86% | 4% | 0% | 17% | 1% | 83% |
| 10% | 54% | 0% | 87% | 84% | 100% | 59% | 1% | 90% | 64% | 100% |
| 15% | 93% | 0% | 100% | 100% | 100% | 98% | 19% | 100% | 100% | 100% |

So "unproven" for momentum does not mean "no skill": an edge of 5% a year would usually be missed. For pairs it nearly does.

These tables leave out the stress runs and the existing gates, which only make passing harder. The rows with the loss handed back were added after the first results were seen, because twins lose money to costs and so pass too rarely to be a fair test. The rule and the verdicts did not change.

## Reproducing it

`python audit/evidence_run.py runs`, then `twins` (about 25 minutes, resumable), then `report`. All random numbers have fixed seeds. `python audit/evidence_check.py` works the main numbers out again from the saved returns with other methods. The daily returns of all 4,990 twins are kept in `data/evidence/`. Every setting, run, setup and verdict is appended to `data/evidence/record.db`, whose rows are chained by hash and cannot be edited or deleted through the database.

## Limits

- **2021 to 2026 is not untouched data.** It was studied before this layer existed. Only sessions after 24 December 2026 are new. `later()` refuses to look at them until 494 have passed (about two years) and again at 988, spending 1% and 4% of the error allowance. That lock covers this function only: research re-run on newer prices, or the pages, would still show the new sessions.
- **Six years is short.** The table above shows what cannot be seen.
- **Twins test the choice of shares, not everything.** They keep the strategy's sizes, some of which were set for a calmer or wilder share, and they use the standard fill rules. Stage 3 measured realistic fills to change yearly results by at most about 0.16 points, except pairs, which is judged on real futures.
- **The calendar of conditions is thin.** Their errors are 1% to 10% a year and are not corrected for 40 comparisons. They can veto a strategy, not support one.
- **The risk-limit run of pairs uses share prices**: limits for books of futures are not built.
- **The corrections count what is tradable today.** Ideas dropped before they were recorded cannot be counted.
- **Forecasts of prices** are judged [separately](FORECASTS.md).
- **Not an outside review.** The check uses other methods, but the same author.
