# Finiy

[한국어](README.md) | **English**

**A personal finance assistant that helps you understand your assets and prepare your next decision.**

Finiy is a personal finance agent project that ties portfolio management, related news, and stock analysis into one flow. It starts as a tool I use alone on my own computer and aims to grow into an assistant that can take on research and calculations through conversation.

## Motivation

Managing assets means checking holdings and cash, looking up prices and news, and judging what they mean for my portfolio. Each piece of information is easy to find, but gathering it around my own assets is a process that repeats.

Finiy started from the idea of an assistant that connects these steps. The goal is to find the information I need based on my assets and investment rules, show the basis for every calculation, and organize what I need to make a decision.

While building a tool I use myself, I am also exploring which functions an AI should choose and run, and how to verify the results and explain them to the user.

## Finiy features

| Feature | What it does |
|---|---|
| 📊 **Asset dashboard** | See value, gain/loss, and weights at a glance |
| 🗓️ **Daily report** | On request, summarize the latest US trading day: asset change, impact per holding, and gains compared with their peak |
| ✏️ **Balance management** | Import from CSV and review changes before saving |
| ⚖️ **Weight adjustment plan** | Calculate buy and sell quantities to reach target weights |
| 📰 **Prices and news** | Look up prices and news for holdings |
| 📈 **Stock analysis** | Check a stock with charts, rule scores and filed earnings. Warns when a holding falls below its support level |
| 💬 **Chat** | Ask in plain language and the matching feature runs; questions about a company's financials are answered from SEC filings. "Should I sell?" is answered with reasons and share counts from rules I set |

Finiy only calculates and suggests; this is not investment advice. The user places all trades. In past simulations the buy and sell rule scores returned less than holding SPY, so treat them as reference only.

Detailed calculation rules are in [buy/sell scores](docs/done/signal-score-draft.md), [weight adjustment](docs/done/rebalance-draft.md), and [backtest validation](docs/done/backtest-validation-draft.md) (written in Korean).

### How chat answers

1. The AI (Gemini) picks the features that fit the question.
2. The app validates the request and runs it on my computer.
3. For questions about a company's financials, only public annual SEC figures go back to the AI, which then looks up more or answers. Stored asset data, news and prices are never sent.
4. The app checks the numbers and units in the answer against the data and hides the answer if a number is not in it.

A company analysis starts with the latest known closing price. It is not a live price. What was sent to the AI can be viewed on screen for each answer.

### Local interface

The asset overview, balance entry, prices and news, and chat screens are connected to the backend on my computer and read and save real data. The interface targets laptops and desktops and supports light and dark themes.

![Finiy asset dashboard — asset mix and per-holding weights shown with synthetic data](docs/images/dashboard-mockup.png)

*This screenshot was taken with synthetic data during the design mockup stage. The assets, prices, gains, and articles on screen are not real personal holdings or live information. The same screens are now connected to local data, and synthetic data can be viewed in demo mode.*

## Next goals

The basic flow of a minimal finance assistant is in place. Saving a real balance and refreshing prices and news have been checked; the chat report with real assets is still to be checked. While checking it, I plan to refine the following experience.

- Request asset valuations and portfolio checks through chat
- See which features ran and the basis for each calculation
- Ask when information is missing, and report failed tasks separately
- Check the date and source of related news
- Connect everything on the local screen, from the chat request to the execution steps and report

For example, asking "Evaluate my portfolio" loads the balance and shows a valuation report. The experience is not polished yet.

Stock analysis uses SEC-filed earnings to work out how much earnings would have to grow over five years to justify the current price, and compares that with what past companies achieved. It is a reference value, not a buy price or a forecast. Later, I want to expand into tracking changes since the last check. For questions about a company's financials, chat now has an agent loop that reads the results and decides the next step; the next goal is local context storage that carries over earlier conversations and investment rules. At first, Finiy provides analysis and suggestions only and does not place real orders. Deployment for other users is also deferred to a later stage.

## Data and privacy

Real asset information and personal financial records are managed locally and are not uploaded to the repository. Development and testing use synthetic data that is clearly separate from real assets.

Chat uses the free tier of Gemini without additional payment. In the messages the user writes, only numbers that look like amounts or quantities are hidden; the rest is sent to Gemini as written. Sending real asset information to external services or linking accounts requires separate confirmation. Even when running locally, using an external service may send information, and this distinction is kept clear.

The project direction and stage-by-stage progress are in the [development plan](docs/architecture.md), and setup, running, and implementation details are in the [development guide](docs/development.md). These documents are written in Korean.

## License

Released under the [MIT License](LICENSE). You may use, modify, and distribute it freely as long as the copyright notice is kept. The software is provided without warranty of any kind.
