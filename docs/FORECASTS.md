# Do the price forecasts know anything?

**Not that can be shown.** None of the 14 forecasts QuantX makes is better than quoting the usual rate, and trading on them would have lost money. The nearest miss is the range shown for the next session: it reacts to calm and nervous markets. That is about how far prices move, not which way.

Numbers are from `python audit/forecast_run.py report`, data to 24 December 2026. The rule was fixed in `PROTOCOL` in [skill.py](../quantx/intel/skill.py) before this run. The Brier scores were known before, as the pages show them. One rule in [forecast.py](../quantx/intel/forecast.py) was [changed afterwards](#how-models-earn-a-say-a-fault-now-fixed) and everything was run again; the numbers here are from the second run. No verdict on a model changed, and the stored forecasts are untouched.

## Method

| Question | How it is answered |
|---|---|
| Better than the usual rate? | Log loss on unseen days (pinball loss for ranges), against the historical rate known that day. Errors come from blocks three horizons long, because neighbouring forecasts overlap |
| Could luck do it? | 999 complete reruns: the models are refitted on outcomes moved to other dates, or on the outcomes of other shares |
| Many forecasts tried? | Holm's correction for all 14 |
| Honest probabilities? | Said against happened, and how much of each distance from the usual rate comes true: 1 is well judged, 0 says nothing |
| Steady? | Without the best year, and in rising, falling, calm and nervous markets as known when the forecast was made |
| Later information? | Prices, volumes, members, openings and American closes scrambled after three dates; earlier forecasts must not change |
| Worth money? | Asked separately: long or short NIFTY futures when the forecast is 3 points from the usual rate, after charges, against holding |

A forecast is a **candidate** if it passes all of: loss and luck (both corrected, below 5%), Brier score, steadiness and leaks.

## Results, 6 November 2020 to 23 December 2026

A gain above zero means a smaller loss than the usual rate.

| Forecast | Gain | 95% interval | p corrected | Reruns on wrong outcomes it beats | Right | Usual rate right |
|---|---|---|---|---|---|---|
| **1 session** Logistic | -0.20% | -0.49% to +0.08% | 1.00 | 45% | 50.7% | 50.9% |
| Similar days | -0.24% | -0.56% to +0.08% | 1.00 | 33% | 51.2% | 50.9% |
| Combined | Always equal to the usual rate | | | | 50.9% | 50.9% |
| Range | +1.22% | +0.19% to +2.24% | 0.14 | 99.9% | | |
| **5 sessions** Logistic | -0.95% | -1.92% to +0.03% | 1.00 | 15% | 51.6% | 53.7% |
| Similar days | -0.56% | -1.14% to +0.03% | 1.00 | 28% | 52.4% | 53.7% |
| Combined | Always equal to the usual rate | | | | 53.7% | 53.7% |
| Range | +0.18% | -1.15% to +1.51% | 1.00 | 99.7% | | |
| **20 sessions** Logistic | -2.32% | -6.20% to +1.55% | 1.00 | 37% | 58.1% | 59.8% |
| Similar days | -1.52% | -3.78% to +0.75% | 1.00 | 16% | 59.8% | 59.8% |
| Combined | Always equal to the usual rate | | | | 59.8% | 59.8% |
| Range | -4.66% | -9.54% to +0.22% | 1.00 | 39% | | |
| **Shares, 20 sessions** ranking | +0.00% | -0.14% to +0.14% | 1.00 | 93% | 51.1% | 50.0% |
| As shown on the page | Always equal to the usual rate | | | | 50.0% | 50.0% |

- **Being right 58% of the time is not skill.** The NIFTY rose over 59.8% of 20-session stretches, so always saying "up" did better.
- **Bold forecasts of the index were the wrong way round, if anything.** Where Logistic gave a 68% chance over 20 sessions, it rose 57% of the time. None of the index models has a share of distance that comes true clearly above zero.
- **The ranges hold 77%, not the 80% they promise.** For the next session that shortfall is clear (74.8% to 78.9%); for the longer ones it may be chance. The range of all past days holds 84%. The middle case is no nearer to what happened than the usual one, at any horizon.
- **The next-session range beats all 999 reruns** (corrected p 0.014) but not the usual range after correction (0.14). It gains in calm markets and not in nervous ones.
- **The share ranking** leans the right way (0.53 of its distance came true, interval 0.00 to 1.15), but far too weakly to use.
- **No leaks** were found.

## Money, asked separately

| | Yearly result over cash, after costs | Holding the NIFTY |
|---|---|---|
| Logistic, 1 / 5 / 20 sessions | -4.1% / -4.5% / -6.3% | +7.3% |
| Similar days, 1 / 5 / 20 sessions | -1.6% / -2.6% / -8.2% | +7.3% |
| Combined | Never acted | |
| Top tenth of the share ranking, over the average share | -3.6% (error 3.3%) | |

## How models earn a say: a fault, now fixed

The combined forecast listens to a model that has shown skill. Until 26 December 2026 any score above zero earned some influence, although forecast.py said a model without skill had none. Luck gives such a score often. Now a model has no say until its score reaches the evidence bar of 3.2, and a full say from there. That bar was set earlier, from noise, for rules that are tested again and again.

In the 999 reruns, where no model has skill:

| Some model gained influence in | 1 session | 5 sessions | 20 sessions |
|---|---|---|---|
| Old rule | 89% | 80% | 57% |
| New rule | 0.2% | 0.1% | 0.0% |

- **What changed in the record:** the 1-session combined forecast on 42 of 1,513 days, by little. It had listened to a lucky model, at most 17%, and was slightly worse for it. The two models, the ranges, the ranking and the forecasts for the latest session are the same as before.
- **The price of it:** real skill also has to wait longer. With a planted link of 0.2, the 1-session combined forecast passed in 42% of runs, against 92% under the old rule.
- **It is a new model version** (810b18c4b3, before that 6b4527311b), so its live record starts again. Forecasts stored under the old version stay as they are and are graded apart.
- The results of the old version are kept in `data/evidence/forecasts_before_influence_fix/` and, with the new ones, in `record.db`.

## The live record

207 forecasts were stored on each of two days (24 and 26 December), 3 outcomes are known, and all 3 were worked out correctly. That is **too early to judge**. `live()` gives no verdict before 494 days of outcomes and looks again at 988, at 1% and 4% shared among the 14 forecasts. Days count only if the daily report is run before 09:15.

The forecasts made from 24 December's close are exactly those tested here. Those from 23 December differ by up to 1.0 point: the vendor's S&P 500 history lacked 22 December at that moment, so the move over two days (+0.4%) was used in place of the last day's (+0.8%). The code fills such a gap silently. The combined forecast was hardly affected. This has not been changed.

## Does the test itself work?

| | |
|---|---|
| Whole rule, some forecast of 14 passes without skill | 0.2% of reruns |
| One test at 5%, uncorrected | 0.2%, because fitting noise costs accuracy |

How often a real link between one input and the outcome is found:

| Strength (correlation) | 1 session, Logistic | 5 sessions | 20 sessions | Strength | Share ranking |
|---|---|---|---|---|---|
| 0.1 | 5% | 0% | 0% | 0.02 | 3% |
| 0.2 | 86% | 14% | 2% | 0.05 | 79% |
| 0.3 | 99% | 65% | 14% | 0.10 | 100% |

## Reproducing it

`python audit/forecast_run.py placebos` (about 10 minutes, resumable), then `power`, then `report`. All random numbers have fixed seeds, and it works offline. `python audit/forecast_check.py` builds sample forecasts and the main numbers again with other methods and shares no code with the forecasts or their tests. Everything is appended to `data/evidence/record.db`.

## Limits

- **Real but small skill would be missed**, above all at 20 sessions. "No skill shown" is not "no skill".
- **These years were seen while the models were designed.** Only the live record is new.
- **A fall in the market lasted too few blocks** to judge the 20-session forecasts in falling markets, so that check could not reject them.
- **Futures prices are approximated** from the index: longs pay the cash rate, shorts earn nothing, dividends are left out, and today's charges apply throughout.
- **The openings and American closes come from an unofficial vendor.**
- **Only forecasts with a stated chance or range are covered.** Opportunity scores, IPO figures and option rules are not forecasts of this kind.
- **Not an outside review.** The check uses other methods, but the same author.
