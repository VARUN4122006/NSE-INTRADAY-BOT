 Trading Bot 3.0: An AI-Powered Algorithmic Trading System
 Trading Bot is a sophisticated, event-driven, and modular algorithmic trading application designed for the Indian stock market (NIFTY 50). It leverages modern AI, including Large Language Models (LLMs) and Retrieval-Augmented Generation (RAG), to make intelligent, data-driven trading decisions.

Key Features
Automated F&O Trading: Analyzes market data and executes F&O orders through the Groww Trade API.

Multi-Strategy Framework: Comes with a library of over 10 pre-built trading strategies, from classic trend-following (Supertrend, MACD) to advanced reversal and volatility-based strategies.

AI-Powered Strategy Selection: Utilizes Google's Gemini LLM to analyze real-time market conditions (VIX, IV, economic events) and select the most suitable trading strategy for the day.

Retrieval-Augmented Generation (RAG): The bot's decision-making is enhanced by a RAG pipeline that retrieves historical performance data from its own trade logs, providing the AI with data-driven context. I have not added this rag_service.py to this code repository, but you can build your own RAG logic, placeholders are kept for you. In case you want to run the bot without this file, keep rag_usage flag in config.yaml as false. PS. I want to keep my RAG logic personal. 

Natural Language Prompting: Allows the user to provide a natural language prompt (e.g., "market looks choppy, prefer breakout strategies") at startup, which the AI considers during strategy selection.

Dynamic Strategy Reassessment: If no trade signal is generated for a configurable period, the bot automatically re-evaluates market conditions and can switch to a more appropriate strategy mid-day.

Real-Time Sentiment Analysis: Fetches and analyzes the latest financial news using the News API and TextBlob to determine market sentiment, from "Very Bearish" to "Very Bullish".

Economic Event Awareness: Scrapes data on upcoming economic events (e.g., Fed and RBI meetings) to factor into its market condition analysis.

Paper Trading Mode: Includes a fully-featured paper trading mode to test strategies and bot performance without risking real capital.

Automated Email Reporting: Sends detailed daily and monthly performance reports via email, segregating live and paper trade P&L.

Architecture Overview
The application is built on a modular, agent-based architecture designed for scalability and resilience.

Orchestrator (trading_bot.py): The central brain of the application. It manages the main event loop, state transitions (e.g., AWAITING_SIGNAL, IN_POSITION), and coordinates all other agents.

Agents (agents.py):

OrderExecutionAgent: Handles order placement, sizing, and communication with the Groww API.

PositionManagementAgent: Manages active trades, applying stop-loss, trailing stop-loss, and other risk management rules.

Intelligence Layer:

langgraph_agent.py: Interfaces with the Gemini LLM to select strategies.

sentiment_agent.py: Fetches and analyzes news to determine market sentiment.

market_context.py: Identifies current market conditions (VIX, IV, etc.).

rag_service.py: The RAG engine that retrieves historical performance from logs to augment the AI's prompts.

Strategy & Indicators:

strategy_factory.py: A library of all trading strategies.

indicator_calculator.py & indicators.py: Calculate all necessary technical indicators.

Reporting & Persistence:

reporting.py: Manages the generation and emailing of performance reports.

output/: Directory where trade logs and backtest results are stored.

Setup and Installation
Prerequisites
Python: Python 3.9 or higher.

TA-Lib: The TA-Lib library must be installed on your system before you can install the Python wrapper. This is a critical step.

macOS (using Homebrew):

brew install ta-lib

Ubuntu/Debian:

sudo apt-get install -y ta-lib-dev

Windows:
Download ta-lib-0.4.0-msvc.zip from SourceForge, unzip it to C:\ta-lib, and then install the Python wrapper.

Installation Steps
Clone the Repository:

git clone https://github.com/zackakshayy/zAck_trading_bot.git
cd zAck_trading_bot

Create and Activate a Virtual Environment:

# For macOS/Linux
python3 -m venv trade_bot
source trade_bot/bin/activate

# For Windows
python -m venv trade_bot
trade_bot\Scripts\activate

Install Dependencies:
Install all the required Python libraries using the requirements.txt file.

pip install -r requirements.txt

Configure the Bot (config.yaml):
Create a config.yaml file in the root directory. Use the following template and fill in your details. Do not commit this file to GitHub.

groww:
  api_key: ${GROWW_API_KEY}
  api_secret: ${GROWW_API_SECRET}
  access_token: ${GROWW_ACCESS_TOKEN}

google_api:
  api_key: "YOUR_GOOGLE_GEMINI_API_KEY"

news_api:
  api_key: "YOUR_NEWSAPI_API_KEY"

email_settings:
  send_daily_report: true
  smtp_server: "smtp.gmail.com"
  smtp_port: 587
  sender_email: "your_email@gmail.com"
  sender_password: "YOUR_GMAIL_APP_PASSWORD" # Use an App Password for security
  receiver_email: "receiver_email@example.com"

trading_flags:
  underlying_instrument: "NIFTY 50"
  chart_timeframe: "5minute"
  product_type: "MIS" # or "NRML"
  order_variety: "REGULAR"
  risk_per_trade_percent: 1.0 # e.g., 1% of capital
  stop_loss_percent: 15.0 # 15% stop-loss on the option premium
  max_trades_per_day: 5
  paper_trading: true # Set to false for live trading
  enable_gemini_loss_analysis: true
  enable_natural_language_prompt: true
  strategy_reassessment_period_minutes: 60
  use_rag: false
  rag_min_trading_days: 5

How to Run
Activate Your Virtual Environment:

source trade_bot/bin/activate

Run the Main Bot Script:

python trading_bot.py

Groww Authentication:
Set `GROWW_API_KEY` and `GROWW_API_SECRET` in `.env`. The bot generates and
validates a daily access token in memory at startup; it does not write tokens
to `.env`, logs, or console output. Set `GROWW_AUTH_MODE=api_key_secret` for
Groww API key/secret credentials, or `totp` only for a TOTP token and its
TOTP seed. These are distinct credential types.

Groww live market quotes
------------------------
For live Groww market data, the SDK session is generated from the credentials
in `.env`; a valid `GROWW_ACCESS_TOKEN` is optional and is never persisted by
the application. Do not commit credentials.

The bot creates its Groww SDK session automatically. For an SDK smoke check:

```python
from groww_interface import get_groww_client, resolve_fno_symbol

groww = get_groww_client()
config = {"groww": {"fno_contract": {"underlying": "NIFTY"}}}
contract = resolve_fno_symbol(groww, config)
quote = groww.get_quote(
    exchange=groww.EXCHANGE_NSE,
    segment=groww.SEGMENT_FNO,
    trading_symbol=contract.trading_symbol,
)
```

For a live smoke check, set Groww credentials in `.env` and run
`python _test_groww_live.py` from `ml-service`. If `GROWW_FNO_SYMBOL` is empty,
the smoke test uses `groww.fno_contract.underlying` from `config.yaml` and
chooses the nearest expiry contract.

Read-only market data
---------------------
Groww is configured as a market-data source only. The SDK client exposes
quote, LTP, OHLC, instrument, and historical-candle reads; attempts to place,
modify, or cancel Groww orders raise `GrowwOrderBlockedError` before a request
can be sent. Groww account positions, margins, and order-book reads are also
disabled. Paper orders and positions must be handled by the virtual broker.

`GrowwMarketDataClient` provides `get_ltp`, `get_quote`, `get_ohlc`,
`get_option_chain`, and `get_historical_candles`. `GrowwPollingFeed` polls
quotes in bounded batches, rate-limits requests, and reports `LIVE`, `DELAYED`,
`CLOSED`, or `MOCK` status. `CLOSED` retains the last known quote and attempts
to load the latest daily candle if no quote is cached. Weekends, exchange
hours, and stale trade timestamps are considered; a stale prior-day quote
during regular hours is treated as a market holiday/closed market.

The installed Groww SDK's `GrowwFeed` writes generated socket authentication
material to credential files. To keep authentication material memory-only,
this service uses rate-limited REST polling rather than that SDK feed.

Set `market_data.mode: mock` in `config.yaml` to replay the most recent
historical candles instead of polling. `mock_lookback_days` and
`mock_interval` control the replay window and candle interval. Mock mode needs
historical candles to be available from Groww; it reports an error instead of
silently inventing prices when no candles can be loaded.

Disclaimer
This software is provided for educational and experimental purposes only. Algorithmic trading involves substantial risk and is not suitable for all investors. The authors and contributors are not responsible for any financial losses incurred through the use of this software. Always test thoroughly in paper trading mode before deploying with real capital.
