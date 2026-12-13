# Finiy

[한국어](README.md) | **English**

**A personal finance assistant that helps you understand your assets and prepare your next decision.**

Finiy is a personal finance agent project that ties portfolio management, related news, and stock analysis into one flow. It starts as a tool I use alone on my own computer and aims to grow into an assistant that can take on research and calculations through conversation.

## Motivation

Managing assets means checking holdings and cash, looking up prices and news, and judging what they mean for my portfolio. Each piece of information is easy to find, but gathering it around my own assets is a process that repeats.

Finiy started from the idea of an assistant that connects these steps. The goal is to find the information I need based on my assets and investment rules, show the basis for every calculation, and organize what I need to make a decision.

While building a tool I use myself, I am also exploring which functions an AI should choose and run, and how to verify the results and explain them to the user.

## What has been built so far

Finiy currently has **core features for organizing and valuing assets, a local interface connected to them, and a minimal assistant that picks features through chat**.

- Save and view holdings, quantities, average cost, and cash
- Review changes before assets are replaced, whether from a file import or direct edits on screen
- Calculate market value, unrealized gain/loss, return, and asset weights including cash
- Check concentration in single holdings and user-defined weight limits
- View manually entered prices, change from the previous price, and saved news
- Confirm and back up before asset or limit changes, and keep existing data intact on errors
- Pick the right feature for a chat request and show results as local cards (the free Gemini tier only selects tools; asset figures are never sent)
- Fetch prices and news from an external provider (Massive free tier)
- Stock analysis: from daily bars, period returns, distance from the 50/200-day moving averages, and support/resistance from swing points and volume profile, with a simple closing-price chart (past statistics, not buy/sell advice; the live daily-bar call was verified on 2026-12-03)
- Buy/sell rule scores: buy and sell scores and verdicts from user-defined variables (position in the 52-week range, distance from the 200-day average, 12-month return vs. SPY, volume decline, closeness to support) and weights, with the reason for each variable; for holdings, the sell verdict is a support-break warning (a close in the last 5 trading days below the nearest support seen the day before; the sell score is shown for reference only) and sell-side prices (the price where the sell score reaches 70, nearest resistance, 52-week high, support to re-check below) (rule results, not investment advice; the user places all trades)
- Weight adjustment plan: whole-share sell and buy quantities to meet weight caps and user-set target weights (±2 percentage-point band), saving targets (preview and confirm), and volatility-based recommended caps (calculation only; the user places all trades)
- Results page (view only): the forward record, long-history backtests and validations made on the command line, and older screen runs. Runs and confirmations happen only on the command line
- Score backtest (command line `app.history_cli`; no run buttons on screen since 2026-12-13, the older screen-run API remains): recompute past weekly buy scores, compare 4- and 13-week excess returns over SPY by score bucket across weight sets, and save the results locally (reference only, with two years of daily bars). Includes split validation (choose and confirm data; confirm results are shown only after a weight set is confirmed), 95% intervals that resample both tickers and periods, and a forward record that compares weekly scores with later results. A command-line tool (`app.history_cli`) runs about 20 years of backtests and validation on a Stooq US daily bundle the user downloads (data stays local)

Live calls to Gemini and Massive were verified with synthetic examples on 2026-11-28. Real-world use with actual assets is still to be checked.

### Local interface

The asset overview, balance entry, prices and news, and chat screens are connected to the backend on my computer and read and save real data. The interface targets laptops and desktops and supports light and dark themes.

![Finiy asset dashboard — asset mix and per-holding weights shown with synthetic data](docs/images/dashboard-mockup.png)

*This screenshot was taken with synthetic data during the design mockup stage. The assets, prices, gains, and articles on screen are not real personal holdings or live information. The same screens are now connected to local data, and synthetic data can be viewed in demo mode.*

## Next goals

The basic flow of a minimal finance assistant is in place. Next, I plan to try it with real assets and refine the following experience.

- Request asset valuations and portfolio checks through chat
- See which features ran and the basis for each calculation
- Ask when information is missing, and report failed tasks separately
- Check the date and source of related news
- Connect everything on the local screen, from the chat request to the execution steps and report

For example, asking "Evaluate my portfolio" loads the balance and shows a valuation report. The experience is not polished yet.

Later, I want to expand into stock analysis, fair-value comparisons under stated assumptions, and tracking changes since the last check. At first, Finiy provides analysis and suggestions only and does not place real orders. Deployment for other users is also deferred to a later stage.

## Data and privacy

Real asset information and personal financial records are managed locally and are not uploaded to the repository. Development and testing use synthetic data that is clearly separate from real assets.

Early experiments with external AI use synthetic data only and are carried out without additional payment. Sending real asset information to external services or linking accounts requires separate confirmation. Even when running locally, using an external service may send information, and this distinction is kept clear.

The project direction and stage-by-stage progress are in the [development plan](docs/architecture.md), and setup, running, and implementation details are in the [development guide](docs/development.md). These documents are written in Korean.

## License

Released under the [MIT License](LICENSE). You may use, modify, and distribute it freely as long as the copyright notice is kept. The software is provided without warranty of any kind.
