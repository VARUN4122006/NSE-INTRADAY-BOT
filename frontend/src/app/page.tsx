"use client";

import { FormEvent, ReactNode, useCallback, useEffect, useRef, useState } from "react";

type Tab = "Market" | "Chart" | "Paper" | "Portfolio" | "Strategy" | "Options" | "Settings";
type Wallet = {
  balance: number;
  startingCapital: number;
  blockedMargin: number;
  realizedPnL: number;
  unrealizedPnL: number;
  dayRealizedPnL: number;
  tradingHalted: boolean;
  riskHalted: boolean;
};
type Position = {
  id: string;
  symbol: string;
  quantity: number;
  entryPrice: number;
  currentPrice: number;
  stopLoss?: number | null;
  target?: number | null;
};
type PaperOrder = {
  id: string;
  symbol: string;
  side: "BUY" | "SELL";
  orderType: "MARKET" | "LIMIT";
  quantity: number;
  price: number;
  status: "PENDING" | "EXECUTED" | "CANCELLED" | "REJECTED";
  createdAt: string;
};
type Trade = {
  id: string;
  symbol: string;
  side: "BUY" | "SELL";
  quantity: number;
  price: number;
  profitLoss: number;
  charges: number;
  createdAt: string;
};
type PaperSnapshot = {
  tradingMode: "PAPER";
  quoteSource: "MOCK" | "LIVE";
  wallet: Wallet;
  orders: PaperOrder[];
  positions: Position[];
  trades: Trade[];
  pnlHistory: Array<{ date: string; dailyPnL: number; cumulativePnL: number }>;
};
type MarketQuote = {
  symbol: string;
  price: number;
  change: number;
  changePercent: number;
  source: "MOCK" | "LIVE" | "DELAYED" | "CLOSED";
};
type GrowwHolding = {
  isin?: string;
  trading_symbol: string;
  quantity: number;
  average_price: number;
};
type GrowwPosition = {
  trading_symbol: string;
  segment: string;
  quantity: number;
  net_price?: number;
  realised_pnl?: number;
};
type GrowwAccountSnapshot = {
  source: "LIVE";
  fetched_at: string;
  holdings: GrowwHolding[];
  positions: GrowwPosition[];
  margins: {
    clear_cash: number;
    net_margin_used: number;
    collateral_used: number;
    collateral_available: number;
    brokerage_and_charges: number;
  };
};
type BotStatus = {
  running: boolean;
  status: string;
  strategy: string;
  symbol: string;
  signal_only: boolean;
  paper_only: boolean;
  latest_signals: Array<{
    strategy: string;
    symbol: string;
    action: "BUY" | "SELL" | "EXIT" | "HOLD";
    reason: string;
    confidence: number;
    executed: boolean;
    timestamp: string;
  }>;
  latest_indicators: Record<string, number | null>;
};

const BACKEND_URL = (process.env.NEXT_PUBLIC_BACKEND_URL || "http://localhost:5000").replace(/\/$/, "");
const ML_URL = (process.env.NEXT_PUBLIC_ML_URL || "http://localhost:8000").replace(/\/$/, "");

const tabs: Tab[] = ["Market", "Chart", "Paper", "Portfolio", "Strategy", "Options", "Settings"];
const currency = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 2 });

function cls(...values: Array<string | false | null | undefined>) {
  return values.filter(Boolean).join(" ");
}

function sparkline(values: number[]) {
  if (!values.length) return "";
  const width = 100;
  const height = 32;
  const min = Math.min(...values);
  const max = Math.max(...values);
  const range = max - min || 1;
  return values.map((value, index) => {
    const x = (index / Math.max(values.length - 1, 1)) * width;
    const y = height - ((value - min) / range) * height;
    return `${x},${y}`;
  }).join(" ");
}

export default function Dashboard() {
  const [tab, setTab] = useState<Tab>("Market");
  const [token, setToken] = useState(() =>
    typeof window === "undefined" ? "" : localStorage.getItem("tradesim_token") || ""
  );
  const [loginEmail, setLoginEmail] = useState("");
  const [loginPassword, setLoginPassword] = useState("");
  const [loginName, setLoginName] = useState("");
  const [creatingAccount, setCreatingAccount] = useState(false);
  const [paper, setPaper] = useState<PaperSnapshot | null>(null);
  const [quotes, setQuotes] = useState<MarketQuote[]>([]);
  const [growwAccount, setGrowwAccount] = useState<GrowwAccountSnapshot | null>(null);
  const [growwAccountError, setGrowwAccountError] = useState("");
  const [growwAccountLoading, setGrowwAccountLoading] = useState(false);
  const [bot, setBot] = useState<BotStatus | null>(null);
  const [error, setError] = useState("");
  const [quoteError, setQuoteError] = useState("");
  const [optionChainError, setOptionChainError] = useState("");
  const [toast, setToast] = useState("");
  const [killSwitch, setKillSwitch] = useState(false);
  const [backtest, setBacktest] = useState<{ strategy: string; win_rate_pct: number } | null>(null);
  const [optionChain, setOptionChain] = useState<Array<{ strike: number; option_type: string; last_price: number; oi: number; iv?: number }>>([]);
  const [order, setOrder] = useState({
    symbol: "TCS",
    side: "BUY" as "BUY" | "SELL",
    quantity: "1",
    orderType: "MARKET" as "MARKET" | "LIMIT",
    limitPrice: "",
    stopLoss: "",
    target: "",
  });
  const streamAbort = useRef<AbortController | null>(null);

  const authHeaders = useCallback(() => ({
    "Content-Type": "application/json",
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
  }), [token]);

  const notify = useCallback((message: string) => {
    setToast(message);
    window.setTimeout(() => setToast(""), 3500);
  }, []);

  const loadQuotes = useCallback(async () => {
    try {
      const response = await fetch(`${BACKEND_URL}/api/market/quotes`);
      const payload = await response.json().catch(() => null);
      if (!response.ok) {
        throw new Error(payload?.message || payload?.detail || "Market quotes unavailable");
      }
      const nextQuotes = Array.isArray(payload?.data) ? payload.data : [];
      setQuotes(nextQuotes);
      setQuoteError(nextQuotes.length ? "" : "Groww returned no market quotes.");
    } catch (cause) {
      setQuotes([]);
      setQuoteError(cause instanceof Error ? cause.message : "Market quotes unavailable");
    }
  }, []);

  const loadBot = useCallback(async () => {
    try {
      const response = await fetch(`${ML_URL}/bot/status`);
      if (!response.ok) return;
      setBot(await response.json());
    } catch {
      setBot(null);
    }
  }, []);

  const loadGrowwAccount = useCallback(async () => {
    if (!token) {
      setGrowwAccount(null);
      setGrowwAccountError("Sign in to view your live Groww account.");
      return;
    }

    setGrowwAccountLoading(true);
    try {
      const response = await fetch(`${ML_URL}/account/portfolio`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      const payload: unknown = await response.json().catch(() => null);
      if (!response.ok) {
        const detail = payload && typeof payload === "object" && "detail" in payload
          ? payload.detail
          : null;
        throw new Error(typeof detail === "string" ? detail : "Groww account data unavailable.");
      }
      if (
        !payload ||
        typeof payload !== "object" ||
        !("source" in payload) ||
        payload.source !== "LIVE" ||
        !("holdings" in payload) ||
        !Array.isArray(payload.holdings) ||
        !("positions" in payload) ||
        !Array.isArray(payload.positions) ||
        !("margins" in payload) ||
        !payload.margins ||
        typeof payload.margins !== "object"
      ) {
        throw new Error("Groww returned an unexpected account response.");
      }
      setGrowwAccount(payload as GrowwAccountSnapshot);
      setGrowwAccountError("");
    } catch (cause) {
      setGrowwAccount(null);
      setGrowwAccountError(cause instanceof Error ? cause.message : "Groww account data unavailable.");
    } finally {
      setGrowwAccountLoading(false);
    }
  }, [token]);

  useEffect(() => {
    const initialLoad = window.setTimeout(() => {
      void Promise.all([loadQuotes(), loadBot()]);
    }, 0);
    const quoteTimer = window.setInterval(() => void loadQuotes(), 3000);
    const botTimer = window.setInterval(() => void loadBot(), 3000);
    return () => {
      window.clearTimeout(initialLoad);
      window.clearInterval(quoteTimer);
      window.clearInterval(botTimer);
    };
  }, [loadQuotes, loadBot]);

  useEffect(() => {
    if (tab !== "Portfolio") return;
    const initialLoad = window.setTimeout(() => void loadGrowwAccount(), 0);
    const accountTimer = window.setInterval(() => void loadGrowwAccount(), 15000);
    return () => {
      window.clearTimeout(initialLoad);
      window.clearInterval(accountTimer);
    };
  }, [tab, loadGrowwAccount]);

  useEffect(() => {
    streamAbort.current?.abort();
    if (!token) {
      return;
    }
    const controller = new AbortController();
    streamAbort.current = controller;
    const run = async () => {
      try {
        const response = await fetch(`${BACKEND_URL}/api/paper-trading/events`, {
          headers: { Authorization: `Bearer ${token}` },
          signal: controller.signal,
        });
        if (!response.ok || !response.body) throw new Error("Paper stream unavailable");
        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";
        while (!controller.signal.aborted) {
          const { done, value } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });
          const messages = buffer.split("\n\n");
          buffer = messages.pop() || "";
          for (const message of messages) {
            if (!message.startsWith("event: snapshot")) continue;
            const line = message.split("\n").find((item) => item.startsWith("data: "));
            if (line) {
              setPaper(JSON.parse(line.slice(6)) as PaperSnapshot);
              setError("");
            }
          }
        }
      } catch (cause) {
        if (!controller.signal.aborted) setError(cause instanceof Error ? cause.message : "Realtime unavailable");
      }
    };
    void run();
    return () => controller.abort();
  }, [token]);

  const loginToBackend = (event: FormEvent) => {
    event.preventDefault();
    void (async () => {
      try {
        const credentials = { email: loginEmail, password: loginPassword };
        if (creatingAccount) {
          const registration = await fetch(`${BACKEND_URL}/api/auth/register`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ ...credentials, fullName: loginName }),
          });
          const registrationPayload = await registration.json();
          if (!registration.ok) {
            throw new Error(registrationPayload.message || "Account creation failed");
          }
        }
        const response = await fetch(`${BACKEND_URL}/api/auth/login`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(credentials),
        });
        const payload = await response.json();
        if (!response.ok || !payload.data?.token) {
          throw new Error(payload.message || "Backend sign-in failed");
        }
        localStorage.setItem("tradesim_token", payload.data.token);
        setToken(payload.data.token);
        setLoginPassword("");
        notify("Backend session connected");
      } catch (cause) {
        notify(cause instanceof Error ? cause.message : "Backend sign-in failed");
      }
    })();
  };

  const signOut = () => {
    void (async () => {
      let message = "Backend session cleared";
      try {
        const response = await fetch(`${ML_URL}/bot/stop`, {
          method: "POST",
          headers: { Authorization: `Bearer ${token}` },
        });
        if (!response.ok) message = "Session cleared; runner stop was not confirmed";
      } catch {
        message = "Session cleared; ML service could not be reached to stop the runner";
      }
      localStorage.removeItem("tradesim_token");
      setToken("");
      setPaper(null);
      notify(message);
    })();
  };

  const postPaper = async (path: string, body?: object) => {
    if (!token) {
      notify("Add a backend session token in Settings");
      return null;
    }
    const response = await fetch(`${BACKEND_URL}${path}`, {
      method: "POST",
      headers: authHeaders(),
      body: body ? JSON.stringify(body) : undefined,
    });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.message || "Paper request failed");
    return payload.data;
  };

  function placePaperOrder(event: FormEvent) {
    event.preventDefault();
    void (async () => {
      try {
        const payload = {
          symbol: order.symbol,
          side: order.side,
          quantity: Number(order.quantity),
          orderType: order.orderType,
          ...(order.orderType === "LIMIT" ? { limitPrice: Number(order.limitPrice) } : {}),
          ...(order.stopLoss ? { stopLoss: Number(order.stopLoss) } : {}),
          ...(order.target ? { target: Number(order.target) } : {}),
        };
        const result = await postPaper("/api/paper-trading/orders", payload);
        notify(result ? "Paper order submitted" : "Paper order not submitted");
      } catch (cause) {
        notify(cause instanceof Error ? cause.message : "Paper order failed");
      }
    })();
  }

  const closePosition = async (positionId: string) => {
    try {
      await postPaper(`/api/paper-trading/positions/${positionId}/close`, {});
      notify("Paper position closed");
    } catch (cause) {
      notify(cause instanceof Error ? cause.message : "Close failed");
    }
  };

  const toggleKillSwitch = async () => {
    const enabled = !killSwitch;
    try {
      await postPaper("/api/paper-trading/kill-switch", { enabled });
      setKillSwitch(enabled);
      notify(enabled ? "Trading kill switch enabled" : "Trading resumed");
    } catch (cause) {
      notify(cause instanceof Error ? cause.message : "Kill switch failed");
    }
  };

  const resetWallet = async () => {
    if (!window.confirm("Reset all paper wallet, orders, positions, and trades?")) return;
    try {
      await postPaper("/api/paper-trading/reset-wallet", {});
      notify("Paper wallet reset");
    } catch (cause) {
      notify(cause instanceof Error ? cause.message : "Reset failed");
    }
  };

  const botAction = async (action: "start" | "stop") => {
    try {
      if (!token) throw new Error("Sign in to the backend in Settings first");
      const response = await fetch(`${ML_URL}/bot/${action}`, {
        method: "POST",
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!response.ok) {
        const payload = await response.json().catch(() => null);
        throw new Error(payload?.detail || `Could not ${action} strategy runner`);
      }
      setBot(await response.json());
      notify(action === "start" ? "Strategy runner started" : "Strategy runner stopped");
    } catch (cause) {
      notify(cause instanceof Error ? cause.message : "Runner control failed");
    }
  };

  const runBacktest = async () => {
    try {
      const to = new Date();
      const from = new Date(to);
      from.setMonth(from.getMonth() - 1);
      const response = await fetch(`${ML_URL}/backtest`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          strategy: bot?.strategy || "Gemini_Default",
          from_date: from.toISOString().slice(0, 10),
          to_date: to.toISOString().slice(0, 10),
        }),
      });
      if (!response.ok) throw new Error("Backtest unavailable");
      setBacktest(await response.json());
      notify("Backtest complete");
    } catch (cause) {
      notify(cause instanceof Error ? cause.message : "Backtest failed");
    }
  };

  useEffect(() => {
    if (tab !== "Options") return;
    const loadChain = async () => {
      try {
        const response = await fetch(`${ML_URL}/option-chain?underlying=NIFTY`);
        const payload = await response.json().catch(() => null);
        if (!response.ok) {
          throw new Error(payload?.detail || "Option-chain data unavailable.");
        }
        setOptionChain(payload.chain || []);
        setOptionChainError("");
      } catch (cause) {
        setOptionChain([]);
        setOptionChainError(cause instanceof Error ? cause.message : "Option-chain data unavailable.");
      }
    };
    void loadChain();
  }, [tab]);

  const watchlist = quotes;
  const marketSource = quotes[0]?.source || (quoteError ? "UNAVAILABLE" : "CONNECTING");

  const equity = paper?.pnlHistory.map((item) => item.cumulativePnL + (paper.wallet.startingCapital)) || [];

  return (
    <main className="dashboard-shell">
      <div className="paper-banner">PAPER TRADING · VIRTUAL MONEY ONLY · NO REAL ORDERS</div>
      {toast && <div className="toast">{toast}</div>}
      <header className="topbar">
        <div>
          <div className="brand">TradeSim <span>AI</span></div>
          <div className="market-status">
                <i className={cls(marketSource === "LIVE" ? "live" : "mock")} />
                {marketSource}
          </div>
        </div>
        <nav>
          {tabs.map((item) => (
            <button key={item} className={tab === item ? "active" : ""} onClick={() => setTab(item)}>
              {item}
            </button>
          ))}
        </nav>
      </header>

      {error && <div className="error-banner">{error}</div>}

      {tab === "Market" && (
        <section className="grid-main">
          <div className="panel watchlist">
            <div className="panel-head"><h2>Live Market</h2><span>{marketSource} data</span></div>
            <div className="watch-head"><b>Symbol</b><b>LTP</b><b>Change</b><b>Trend</b></div>
            {watchlist.length ? watchlist.map((quote) => (
              <button className="watch-row" key={quote.symbol} onClick={() => setOrder((value) => ({ ...value, symbol: quote.symbol }))}>
                <div><strong>{quote.symbol}</strong><small>{quote.source}</small></div>
                <strong>{currency.format(quote.price)}</strong>
                <span className={quote.change >= 0 ? "positive" : "negative"}>
                  {quote.change >= 0 ? "+" : ""}{quote.changePercent.toFixed(2)}%
                </span>
                <svg viewBox="0 0 100 32" aria-label={`${quote.symbol} sparkline`}>
                  <polyline points={sparkline([quote.price - quote.change, quote.price - quote.change * 0.4, quote.price - quote.change * 0.7, quote.price])} />
                </svg>
              </button>
            )) : <EmptyState title={quoteError ? "Market data unavailable" : "Loading market data"} detail={quoteError || "Waiting for Groww quotes."} />}
          </div>
          <div className="panel summary-grid">
            <Metric label="Balance" value={currency.format(paper?.wallet.balance || 100000)} />
            <Metric label="Day P&L" value={currency.format(paper?.wallet.dayRealizedPnL || 0)} positive={(paper?.wallet.dayRealizedPnL || 0) >= 0} />
            <Metric label="Unrealized" value={currency.format(paper?.wallet.unrealizedPnL || 0)} positive={(paper?.wallet.unrealizedPnL || 0) >= 0} />
            <Metric label="Open positions" value={String(paper?.positions.length || 0)} />
          </div>
        </section>
      )}

      {tab === "Chart" && (
        <section className="panel chart-panel">
          <div className="panel-head"><h2>{order.symbol} Candles</h2><span>Indicator overlays</span></div>
          <svg className="candles" viewBox="0 0 1000 420" preserveAspectRatio="none">
            {[80, 160, 240, 320, 400].map((y) => <line key={y} x1="0" x2="1000" y1={y} y2={y} className="gridline" />)}
            {Array.from({ length: 28 }).map((_, index) => {
              const close = 260 + Math.sin(index * 0.7) * 44 + index * 2;
              const open = close - Math.sin(index * 1.3) * 18;
              const x = 30 + index * 34;
              const y = Math.min(open, close);
              return <g key={index}><line x1={x} x2={x} y1={y - 18} y2={y + 32} className={close >= open ? "candle-up" : "candle-down"} /><rect x={x - 8} y={y} width="16" height={Math.max(8, Math.abs(close - open))} rx="2" className={close >= open ? "candle-up" : "candle-down"} /></g>;
            })}
          </svg>
          <div className="indicator-strip">
            {Object.entries(bot?.latest_indicators || {}).map(([key, value]) => <span key={key}>{key.toUpperCase()} <b>{value == null ? "—" : value.toFixed(2)}</b></span>)}
          </div>
        </section>
      )}

      {tab === "Paper" && (
        <section className="paper-layout">
          <form className="panel order-ticket" onSubmit={placePaperOrder}>
            <div className="panel-head"><h2>Paper Order</h2><span>Virtual execution</span></div>
            <label>Symbol<input value={order.symbol} onChange={(event) => setOrder({ ...order, symbol: event.target.value.toUpperCase() })} /></label>
            <div className="form-grid">
              <label>Side<select value={order.side} onChange={(event) => setOrder({ ...order, side: event.target.value as "BUY" | "SELL" })}><option>BUY</option><option>SELL</option></select></label>
              <label>Quantity<input type="number" min="1" value={order.quantity} onChange={(event) => setOrder({ ...order, quantity: event.target.value })} /></label>
              <label>Type<select value={order.orderType} onChange={(event) => setOrder({ ...order, orderType: event.target.value as "MARKET" | "LIMIT" })}><option>MARKET</option><option>LIMIT</option></select></label>
              {order.orderType === "LIMIT" && <label>Limit price<input type="number" value={order.limitPrice} onChange={(event) => setOrder({ ...order, limitPrice: event.target.value })} /></label>}
              <label>Stop loss<input type="number" value={order.stopLoss} onChange={(event) => setOrder({ ...order, stopLoss: event.target.value })} /></label>
              <label>Target<input type="number" value={order.target} onChange={(event) => setOrder({ ...order, target: event.target.value })} /></label>
            </div>
            <button className={cls("submit-order", order.side === "SELL" && "sell")} type="submit">Place virtual {order.side}</button>
          </form>
          <div className="panel positions">
            <div className="panel-head"><h2>Open Positions</h2><span>{paper?.positions.length || 0} open</span></div>
            <Table headers={["Symbol", "Qty", "Entry", "LTP", "P&L", ""]} rows={(paper?.positions || []).map((position) => [
              position.symbol,
              position.quantity,
              currency.format(position.entryPrice),
              currency.format(position.currentPrice),
              <span key={position.id} className={(position.currentPrice - position.entryPrice) * position.quantity >= 0 ? "positive" : "negative"}>{currency.format((position.currentPrice - position.entryPrice) * position.quantity)}</span>,
              <button key={`${position.id}-close`} className="small-button" onClick={() => void closePosition(position.id)}>Close</button>,
            ])} empty="No open positions" />
          </div>
          <div className="panel orders">
            <div className="panel-head"><h2>Orders & Trades</h2><span>Latest activity</span></div>
            <Table headers={["Symbol", "Side", "Qty", "Price", "Status"]} rows={(paper?.orders || []).slice(0, 20).map((item) => [item.symbol, item.side, item.quantity, currency.format(item.price), item.status])} empty="No paper orders" />
          </div>
        </section>
      )}

      {tab === "Portfolio" && (
        <section className="grid-main portfolio">
          <div className="panel">
            <div className="panel-head"><h2>Groww Live Account</h2><span>{growwAccount ? `LIVE · Updated ${new Date(growwAccount.fetched_at).toLocaleTimeString("en-IN")}` : growwAccountLoading ? "Connecting" : "Unavailable"} · read-only</span></div>
            {growwAccountError ? (
              <EmptyState title="Groww account data unavailable" detail={growwAccountError} />
            ) : growwAccount ? (
              <>
                <div className="summary-grid account-summary">
                  <Metric label="Clear cash" value={currency.format(growwAccount.margins.clear_cash)} />
                  <Metric label="Margin used" value={currency.format(growwAccount.margins.net_margin_used)} />
                  <Metric label="Collateral available" value={currency.format(growwAccount.margins.collateral_available)} />
                  <Metric label="Collateral used" value={currency.format(growwAccount.margins.collateral_used)} />
                </div>
                <div className="account-data-grid">
                  <div>
                    <h3>Holdings · {growwAccount.holdings.length}</h3>
                    <Table
                      headers={["Symbol", "Quantity", "Average price", "ISIN"]}
                      rows={growwAccount.holdings.map((holding) => [
                        holding.trading_symbol,
                        holding.quantity,
                        currency.format(holding.average_price),
                        holding.isin || "—",
                      ])}
                      empty="No Groww holdings"
                    />
                  </div>
                  <div>
                    <h3>Positions · {growwAccount.positions.length}</h3>
                    <Table
                      headers={["Symbol", "Segment", "Net quantity", "Net price", "Realized P&L"]}
                      rows={growwAccount.positions.map((position) => [
                        position.trading_symbol,
                        position.segment,
                        position.quantity,
                        position.net_price != null ? currency.format(position.net_price) : "—",
                        position.realised_pnl != null ? currency.format(position.realised_pnl) : "—",
                      ])}
                      empty="No Groww positions"
                    />
                  </div>
                </div>
              </>
            ) : (
              <EmptyState title={growwAccountLoading ? "Loading Groww account" : "Groww account not loaded"} detail="Sign in to load live holdings, positions, and margins." />
            )}
          </div>
          <div className="panel">
            <div className="panel-head"><h2>Paper Trading Wallet</h2><span>Virtual only</span></div>
            <div className="summary-grid">
              <Metric label="Balance" value={currency.format(paper?.wallet.balance || 100000)} />
              <Metric label="Margin used" value={currency.format(paper?.wallet.blockedMargin || 0)} />
              <Metric label="Realized P&L" value={currency.format(paper?.wallet.realizedPnL || 0)} positive={(paper?.wallet.realizedPnL || 0) >= 0} />
              <Metric label="Total P&L" value={currency.format((paper?.wallet.realizedPnL || 0) + (paper?.wallet.unrealizedPnL || 0))} positive={(paper?.wallet.realizedPnL || 0) + (paper?.wallet.unrealizedPnL || 0) >= 0} />
            </div>
          </div>
          <div className="panel equity">
            <div className="panel-head"><h2>Equity Curve</h2><span>P&L history</span></div>
            {equity.length ? <svg viewBox="0 0 1000 260"><polyline points={sparkline(equity)} /></svg> : <EmptyState title="No P&L history" detail="Trades will appear here after fills." />}
          </div>
          <div className="panel">
            <div className="panel-head"><h2>Trade History</h2><span>{paper?.trades.length || 0} trades</span></div>
            <Table headers={["Symbol", "Side", "Qty", "Price", "P&L"]} rows={(paper?.trades || []).slice(0, 50).map((trade) => [trade.symbol, trade.side, trade.quantity, currency.format(trade.price), <span key={trade.id} className={trade.profitLoss >= 0 ? "positive" : "negative"}>{currency.format(trade.profitLoss)}</span>])} empty="No completed trades" />
          </div>
        </section>
      )}

      {tab === "Strategy" && (
        <section className="grid-main strategy">
          <div className="panel runner">
            <div className="panel-head"><h2>Strategy Runner</h2><span className={bot?.running && bot.status === "LIVE" ? "positive" : "muted"}>{bot?.running ? bot.status : "STOPPED"}</span></div>
            <p><b>Strategy:</b> {bot?.strategy || "Gemini_Default"}</p>
            <p><b>Symbol:</b> {bot?.symbol || "NIFTY 50"}</p>
            <p><b>Mode:</b> {bot?.signal_only ? "SIGNAL ONLY" : "PAPER EXECUTION"}</p>
            <div className="button-row">
              <button className="submit-order" onClick={() => void botAction("start")} disabled={bot?.running}>Start bot</button>
              <button className="secondary" onClick={() => void botAction("stop")} disabled={!bot?.running}>Stop bot</button>
              <button className="secondary" onClick={() => void runBacktest}>Run backtest</button>
            </div>
            {backtest && <p><b>Last backtest:</b> {backtest.strategy} · Win rate {backtest.win_rate_pct.toFixed(2)}%</p>}
          </div>
          <div className="panel signals">
            <div className="panel-head"><h2>Latest Signals</h2><span>Auditable reasons</span></div>
            {(bot?.latest_signals || []).length ? (bot?.latest_signals || []).map((signal, index) => (
              <div className="signal" key={`${signal.timestamp}-${index}`}><b className={signal.action === "BUY" ? "positive" : signal.action === "SELL" ? "negative" : ""}>{signal.action}</b><div><strong>{signal.strategy}</strong><p>{signal.reason}</p></div><span>{Math.round(signal.confidence * 100)}%</span></div>
            )) : <EmptyState title="No signals yet" detail={bot?.running && bot.status === "CLOSED" ? "The market is closed. Evaluations resume during exchange hours." : bot?.running && bot.status === "DELAYED" ? "Market data is delayed or unavailable; check Groww access and service logs." : "Start the runner or wait for the next evaluation."} />}
          </div>
        </section>
      )}

      {tab === "Options" && (
        <section className="panel">
          <div className="panel-head"><h2>Option Chain</h2><span>Configured FNO contract</span></div>
          <Table
            headers={["Strike", "CE OI", "CE LTP", "IV", "PE LTP", "PE OI"]}
            rows={Array.from(new Set(optionChain.map((row) => row.strike))).sort((a, b) => a - b).map((strike) => {
              const ce = optionChain.find((row) => row.strike === strike && row.option_type === "CE");
              const pe = optionChain.find((row) => row.strike === strike && row.option_type === "PE");
              return [
                strike.toLocaleString("en-IN"),
                ce?.oi ? ce.oi.toLocaleString("en-IN") : "—",
                ce ? currency.format(ce.last_price) : "—",
                ce?.iv != null ? ce.iv.toFixed(2) : "—",
                pe ? currency.format(pe.last_price) : "—",
                pe?.oi ? pe.oi.toLocaleString("en-IN") : "—",
              ];
            })}
            empty={optionChainError || "Option-chain data unavailable or market data is closed."}
          />
        </section>
      )}

      {tab === "Settings" && (
        <section className="settings">
          {token ? (
            <div className="panel">
              <div className="panel-head"><h2>Session</h2><span>Connected</span></div>
              <p className="session-note">Signed in to the paper-trading backend. The dashboard passes this session to the ML runner in memory; no token needs to be copied into the ML .env file.</p>
              <button className="secondary" onClick={signOut}>Sign out / switch account</button>
            </div>
          ) : (
            <form className="panel" onSubmit={loginToBackend}>
              <div className="panel-head"><h2>{creatingAccount ? "Create Account" : "Backend Sign In"}</h2><span>JWT handled automatically</span></div>
              {creatingAccount && <label>Full name<input autoComplete="name" value={loginName} onChange={(event) => setLoginName(event.target.value)} minLength={3} required /></label>}
              <label>Email<input type="email" autoComplete="username" value={loginEmail} onChange={(event) => setLoginEmail(event.target.value)} required /></label>
              <label>Password<input type="password" autoComplete={creatingAccount ? "new-password" : "current-password"} value={loginPassword} onChange={(event) => setLoginPassword(event.target.value)} minLength={8} required /></label>
              <button className="submit-order" type="submit">{creatingAccount ? "Create account & sign in" : "Sign in"}</button>
              <button className="secondary" type="button" onClick={() => setCreatingAccount((value) => !value)}>
                {creatingAccount ? "I already have an account" : "Create a new account"}
              </button>
            </form>
          )}
          <div className="panel">
            <div className="panel-head"><h2>Paper Controls</h2><span>Virtual money only</span></div>
            <button className={cls("secondary", killSwitch && "danger")} onClick={() => void toggleKillSwitch()}>{killSwitch ? "Resume trading" : "Enable kill switch"}</button>
            <button className="danger" onClick={() => void resetWallet}>Reset virtual wallet</button>
          </div>
        </section>
      )}
    </main>
  );
}

function Metric({ label, value, positive }: { label: string; value: string; positive?: boolean }) {
  return <div className="metric"><span>{label}</span><strong className={positive === true ? "positive" : positive === false ? "negative" : ""}>{value}</strong></div>;
}

function Table({ headers, rows, empty }: { headers: string[]; rows: ReactNode[][]; empty: string }) {
  return (
    <div className="table-wrap">
      {rows.length ? (
        <table><thead><tr>{headers.map((header) => <th key={header}>{header}</th>)}</tr></thead><tbody>{rows.map((row, index) => <tr key={index}>{row.map((cell, cellIndex) => <td key={cellIndex}>{cell}</td>)}</tr>)}</tbody></table>
      ) : <EmptyState title={empty} detail="" />}
    </div>
  );
}

function EmptyState({ title, detail }: { title: string; detail: string }) {
  return <div className="empty"><strong>{title}</strong>{detail && <p>{detail}</p>}</div>;
}
