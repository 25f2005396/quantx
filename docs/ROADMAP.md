# Roadmap

Ordered by how much each step improves the truth of the results, then by breadth.

| # | Milestone | Needs | Done when |
|---|---|---|---|
| 1 | ~~Point-in-time universe~~ **Done** | Historical NIFTY 50 and NIFTY 200 membership, including delisted names | Matches every archived NSE file; hindsight was worth 5.9 and 9.5 points a year |
| 2 | Broker market data | A broker API account (for example Kite Connect or Upstox) | Live quotes, five-level depth and minute bars are recorded with timestamps |
| 3 | Intraday research | Milestone 2, plus months of recorded data | Modelled spread and impact are calibrated against recorded quotes |
| 4 | Real option chains | Milestone 2 | Heston or SVI surfaces are calibrated daily, with fit error reported |
| 5 | Language-model analysts | An LLM API key, NSE announcements feed | News and filings opinions cite their source and are scored against outcomes. They can object but never size or approve |
| 6 | Fundamentals | Point-in-time financial statements | Value and quality factors pass through the existing protocol |
| 7 | Model-based signals | Milestone 1 | Regularised and tree models use purged cross-validation and count as trials |
| 8 | Live execution | A strategy that passes validation, a SEBI-compliant broker setup | Every order needs human approval, and the paper desk's limits and kill switch apply unchanged |

## Coverage of the original vision

| Area | Now | Missing |
|---|---|---|
| Market intelligence | Regime, breadth, sectors, anomalies on daily bars | Real-time data, order-book feed, news, IPOs, economic events |
| Opportunity discovery | Four setups with measured evidence, costs and an avoid list | Intraday, options and relative-value scans |
| Agents | Market, technical, quant, execution, risk; veto and conflicts | News, fundamental, options and research-paper agents |
| Strategy research | Point-in-time NIFTY 50 and NIFTY 200, five families, walk-forward, deflated Sharpe, PBO | Machine learning, automated hypotheses |
| Exchange engine | Matching, five order types, modify and cancel, benchmark, execution study | Multi-instrument gateway, persistence, order routing |
| Derivatives | Four pricing methods, Greeks, implied volatility, Heston, multi-leg payoffs | Market chains, calibrated surfaces |
| Portfolio and risk | Sizing, limits, VaR, stress; risk parity and minimum variance as library functions | Margin, optimiser used by the desk |
| Autonomy | Research and paper modes | Broker-connected mode |
