import os
import logging
import datetime
import re
import asyncio
from fastapi import FastAPI, Query, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Any, List, Optional
from dotenv import load_dotenv
import yaml
from groww_interface import DataException, LiveGroww, PaperGroww, create_groww, get_groww_client
from groww_market_data import GrowwMarketDataClient, GrowwPollingFeed, _IST, _market_status
from strategy_runner import StrategyRunner

# Set up logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")

load_dotenv()

app = FastAPI(title="TradeSim AI ML Service", version="1.0.0")

# CORS middleware configuration
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

config_path = os.path.join(os.path.dirname(__file__), "config.yaml")
service_config: dict[str, Any]
try:
    with open(config_path, "r", encoding="utf-8") as config_file:
        loaded_config = yaml.safe_load(config_file) or {}
    if not isinstance(loaded_config, dict):
        raise ValueError("The root value in config.yaml must be a mapping.")
    service_config = loaded_config
except FileNotFoundError:
    service_config = {}

def _substitute_env(config: Any) -> Any:
    if isinstance(config, str):
        return re.sub(
            r"\$\{([A-Z0-9_]+)\}",
            lambda match: os.environ.get(match.group(1), match.group(0)),
            config,
        )
    if isinstance(config, dict):
        return {key: _substitute_env(value) for key, value in config.items()}
    if isinstance(config, list):
        return [_substitute_env(value) for value in config]
    return config


expanded_config = _substitute_env(service_config)
if not isinstance(expanded_config, dict):
    raise TypeError("Expanded application configuration must be a mapping.")
service_config = expanded_config
groww = create_groww(service_config)
is_paper_mode = isinstance(groww, PaperGroww)
if isinstance(groww, LiveGroww):
    groww.profile()
    logging.info("Successfully connected to Groww API.")

from market_condition import MarketConditionIdentifier, EconomicCalendar
from market_trend import MarketTrendAnalyzer

identifier = MarketConditionIdentifier(groww=groww, config=service_config)
calendar = EconomicCalendar()
trend_analyzer = MarketTrendAnalyzer(groww=groww, config=service_config)
strategy_runner = StrategyRunner(groww=groww, config=service_config)
dashboard_feed = GrowwPollingFeed(
    GrowwMarketDataClient(service_config),
    service_config,
)
DASHBOARD_SYMBOLS = [
    "NSE:TCS",
    "NSE:RELIANCE",
    "NSE:INFY",
    "NSE:HDFCBANK",
    "NSE:ICICIBANK",
]


def _groww_api_error(exc: Exception) -> str:
    message = str(exc).casefold()
    if "forbidden" in message or "403" in message:
        return "Groww denied this API request (403). Verify your account and API permissions."
    if "unauthorized" in message or "401" in message:
        return "Groww authentication failed. Verify the credential type, auth mode, and token validity."
    return f"Groww data is unavailable ({type(exc).__name__}). Verify API access and try again."


def _fetch_groww_account_snapshot() -> dict[str, Any]:
    client = get_groww_client(service_config)
    holdings_response = client.get_holdings_for_user(timeout=10)
    positions_response = client.get_positions_for_user(timeout=10)
    margins = client.get_available_margin_details(timeout=10)

    holdings = holdings_response.get("holdings") if isinstance(holdings_response, dict) else None
    positions = positions_response.get("positions") if isinstance(positions_response, dict) else None
    if not isinstance(holdings, list) or not isinstance(positions, list):
        raise DataException("Groww returned an unexpected account portfolio response.")
    if not isinstance(margins, dict):
        raise DataException("Groww returned an unexpected margin response.")

    return {
        "source": "LIVE",
        "fetched_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "holdings": holdings,
        "positions": positions,
        "margins": margins,
    }

class ConditionResponse(BaseModel):
    date: str
    conditions: List[str]

@app.get("/health")
def health_check():
    return {
        "status": "healthy",
        "mode": "paper" if is_paper_mode else "live",
        "paper_only": True,
        "bot": strategy_runner.status(),
        "timestamp": datetime.datetime.now().isoformat()
    }

class BacktestRequest(BaseModel):
    strategy: str = "Gemini_Default"
    from_date: str
    to_date: str

@app.get("/signals")
def get_signals(limit: int = Query(default=50, ge=1, le=500)):
    return {
        "signals": strategy_runner.latest_signals[:limit],
        "running": strategy_runner.running,
        "paper_only": True,
    }

@app.get("/market/quotes")
async def get_market_quotes():
    try:
        quotes_by_symbol = await asyncio.to_thread(
            dashboard_feed.market_data.get_quotes,
            DASHBOARD_SYMBOLS,
        )
    except Exception as exc:
        logging.warning("Dashboard market quote request failed: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail=_groww_api_error(exc)) from exc

    if not quotes_by_symbol:
        raise HTTPException(status_code=503, detail="Groww returned no market quotes.")

    now = datetime.datetime.now(_IST)
    source = _market_status(
        next(iter(quotes_by_symbol.values())),
        now,
        dashboard_feed.stale_after,
    )
    quotes = []
    for symbol, quote in quotes_by_symbol.items():
        price = float(quote["last_price"])
        previous_close = quote.get("ohlc", {}).get("close")
        change = price - float(previous_close) if previous_close is not None else 0.0
        previous_price = price - change
        quotes.append({
            "symbol": symbol.split(":", 1)[-1],
            "price": price,
            "change": change,
            "changePercent": round(change / previous_price * 100, 2) if previous_price else 0.0,
            "source": source,
        })

    return {"data": quotes, "status": source}

@app.get("/account/portfolio")
async def get_groww_account(request: Request):
    authorization = request.headers.get("authorization", "")
    token = (
        authorization[7:].strip()
        if authorization.lower().startswith("bearer ")
        else ""
    )
    if not token or not await asyncio.to_thread(
        strategy_runner.validate_backend_token, token
    ):
        raise HTTPException(
            status_code=401,
            detail="Sign in to the dashboard to view Groww account data.",
        )

    try:
        return await asyncio.to_thread(_fetch_groww_account_snapshot)
    except Exception as exc:
        logging.warning("Groww account data request failed: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail=_groww_api_error(exc)) from exc

@app.get("/indicators")
def get_indicators():
    return {
        "symbol": strategy_runner.symbol,
        "indicators": strategy_runner.latest_indicators,
        "strategy": strategy_runner.strategy_name,
    }

@app.get("/option-chain")
async def get_option_chain(underlying: str = Query(default="NIFTY"), expiry: str | None = None):
    try:
        expiry_date = (
            datetime.datetime.strptime(expiry, "%Y-%m-%d").date()
            if expiry
            else None
        )
        chain = await asyncio.to_thread(
            strategy_runner.market_data.get_option_chain,
            underlying,
            expiry_date,
        )
        return {"underlying": underlying.upper(), "expiry": expiry, "chain": chain}
    except ValueError:
        raise HTTPException(status_code=400, detail="expiry must use YYYY-MM-DD.")
    except Exception as exc:
        logging.warning("Option chain unavailable: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail=_groww_api_error(exc)) from exc

@app.post("/bot/start")
async def start_bot(
    request: Request,
    signal_only: Optional[bool] = Query(default=None),
):
    authorization = request.headers.get("authorization", "")
    token = (
        authorization[7:].strip()
        if authorization.lower().startswith("bearer ")
        else strategy_runner.auth_token
    )
    if not token or not await asyncio.to_thread(
        strategy_runner.validate_backend_token, token
    ):
        raise HTTPException(
            status_code=401,
            detail="Sign in with a backend account before starting the runner.",
        )
    try:
        strategy_runner.set_backend_token(token)
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if signal_only is not None:
        strategy_runner.signal_only = signal_only
    strategy_runner.start()
    return strategy_runner.status()

@app.post("/bot/stop")
async def stop_bot(request: Request):
    authorization = request.headers.get("authorization", "")
    token = (
        authorization[7:].strip()
        if authorization.lower().startswith("bearer ")
        else strategy_runner.auth_token
    )
    if not token:
        raise HTTPException(status_code=401, detail="A backend login is required.")
    if strategy_runner.running:
        if not strategy_runner.owns_backend_token(token):
            raise HTTPException(status_code=403, detail="Only the runner owner can stop it.")
    elif not await asyncio.to_thread(strategy_runner.validate_backend_token, token):
        raise HTTPException(status_code=401, detail="A valid backend login is required.")
    await strategy_runner.stop()
    return strategy_runner.status()

@app.get("/bot/status")
def bot_status():
    return strategy_runner.status()

@app.post("/backtest")
async def run_backtest_endpoint(request: BacktestRequest):
    from backtester import run_backtest

    try:
        from_date = datetime.datetime.strptime(request.from_date, "%Y-%m-%d").date()
        to_date = datetime.datetime.strptime(request.to_date, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(status_code=400, detail="Dates must use YYYY-MM-DD.")
    if from_date > to_date:
        raise HTTPException(status_code=400, detail="from_date must not exceed to_date.")

    try:
        win_rate = await asyncio.to_thread(
            run_backtest,
            groww,
            service_config,
            request.strategy,
            from_date,
            to_date,
        )
    except Exception as exc:
        logging.warning("Backtest failed: %s", type(exc).__name__)
        raise HTTPException(status_code=422, detail="Backtest could not produce results.") from exc

    return {
        "strategy": request.strategy,
        "from_date": request.from_date,
        "to_date": request.to_date,
        "win_rate_pct": win_rate,
        "paper_only": True,
    }

@app.get("/api/conditions", response_model=ConditionResponse)
def get_market_conditions(
    date: str = Query(None, description="Target date in YYYY-MM-DD format. Defaults to today.")
):
    try:
        if date:
            target_date = datetime.datetime.strptime(date, "%Y-%m-%d").date()
        else:
            target_date = datetime.date.today()
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid date format. Use YYYY-MM-DD.")

    conditions_set = identifier.get_conditions_for_date(target_date)
    return ConditionResponse(
        date=target_date.strftime("%Y-%m-%d"),
        conditions=list(conditions_set)
    )

@app.get("/api/calendar")
def get_economic_calendar():
    return {
        "events": calendar.events
    }

@app.get("/api/trend")
async def get_market_trend():
    try:
        trend = await trend_analyzer.get_trend()
        return trend
    except Exception as e:
        logging.error(f"Failed to run trend analysis: {e}")
        raise HTTPException(status_code=500, detail=str(e))

if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv("PORT", 8000))
    uvicorn.run("main:app", host="0.0.0.0", port=port, reload=True)
