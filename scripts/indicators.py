"""Technical indicator pre-computation — standalone.

Calculates from OHLCV data:
  - MA (5, 10, 20, 60)
  - RSI-14
  - MACD (DIFF, DEA, histogram)
  - KDJ (K, D, J)
  - Bollinger Bands (upper, middle, lower, bandwidth)
  - Fibonacci retracement levels
  - Trend strength (bullish/neutral/bearish)
  - Support / Resistance levels

All pure math — zero API calls, zero LLM tokens.
Results saved alongside quote data for instant consumption by local agent.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger("indicators")

_INDICATOR_FLAGS_PATH = Path(__file__).resolve().parent.parent / "config" / "indicator_flags.json"
_INDICATOR_FLAGS_CACHE: Optional[dict] = None


def _load_indicator_flags() -> dict:
    """Read config/indicator_flags.json (缺省/损坏回退到安全默认)。"""
    global _INDICATOR_FLAGS_CACHE
    if _INDICATOR_FLAGS_CACHE is not None:
        return _INDICATOR_FLAGS_CACHE
    defaults = {"vwap": {"publish": True, "anchor_window": 60}}
    try:
        if _INDICATOR_FLAGS_PATH.exists():
            loaded = json.loads(_INDICATOR_FLAGS_PATH.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                defaults.update(loaded)
    except Exception as e:
        logger.warning("indicator_flags.json 读取失败，用默认值: %s", e)
    _INDICATOR_FLAGS_CACHE = defaults
    return defaults


# ============================================================================
# Data classes
# ============================================================================

@dataclass
class IndicatorResult:
    """Complete technical indicator snapshot for one symbol."""
    symbol: str
    date: str = ""                     # Latest data date
    close: float = 0.0
    # MA
    ma5: float = 0.0
    ma10: float = 0.0
    ma20: float = 0.0
    ma60: float = 0.0
    ma_alignment: str = "unknown"      # bullish / bearish / mixed
    # RSI
    rsi14: float = 50.0
    rsi_signal: str = "neutral"        # overbought / oversold / neutral / bullish / bearish
    # MACD
    macd_diff: float = 0.0
    macd_dea: float = 0.0
    macd_histogram: float = 0.0
    macd_signal: str = "neutral"       # golden_cross / death_cross / divergence
    # KDJ
    kdj_k: float = 50.0
    kdj_d: float = 50.0
    kdj_j: float = 50.0
    kdj_signal: str = "neutral"
    # Bollinger
    bb_upper: float = 0.0
    bb_middle: float = 0.0
    bb_lower: float = 0.0
    bb_bandwidth: float = 0.0          # (upper - lower) / middle * 100
    bb_position: float = 0.5           # 0=lower, 1=upper
    bb_signal: str = "neutral"
    # Volume
    vol_ratio: float = 1.0             # latest / 5-day avg
    vol_signal: str = "normal"         # surge / shrink / normal
    # ATR / HV（P0 补算，0 API，全市场通用；bar 不足 None）
    atr_14: Optional[float] = None     # 14-day Average True Range (daily dollar range)
    hv_20d: Optional[float] = None     # 20-day annualized historical volatility (decimal)
    # Fibonacci
    fib_levels: dict[str, float] = field(default_factory=dict)
    # Trend
    trend_strength: str = "震荡"        # 多头 / 震荡 / 空头
    # Support / Resistance
    supports: list[float] = field(default_factory=list)
    resistances: list[float] = field(default_factory=list)
    # Frame indicators (v14 — multi-master framework scoring inputs)
    avg_dollar_volume: float = 0.0          # 20-day avg dollar volume (close × volume)
    pe_percentile_5y: Optional[float] = None  # PE 5-year percentile (0-100), None if unavailable
    sector_momentum_30d: float = 0.0        # Sector 30-day return % (ETF proxy for flow)
    sector_ma_disparity: float = 0.0        # Peer gross margin CV (supply-structure proxy)
    # Resonance
    bullish_count: int = 0
    neutral_count: int = 0
    bearish_count: int = 0
    overall: str = "neutral"           # bullish / mildly_bullish / neutral / mildly_bearish / bearish
    skeleton: bool = False              # True if close=0 (data unavailable, fallback skeleton)
    vwap: Optional[dict] = None         # {intraday, avwap_60d, anchor_idx, anchor_date} or None

    def to_dict(self) -> dict:
        d = {
            "symbol": self.symbol,
            "date": self.date,
            "close": self.close,
            "atr_14": self.atr_14,
            "hv_20d": self.hv_20d,
            "currency": getattr(self, "currency", ""),
            "skeleton": self.skeleton,
            "ma": {"ma5": self.ma5, "ma10": self.ma10, "ma20": self.ma20, "ma60": self.ma60,
                   "alignment": self.ma_alignment},
            "rsi": {"value": self.rsi14, "signal": self.rsi_signal},
            "macd": {"diff": self.macd_diff, "dea": self.macd_dea, "histogram": self.macd_histogram,
                     "signal": self.macd_signal},
            "kdj": {"k": self.kdj_k, "d": self.kdj_d, "j": self.kdj_j, "signal": self.kdj_signal},
            "bollinger": {"upper": self.bb_upper, "middle": self.bb_middle, "lower": self.bb_lower,
                          "bandwidth": self.bb_bandwidth, "position": self.bb_position, "signal": self.bb_signal},
            "volume": {"ratio": self.vol_ratio, "signal": self.vol_signal},
            "fibonacci": self.fib_levels,
            "trend_strength": self.trend_strength,
            "supports": self.supports,
            "resistances": self.resistances,
            "risk_flags": getattr(self, "_risk_flags", []),
            "frame": {
                "avg_dollar_volume": self.avg_dollar_volume,
                "pe_percentile_5y": self.pe_percentile_5y,
                "sector_momentum_30d": self.sector_momentum_30d,
                "sector_ma_disparity": self.sector_ma_disparity,
            },
            "resonance": {
                "bullish": self.bullish_count,
                "neutral": self.neutral_count,
                "bearish": self.bearish_count,
                "overall": self.overall,
                "five_q": getattr(self, "_five_q", {}),
            },
        }
        # Remove empty risk_flags to keep JSON clean
        if not d["risk_flags"]:
            d["risk_flags"] = []
        # VWAP/AVWAP (publish 受 config/indicator_flags.json 控制；回滚 = publish:false)
        if self.vwap is not None and _load_indicator_flags().get("vwap", {}).get("publish", True):
            d["vwap"] = self.vwap
        return d


# ============================================================================
# Math utilities
# ============================================================================

def _ema(data: list[float], period: int) -> list[float]:
    """Compute EMA series."""
    if len(data) < period:
        return [sum(data) / len(data)] * len(data) if data else []
    result = [sum(data[:period]) / period]
    multiplier = 2 / (period + 1)
    for price in data[period:]:
        result.append((price - result[-1]) * multiplier + result[-1])
    return result


def _sma(data: list[float], period: int) -> float:
    """Simple moving average of last `period` values."""
    if len(data) < period:
        return 0.0
    return sum(data[-period:]) / period


def rolling_ma_series(closes: list[float], period: int) -> list[float]:
    """Rolling simple MA series (point-in-time, no lookahead).

    Returns one MA value per bar; bars before ``period`` return 0.0 (insufficient
    data marker). Single source of truth for rolling MA — ``weekly_ma_series``
    and ``loss_attribution._rolling_ma`` both delegate here.
    """
    out: list[float] = []
    for i in range(len(closes)):
        if i + 1 < period:
            out.append(0.0)
        else:
            out.append(sum(closes[i + 1 - period:i + 1]) / period)
    return out


# ============================================================================
# Individual indicator calculators
# ============================================================================

def calc_ma(closes: list[float]) -> dict:
    """Calculate MA alignment."""
    if len(closes) < 20:
        return {"ma5": 0, "ma10": 0, "ma20": 0, "ma60": 0, "alignment": "insufficient_data"}

    ma5 = _sma(closes, 5)
    ma10 = _sma(closes, 10)
    ma20 = _sma(closes, 20)
    ma60 = _sma(closes, 60) if len(closes) >= 60 else 0

    close = closes[-1]
    aligned = ma5 >= ma10 >= ma20
    above_ma20 = close >= ma20

    if aligned and above_ma20:
        alignment = "bullish"
    elif not above_ma20:
        alignment = "bearish"
    else:
        alignment = "mixed"

    return {"ma5": round(ma5, 2), "ma10": round(ma10, 2), "ma20": round(ma20, 2),
            "ma60": round(ma60, 2), "alignment": alignment}


def calc_rsi(closes: list[float], period: int = 14) -> dict:
    """Calculate RSI."""
    if len(closes) < period + 1:
        return {"value": 50.0, "signal": "insufficient_data"}

    gains, losses = [], []
    for i in range(-period, 0):
        chg = closes[i] - closes[i - 1]
        gains.append(chg if chg > 0 else 0)
        losses.append(abs(chg) if chg < 0 else 0)

    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period
    rs = avg_gain / avg_loss if avg_loss > 0 else 100
    rsi = 100 - (100 / (1 + rs))
    rsi = round(rsi, 1)

    if rsi > 70:
        signal = "overbought"
    elif rsi < 30:
        signal = "oversold"
    elif rsi > 50:
        signal = "bullish"
    else:
        signal = "bearish"

    return {"value": rsi, "signal": signal}


def calc_macd(closes: list[float]) -> dict:
    """Calculate MACD (12, 26, 9)."""
    if len(closes) < 35:
        return {"diff": 0, "dea": 0, "histogram": 0, "signal": "insufficient_data"}

    ema12 = _ema(closes, 12)
    ema26 = _ema(closes, 26)
    diffs = [e12 - e26 for e12, e26 in zip(ema12[-9:], ema26[-9:])]
    diff = round(diffs[-1], 4)
    dea = round(sum(diffs) / len(diffs), 4)
    histogram = round(2 * (diff - dea), 4)

    if diff > dea and histogram > 0:
        signal = "golden_cross"
    elif diff < dea and histogram < 0:
        signal = "death_cross"
    else:
        signal = "divergence"

    return {"diff": diff, "dea": dea, "histogram": histogram, "signal": signal}


def calc_kdj(highs: list[float], lows: list[float], closes: list[float], n: int = 9) -> dict:
    """Calculate KDJ indicator."""
    if len(closes) < n + 1:
        return {"k": 50, "d": 50, "j": 50, "signal": "insufficient_data"}

    low_n = min(lows[-n:])
    high_n = max(highs[-n:])
    rsv = (closes[-1] - low_n) / (high_n - low_n) * 100 if high_n != low_n else 50

    # Simplified: K starts at 50 (would need prior values for accurate calculation)
    k = rsv * 1/3 + 50 * 2/3
    d = k * 1/3 + 50 * 2/3
    j = 3 * k - 2 * d

    k, d, j = round(k, 1), round(d, 1), round(j, 1)

    if k > 80:
        signal = "overbought"
    elif k < 20:
        signal = "oversold"
    elif k > 50:
        signal = "bullish"
    else:
        signal = "bearish"

    return {"k": k, "d": d, "j": j, "signal": signal}


def calc_bollinger(closes: list[float], period: int = 20, std_mult: float = 2.0) -> dict:
    """Calculate Bollinger Bands."""
    if len(closes) < period:
        return {"upper": 0, "middle": 0, "lower": 0, "bandwidth": 0, "position": 0.5, "signal": "insufficient_data"}

    ma20 = sum(closes[-period:]) / period
    variance = sum((p - ma20) ** 2 for p in closes[-period:]) / period
    std = variance ** 0.5

    upper = ma20 + std_mult * std
    lower = ma20 - std_mult * std
    bandwidth = (upper - lower) / ma20 * 100 if ma20 > 0 else 0
    position = (closes[-1] - lower) / (upper - lower) if upper != lower else 0.5

    upper, lower, bandwidth = round(upper, 2), round(lower, 2), round(bandwidth, 1)
    position = round(position, 2)

    if position > 0.9:
        signal = "upper_band"
    elif position < 0.1:
        signal = "lower_band"
    elif position > 0.5:
        signal = "above_middle"
    else:
        signal = "below_middle"

    return {"upper": upper, "middle": round(ma20, 2), "lower": lower,
            "bandwidth": bandwidth, "position": position, "signal": signal}


def calc_volume(volumes: list[float], closes: list[float]) -> dict:
    """Volume analysis: latest vs 5-day MA."""
    if len(volumes) < 6:
        return {"ratio": 1.0, "signal": "insufficient_data"}

    vol_ma5 = sum(volumes[-6:-1]) / 5
    vol_today = volumes[-1]
    ratio = round(vol_today / vol_ma5, 1) if vol_ma5 > 0 else 1.0

    price_chg = (closes[-1] - closes[-2]) / closes[-2] if len(closes) >= 2 and closes[-2] > 0 else 0

    if ratio > 1.5 and price_chg > 0:
        signal = "surge_up"
    elif ratio > 1.5 and price_chg < 0:
        signal = "surge_down"
    elif ratio < 0.5:
        signal = "shrink"
    else:
        signal = "normal"

    return {"ratio": ratio, "signal": signal}


def calc_atr(highs: list[float], lows: list[float], closes: list[float], period: int = 14) -> Optional[float]:
    """14 日平均真实波幅（Wilder 平滑）。bar 不足返回 None。

    TR = max(high-low, |high-prev_close|, |low-prev_close|)；
    首个 ATR = 前 ``period`` 个 TR 的均值，此后 Wilder 平滑 ``(ATR*(period-1)+TR)/period``。
    """
    if len(closes) < period + 1:
        return None
    trs: list[float] = []
    for i in range(1, len(closes)):
        h = highs[i]
        l = lows[i]
        pc = closes[i - 1]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    if len(trs) < period:
        return None
    atr = sum(trs[:period]) / period
    for tr in trs[period:]:
        atr = (atr * (period - 1) + tr) / period
    return round(atr, 4)


def calc_hv(closes: list[float], period: int = 20) -> Optional[float]:
    """20 日年化历史波动率（小数，如 0.285 = 28.5%）。bar 不足返回 None。

    简单收益率标准差 × √252，与 options_wall.py 的 ``hv_20d`` 语义一致（年化小数）。
    """
    if len(closes) < period + 1:
        return None
    returns: list[float] = []
    for i in range(1, len(closes)):
        prev = closes[i - 1]
        if prev > 0:
            returns.append(closes[i] / prev - 1.0)
    if len(returns) < period:
        return None
    r = returns[-period:]
    mean = sum(r) / len(r)
    variance = sum((x - mean) ** 2 for x in r) / len(r)
    return round((variance ** 0.5) * (252 ** 0.5), 4)


def calc_vwap(
    highs: list[float],
    lows: list[float],
    closes: list[float],
    volumes: list[float],
    start_idx: int = 0,
    mode: str = "intraday",
) -> float:
    """Volume-weighted average price (VWAP / anchored VWAP).

    typical price = (high + low + close) / 3; VWAP = Σ(typical×vol) / Σ(vol).

    mode="intraday": whole series is a single session (caller passes one day's
      5-min bars), accumulate from bar 0 to end — the daily reset happens at the
      caller level (per-day 5m fetch), not here.
    mode="anchor": daily bars, accumulate from ``start_idx`` (inclusive) to end,
      no reset — anchored VWAP from a swing low/high.

    Returns 0.0 when volume sums to zero or series length mismatches.
    """
    if not closes or len(closes) != len(volumes):
        return 0.0
    n = len(closes)
    lo = max(0, start_idx) if mode == "anchor" else 0
    pv = 0.0
    vol = 0.0
    for i in range(lo, n):
        h = highs[i] if i < len(highs) else closes[i]
        l = lows[i] if i < len(lows) else closes[i]
        c = closes[i]
        v = volumes[i] if i < len(volumes) else 0.0
        pv += ((h + l + c) / 3.0) * v
        vol += v
    if vol <= 0:
        return 0.0
    return round(pv / vol, 4)


def calc_fibonacci(highs: list[float], lows: list[float], window: int = 60) -> dict[str, float]:
    """Calculate Fibonacci retracement levels from recent swing high/low."""
    if len(highs) < window or len(lows) < window:
        return {}

    recent_high = max(highs[-window:])
    recent_low = min(lows[-window:])
    diff = recent_high - recent_low

    if diff <= 0:
        return {}

    levels = {
        "high": round(recent_high, 2),
        "low": round(recent_low, 2),
        "0.0%": round(recent_high, 2),
        "23.6%": round(recent_high - diff * 0.236, 2),
        "38.2%": round(recent_high - diff * 0.382, 2),
        "50.0%": round(recent_high - diff * 0.5, 2),
        "61.8%": round(recent_high - diff * 0.618, 2),
        "78.6%": round(recent_high - diff * 0.786, 2),
        "100.0%": round(recent_low, 2),
    }
    return levels


def calc_support_resistance(highs: list[float], lows: list[float], closes: list[float]) -> tuple[list[float], list[float]]:
    """Identify swing lows (supports) and swing highs (resistances).

    Point-in-time (no lookahead): a swing point at index ``j`` is only confirmed
    once 5 bars after it are visible. At "now" (i = j + 5), closes[j] must be the
    min/max of the 11-bar window [j-5, j+5] — all data at or before index i.
    """
    if len(closes) < 11:
        return [], []

    supports, resistances = [], []
    for i in range(10, len(closes)):
        j = i - 5
        window = closes[j - 5:j + 6]  # 11 bars, all at or before index i
        if closes[j] == min(window):
            supports.append(closes[j])
        if closes[j] == max(window):
            resistances.append(closes[j])

    # Deduplicate and sort
    supports = sorted(set(round(s, 2) for s in supports[-3:]))
    resistances = sorted(set(round(r, 2) for r in resistances[-3:]))

    return supports, resistances


# ============================================================================
# Weekly indicators (Phase 4 — 周线趋势判定, 点状重算无 lookahead)
# ============================================================================

def calc_weekly_ohlc(
    highs: list[float], lows: list[float], closes: list[float],
    volumes: list[float], dates: list[str],
) -> dict[str, list]:
    """Aggregate daily OHLCV into weekly bars (natural ISO week).

    Point-in-time: each weekly bar uses only daily bars up to that week's last
    trading day — no future data. The weekly bar's date is the week's last
    trading day.
    """
    n = len(closes)
    if n == 0:
        return {"dates": [], "open": [], "high": [], "low": [], "close": [], "volume": []}

    weeks: dict[str, dict[str, list]] = {}
    order: list[str] = []
    for i in range(n):
        d = str(dates[i])[:10]
        try:
            iso = datetime.strptime(d, "%Y-%m-%d").isocalendar()
        except ValueError:
            continue
        wk = f"{iso[0]}-W{iso[1]:02d}"
        if wk not in weeks:
            weeks[wk] = {"highs": [], "lows": [], "closes": [], "volumes": [], "open": closes[i]}
            order.append(wk)
        weeks[wk]["highs"].append(highs[i] if i < len(highs) else closes[i])
        weeks[wk]["lows"].append(lows[i] if i < len(lows) else closes[i])
        weeks[wk]["closes"].append(closes[i])
        weeks[wk]["volumes"].append(volumes[i] if i < len(volumes) else 0)

    out: dict[str, list] = {"dates": [], "open": [], "high": [], "low": [], "close": [], "volume": []}
    for wk in order:
        w = weeks[wk]
        out["dates"].append(wk)                        # ISO week label (yyyy-Www)
        out["open"].append(w["open"])
        out["high"].append(max(w["highs"]))
        out["low"].append(min(w["lows"]))
        out["close"].append(w["closes"][-1])
        out["volume"].append(sum(w["volumes"]))
    return out


def weekly_ma_series(closes: list[float], period: int) -> list[float]:
    """Rolling simple MA of weekly closes (point-in-time, no lookahead).

    Returns one MA value per week; weeks before ``period`` bars return 0.0
    (insufficient data marker). Delegates to ``rolling_ma_series``.
    """
    return rolling_ma_series(closes, period)


def _weekly_divergence(closes: list[float]) -> dict[str, bool]:
    """Simplified weekly top/bottom divergence (latest snapshot, auxiliary only).

    Top divergence: price at a ~13-week high while weekly MACD histogram is
    falling. Bottom divergence: price at a ~13-week low while MACD rising.
    """
    if len(closes) < 26:
        return {"top": False, "bottom": False}

    # Compute the MACD histogram series once (DEA = 9-bar SMA of diff, matching
    # calc_macd) and diff the last two bars — avoids the prior double _ema() run.
    ema12 = _ema(closes, 12)
    ema26 = _ema(closes, 26)
    diffs = [e12 - e26 for e12, e26 in zip(ema12, ema26)]
    hist: list[float] = []
    for i in range(len(diffs)):
        dea = sum(diffs[max(0, i - 8):i + 1]) / min(i + 1, 9)
        hist.append(2.0 * (diffs[i] - dea))
    macd_now = hist[-1]
    macd_prev = hist[-2] if len(hist) >= 2 else macd_now

    price_high = closes[-1] >= max(closes[-13:])
    price_low = closes[-1] <= min(closes[-13:])

    top = price_high and macd_now < macd_prev
    bottom = price_low and macd_now > macd_prev
    return {"top": top, "bottom": bottom}


def calc_weekly_indicators(weekly: dict[str, list]) -> dict[str, Any]:
    """Weekly snapshot indicators from a weekly OHLCV dict (reuses daily calc_*).

    Returns ma(5/10/20/60+alignment), macd, rsi(14), divergence.
    """
    closes = weekly.get("close", [])
    return {
        "ma": calc_ma(closes),
        "macd": calc_macd(closes),
        "rsi": calc_rsi(closes, period=14),
        "divergence": _weekly_divergence(closes),
    }


# ============================================================================
# Frame indicators (v14 — multi-master framework scoring inputs)
# ============================================================================

def _calc_avg_dollar_volume(closes: list[float], volumes: list[float], period: int = 20) -> float:
    """20-day average dollar volume (close × volume). Used for liquidity red-line check."""
    if len(closes) < period or len(volumes) < period:
        return 0.0
    dollar_vols = [c * v for c, v in zip(closes[-period:], volumes[-period:])]
    return round(sum(dollar_vols) / period, 2)


def _calc_pe_percentile(current_pe: float, pe_history: list[float]) -> Optional[float]:
    """PE 5-year percentile (0–100). Lower = cheaper vs own history.

    Returns None if PE history is insufficient or current PE is invalid.
    """
    if not pe_history or len(pe_history) < 60 or current_pe <= 0:
        return None
    below = sum(1 for pe in pe_history if pe < current_pe)
    return round(below / len(pe_history) * 100, 1)


def _load_current_pe(data_root: Path, symbol: str) -> float:
    """Load the latest current PE (TTM) from the weekly fundamentals cache.

    Fundamentals are fetched weekly (fetch-weekly.yml), so scan all dates for
    the most recent ``fundamentals/{symbol}.json``. Returns 0.0 if unavailable.
    """
    base = symbol.split(".")[0] if "." in symbol else symbol
    for name in (base, symbol):
        candidates = sorted(data_root.glob(f"*/fundamentals/{name}.json"))
        if candidates:
            try:
                data = json.loads(candidates[-1].read_text(encoding="utf-8"))
                return float(data.get("pe_ratio", 0) or 0)
            except (json.JSONDecodeError, ValueError, OSError):
                return 0.0
    return 0.0


def _calc_sector_momentum(sector_daily_returns: list[float], period: int = 30) -> float:
    """Sector 30-day cumulative return (%). Positive = sector trending up.

    Used as automated alternative to 13F institutional flow data.
    """
    if len(sector_daily_returns) < period:
        return 0.0
    cumulative = 1.0
    for r in sector_daily_returns[-period:]:
        cumulative *= (1 + r / 100) if abs(r) < 100 else 1.0  # guard against bad data
    return round((cumulative - 1) * 100, 2)


def _calc_sector_ma_disparity(peer_gross_margins: list[float]) -> float:
    """Coefficient of variation of peer gross margins. Higher = more fragmented industry.

    Used as automated proxy for industry concentration (CR4/HHI alternative).
    Returns 0.0 if insufficient peer data.
    """
    if len(peer_gross_margins) < 3:
        return 0.0
    mean_gm = sum(peer_gross_margins) / len(peer_gross_margins)
    if mean_gm <= 0:
        return 0.0
    variance = sum((gm - mean_gm) ** 2 for gm in peer_gross_margins) / len(peer_gross_margins)
    std = variance ** 0.5
    return round(std / mean_gm, 4)  # coefficient of variation


# ============================================================================
# Main: Compute all indicators for one symbol
# ============================================================================

def compute_all(
    symbol: str,
    kline_data: list[dict],
    pe_history: Optional[list[float]] = None,
    current_pe: float = 0.0,
    sector_daily_returns: Optional[list[float]] = None,
    peer_gross_margins: Optional[list[float]] = None,
) -> IndicatorResult:
    """Compute all technical indicators from kline data.

    Args:
        symbol: Stock symbol.
        kline_data: List of OHLCV dicts with 'close', 'high', 'low', 'volume' keys.
        pe_history: Optional 5-year monthly PE history for percentile calculation.
        current_pe: Current PE ratio (TTM). Used with pe_history for percentile.
        sector_daily_returns: Optional sector ETF daily return series (%).
        peer_gross_margins: Optional list of peer company gross margins for disparity calc.

    Returns:
        IndicatorResult with all computed values.
    """
    result = IndicatorResult(symbol=symbol)

    # Detect skeleton data (close=0 from fetch.py fallback; NaN from yfinance weekend bar)
    if kline_data and len(kline_data) == 1:
        _c = kline_data[0].get("close", 0)
        if _c is None or _c != _c or _c <= 0:
            result.date = kline_data[0]["date"]
            result.skeleton = True
            return result

    if not kline_data or len(kline_data) < 20:
        result.date = kline_data[-1]["date"] if kline_data else ""
        result.skeleton = False
        return result

    closes = [b["close"] for b in kline_data]
    highs = [b["high"] for b in kline_data]
    lows = [b["low"] for b in kline_data]
    volumes = [b["volume"] for b in kline_data]

    result.date = kline_data[-1]["date"]
    result.close = closes[-1]

    # MA
    ma = calc_ma(closes)
    result.ma5 = ma["ma5"]
    result.ma10 = ma["ma10"]
    result.ma20 = ma["ma20"]
    result.ma60 = ma["ma60"]
    result.ma_alignment = ma["alignment"]

    # RSI
    rsi = calc_rsi(closes)
    result.rsi14 = rsi["value"]
    result.rsi_signal = rsi["signal"]

    # MACD
    macd = calc_macd(closes)
    result.macd_diff = macd["diff"]
    result.macd_dea = macd["dea"]
    result.macd_histogram = macd["histogram"]
    result.macd_signal = macd["signal"]

    # KDJ
    kdj = calc_kdj(highs, lows, closes)
    result.kdj_k = kdj["k"]
    result.kdj_d = kdj["d"]
    result.kdj_j = kdj["j"]
    result.kdj_signal = kdj["signal"]

    # Bollinger
    bb = calc_bollinger(closes)
    result.bb_upper = bb["upper"]
    result.bb_middle = bb["middle"]
    result.bb_lower = bb["lower"]
    result.bb_bandwidth = bb["bandwidth"]
    result.bb_position = bb["position"]
    result.bb_signal = bb["signal"]

    # Volume
    vol = calc_volume(volumes, closes)
    result.vol_ratio = vol["ratio"]
    result.vol_signal = vol["signal"]

    # ATR / HV（P0 补算，0 API，全市场通用；bar 不足 None）
    result.atr_14 = calc_atr(highs, lows, closes)
    result.hv_20d = calc_hv(closes)

    # Fibonacci
    result.fib_levels = calc_fibonacci(highs, lows)

    # Support / Resistance
    result.supports, result.resistances = calc_support_resistance(highs, lows, closes)

    # VWAP / anchored AVWAP（日内 VWAP + 60 日 swing-low 锚点 AVWAP）
    # 对齐 position_quality 的 anchor_window 与 weekly_review 的 60 日锚点。
    flags = _load_indicator_flags()
    vwap_cfg = flags.get("vwap", {})
    anchor_window = int(vwap_cfg.get("anchor_window", 60) or 60)
    vwap_intraday = calc_vwap(highs, lows, closes, volumes, start_idx=0, mode="intraday")
    window = closes[-anchor_window:] if anchor_window > 0 else closes
    if len(window) >= 2 and vwap_intraday > 0:
        anchor_offset = min(range(len(window)), key=lambda i: window[i])
        anchor_idx = len(closes) - len(window) + anchor_offset
        avwap_60d = calc_vwap(highs, lows, closes, volumes, start_idx=anchor_idx, mode="anchor")
        result.vwap = {
            "intraday": round(vwap_intraday, 4),
            "avwap_60d": round(avwap_60d, 4) if avwap_60d > 0 else None,
            "anchor_idx": anchor_idx,
            "anchor_date": kline_data[anchor_idx].get("date", ""),
        }

    # Frame indicators (v14)
    result.avg_dollar_volume = _calc_avg_dollar_volume(closes, volumes)
    result.pe_percentile_5y = _calc_pe_percentile(current_pe, pe_history) if pe_history else None
    result.sector_momentum_30d = _calc_sector_momentum(sector_daily_returns) if sector_daily_returns else 0.0
    result.sector_ma_disparity = _calc_sector_ma_disparity(peer_gross_margins) if peer_gross_margins else 0.0

    # ── 五问共振 (B1): 去共线性 + 修误标 ──
    # 旧「六指」四票高度共线(KDJ≡布林 r=1.00, MACD∝−RSI −0.71),且「超卖/贴下轨」
    # 被误标为看多(接飞刀喊成共振偏多,回测 bullish 档 20 日 −5.0%)。重构为五问,
    # 每问独立一票,去共线性:
    #   ①趋势 = MA20/MA60 排列
    #   ②位置 = 现价 vs 支撑/阻力(近支撑看多;贴阻力/远离支撑=追高)
    #   ③结构 = 布林位置代理 HH/HL(上轨=结构向上,下轨=结构向下)
    #   ④量能 = 量价确认(放量上攻/放量下跌)
    #   ⑤动量 = MACD 多空 + RSI 方向合并(纯动量,去「超卖=抄底」误标)
    # 去重:KDJ 整票删除(与布林 r=1.00 共线);RSI 并入动量,不再单列超买超卖票。
    close_now = closes[-1]

    # ①趋势
    trend_v = (
        "bullish" if ma["alignment"] == "bullish"
        else "bearish" if ma["alignment"] == "bearish"
        else "neutral"
    )

    # ②位置(近支撑/贴阻力;离 AVWAP 的追高判定在 B2 门禁单独消费)
    supports = result.supports
    resistances = result.resistances
    near_support = any(close_now <= s * 1.03 for s in supports) if supports else False
    near_resistance = any(close_now >= r * 0.97 for r in resistances) if resistances else False
    if near_support and not near_resistance:
        position_v = "bullish"
    elif near_resistance and not near_support:
        position_v = "bearish"
    else:
        position_v = "neutral"

    # ③结构(布林位置代理 HH/HL)
    if bb["position"] > 0.55:
        structure_v = "bullish"
    elif bb["position"] < 0.45:
        structure_v = "bearish"
    else:
        structure_v = "neutral"

    # ④量能
    volume_v = (
        "bullish" if vol["signal"] == "surge_up"
        else "bearish" if vol["signal"] == "surge_down"
        else "neutral"
    )

    # ⑤动量(MACD 多空 + RSI 方向合并,去「超卖=抄底」)
    macd_up = macd["diff"] > macd["dea"]
    rsi_up = rsi["value"] > 50
    if macd_up and rsi_up:
        momentum_v = "bullish"
    elif (not macd_up) and (not rsi_up):
        momentum_v = "bearish"
    else:
        momentum_v = "neutral"

    raw_signals = [
        ("trend", trend_v),
        ("position", position_v),
        ("structure", structure_v),
        ("volume", volume_v),
        ("momentum", momentum_v),
    ]

    result.bullish_count = sum(1 for _, s in raw_signals if s == "bullish")
    result.neutral_count = sum(1 for _, s in raw_signals if s == "neutral")
    result.bearish_count = sum(1 for _, s in raw_signals if s == "bearish")
    result._five_q = {k: v for k, v in raw_signals}  # store for to_dict()/Phase 2 双轨

    # Risk flags (technical only — no position data)
    risk_flags = []
    if rsi["value"] > 70:
        risk_flags.append("RSI超买")
    elif rsi["value"] < 30:
        risk_flags.append("RSI超卖")
    if closes[-1] < (rsi.get("_ma20", ma["ma20"])):
        risk_flags.append("跌破MA20")
    if vol["signal"] in ("surge_down",):
        risk_flags.append("放量下跌")
    elif vol["signal"] == "shrink":
        risk_flags.append("缩量警示")
    if bb["position"] > 0.95:
        risk_flags.append("触及布林上轨")
    elif bb["position"] < 0.05:
        risk_flags.append("触及布林下轨")
    result._risk_flags = risk_flags  # store for to_dict()

    # Overall
    b = result.bullish_count
    if b >= 4:
        result.overall = "bullish"
    elif b >= 3:
        result.overall = "mildly_bullish"
    elif result.bearish_count >= 4:
        result.overall = "bearish"
    elif result.bearish_count >= 3:
        result.overall = "mildly_bearish"
    else:
        result.overall = "neutral"

    # Trend strength
    if result.overall in ("bullish", "mildly_bullish"):
        result.trend_strength = "多头"
    elif result.overall in ("bearish", "mildly_bearish"):
        result.trend_strength = "空头"
    else:
        result.trend_strength = "震荡"

    return result


# ============================================================================
# Batch processing
# ============================================================================

def process_date(date_str: str, data_root: Optional[Path] = None) -> dict[str, Any]:
    """Compute indicators for all symbols with quote data on a given date.

    Args:
        date_str: YYYY-MM-DD date string.
        data_root: Root data directory (defaults to ../data relative to this script).

    Returns:
        {"computed": N, "errors": [...]}
    """
    if data_root is None:
        data_root = Path(__file__).resolve().parent.parent / "data"

    quotes_dir = data_root / date_str / "quotes"
    indicators_dir = data_root / date_str / "indicators"
    indicators_dir.mkdir(parents=True, exist_ok=True)

    if not quotes_dir.exists():
        logger.warning("No quote data for %s", date_str)
        return {"computed": 0, "errors": [f"No quote data for {date_str}"]}

    errors = []
    computed = 0

    for qf in sorted(quotes_dir.glob("*.json")):
        symbol = qf.stem
        try:
            kline = json.loads(qf.read_text(encoding="utf-8"))
            current_pe = _load_current_pe(data_root, symbol)
            # NOTE: pe_history (5-year monthly PE series) has no data source yet —
            # deferred to Phase 2. Until then pe_percentile_5y correctly stays None
            # (never a silent/guessed value).
            result = compute_all(symbol, kline, current_pe=current_pe)

            out_path = indicators_dir / f"{symbol}.json"
            out_path.write_text(
                json.dumps(result.to_dict(), ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            computed += 1
            logger.info("  %s: %s (RSI=%.1f, %s)", symbol, result.overall, result.rsi14, result.trend_strength)
        except Exception as e:
            errors.append(f"{symbol}: {e}")
            logger.warning("  %s: ERROR — %s", symbol, str(e)[:80])

    logger.info("Indicators: %d computed, %d errors", computed, len(errors))
    return {"computed": computed, "errors": errors}


# ============================================================================
# CLI
# ============================================================================

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Compute technical indicators")
    parser.add_argument("--date", type=str, required=True, help="Date YYYY-MM-DD")
    parser.add_argument("--data-root", type=str, default=None, help="Data root directory")
    args = parser.parse_args()

    root = Path(args.data_root) if args.data_root else None
    result = process_date(args.date, root)

    print(json.dumps(result, ensure_ascii=False, indent=2))
    if result["errors"]:
        import sys
        sys.exit(1)
