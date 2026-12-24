# Roadmap

Ordered by how much each step improves the truth of the results, then by breadth.

| # | Milestone | Needs | Done when |
|---|---|---|---|
| 1 | ~~Point-in-time universe~~ **Done** | Historical NIFTY 50 and NIFTY 200 membership, including delisted names | Matches every archived NSE file; hindsight was worth 5.9 and 9.5 points a year |
| 1b | ~~Research across asset classes~~ **Done** | Free public data | A daily report covers eight markets with sources, data age and a verdict rule |
| 1c | ~~Forecasts, options tests, filings, data checks~~ **Done** | Free public data | Forecasts are recorded before the open and scored; every rule is tested after costs |
| 2 | Broker market data | A free ICICI Direct or Angel One API account; read-only adapters are written but untested on a real account | Live quotes, five-level depth and minute bars are recorded with timestamps |
| 3 | Intraday research | Milestone 2, plus months of recorded data | Modelled spread and impact are calibrated against recorded quotes |
| 4 | Real option chains | Milestone 2 | Heston or SVI surfaces are calibrated daily, with fit error reported |
| 5 | Language-model analysts | An LLM API key, NSE announcements feed | News and filings opinions cite their source and are scored against outcomes. They can object but never size or approve |
| 6 | Fundamentals | Point-in-time financial statements | Value and quality factors pass through the existing protocol |
| 7 | Model-based signals. Logistic, similar-day and ranking models are built and show no skill | Milestone 1 | Regularised and tree models use purged cross-validation and count as trials |
| 8 | Live execution | A strategy that passes validation, a SEBI-compliant broker setup | Every order needs human approval, and the paper desk's limits and kill switch apply unchanged |

## Expanded vision: what each part still needs

| Part | Now | Needs from the owner |
|---|---|---|
| Live prices, depth, bid and ask, order flow | Not available | A free ICICI Direct or Angel One API account; Groww's costs Rs 499 a month |
| Holdings, cash, margin, realised profit | Holdings from a local file | Read-only access through the same broker API |
| TradingView alerts | Not built | A paid TradingView plan and a public address for its webhooks; alerts would be logged as opinions, never as orders |
| IPO documents | Not read | A language-model key; every claim to cite its page in the RHP |
| Fund holdings, overlap, expenses | Not available | Monthly disclosures from each fund house |
| Corporate bonds | Not covered | A source for terms and credit ratings |
| MCX commodities | Global futures only | A paid MCX feed |
| Paper trading beyond swing setups | Not built | A rule in that market that passes its test |
| Human-approved live orders | Disabled | A strategy that passes validation, then milestone 8 |
| Constrained automation | Disabled | A long, clean record of human-approved orders first |

## Coverage of the original vision

| Area | Now | Missing |
|---|---|---|
| Market intelligence | Regime, breadth, sectors, anomalies on daily bars; delayed global quotes, headlines, IPOs | Real-time data, order-book feed, economic calendar |
| Opportunity discovery | Four setups with measured evidence, costs and an avoid list | Options and relative-value scans; intraday rules were tested and lose |
| Agents | Market, technical, quant, execution, risk; veto and conflicts | News, fundamental, options and research-paper agents (filings and options are tested by rules, not agents) |
| Strategy research | Point-in-time NIFTY 50 and NIFTY 200, five families, walk-forward, deflated Sharpe, PBO; three simple forecasting models | Tree models, automated hypotheses |
| Exchange engine | Matching, five order types, modify and cancel, benchmark, execution study | Multi-instrument gateway, persistence, order routing |
| Derivatives | Four pricing methods, Greeks, implied volatility, Heston, multi-leg payoffs; eight monthly structures tested since 2017 | Intraday chains, calibrated surfaces |
| Portfolio and risk | Sizing, limits, VaR, stress; risk parity and minimum variance as library functions | Margin, optimiser used by the desk |
| Autonomy | Research and paper modes | Broker-connected mode |
