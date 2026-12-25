"""盘中快照过滤子模块单测（A1–A6）— 日历真源 + fetch.py 落盘前过滤。

Run:  python -m pytest market_data/scripts/test_intraday_filter.py -q
覆盖方案 §5.1：HK 常规/半日市、A 股、US 跨日、UTC 折算，以及 fetch.py
「timestamp 注入后 → 未收盘当日 bar 过滤 → quote_date 重算」离线测试。
"""

from __future__ import annotations

import json
import sys
import types
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from utils.calendar_utils import TradingCalendar, TZ_BEIJING  # noqa: E402
import fetch  # noqa: E402


def _dt(y, mo, d, h, mi=0):
    return datetime(y, mo, d, h, mi, tzinfo=TZ_BEIJING)


@pytest.fixture
def cal():
    return TradingCalendar()


# ── A1 · HK 常规交易日 ──────────────────────────────────────────────────────

def test_a1_hk_normal_finalize_boundary(cal):
    assert cal.is_bar_finalized("HK", date(2026, 10, 6), _dt(2026, 10, 6, 12, 59)) is False
    assert cal.is_bar_finalized("HK", date(2026, 10, 6), _dt(2026, 10, 6, 16, 5)) is False  # 竞价期
    assert cal.is_bar_finalized("HK", date(2026, 10, 6), _dt(2026, 10, 6, 16, 20)) is True
    # in_fetch_window 保持 16:00 粗触发不变
    inw, label = cal.in_fetch_window("HK", _dt(2026, 10, 6, 16, 0))
    assert inw is True and label == "post_close"


# ── A2 · HK 半日市 ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("half", ["2026-02-16", "2026-12-24", "2026-12-31"])
def test_a2_hk_half_day_finalize_boundary(cal, half):
    assert cal.is_half_day("HK", date.fromisoformat(half)) is True
    assert cal.is_bar_finalized("HK", date.fromisoformat(half),
                                datetime.fromisoformat(f"{half}T11:55:00+08:00")) is False
    assert cal.is_bar_finalized("HK", date.fromisoformat(half),
                                datetime.fromisoformat(f"{half}T12:05:00+08:00")) is False  # 竞价期
    assert cal.is_bar_finalized("HK", date.fromisoformat(half),
                                datetime.fromisoformat(f"{half}T13:06:00+08:00")) is True


def test_a2_half_day_last_completed(cal):
    assert cal.last_completed_trading_day("HK", _dt(2026, 12, 24, 13, 6)) == date(2026, 12, 24)
    assert cal.last_completed_trading_day("HK", _dt(2026, 12, 24, 10, 0)) == date(2026, 12, 23)


# ── A3 · A 股常规交易日 ─────────────────────────────────────────────────────

def test_a3_a_share_finalize_boundary(cal):
    assert cal.is_bar_finalized("A", date(2026, 12, 25), _dt(2026, 12, 25, 12, 53)) is False
    assert cal.is_bar_finalized("A", date(2026, 12, 25), _dt(2026, 12, 25, 15, 2)) is False  # 集合竞价结算中
    assert cal.is_bar_finalized("A", date(2026, 12, 25), _dt(2026, 12, 25, 15, 10)) is True


# ── A4 · US 跨日 + UTC/Z 折算 ───────────────────────────────────────────────

def test_a4_us_crossday(cal):
    assert cal.is_bar_finalized("US", date(2026, 10, 6), _dt(2026, 10, 7, 2, 0)) is False
    assert cal.is_bar_finalized("US", date(2026, 10, 6), _dt(2026, 10, 7, 6, 0)) is True


def test_a4_utc_z_string_converts_to_bjt(cal):
    # 07:30Z = 15:30 BJT，A 股已收盘 → 定稿
    ts_z = datetime.fromisoformat("2026-12-25T07:30:00+00:00")
    assert ts_z.astimezone(TZ_BEIJING).hour == 15
    assert cal.is_bar_finalized("A", date(2026, 12, 25), ts_z) is True
    # 04:53Z = 12:53 BJT，A 股午盘未收盘 → 未定稿
    ts_z2 = datetime.fromisoformat("2026-12-25T04:53:00+00:00")
    assert cal.is_bar_finalized("A", date(2026, 12, 25), ts_z2) is False


# ── fetch.py 离线过滤测试工具 ──────────────────────────────────────────────

class _FrozenDatetime:
    """替身：只提供 now(tz)，冻结 fetch 的写入时刻。"""
    def __init__(self, when):
        self._when = when
    def now(self, tz=None):
        return self._when


def _build_kline(dates: list[str]) -> list[dict]:
    """构造含指定日期的 OHLCV bar（无 timestamp，由 fetch.py 注入）。"""
    return [
        {"date": ds, "open": 7.0, "high": 7.5, "low": 6.9, "close": 7.4,
         "volume": 1000000.0, "amount": 0.0, "adj": "qfq", "source": "tencent"}
        for ds in dates
    ]


def _inject_fake_source_manager(monkeypatch, kline_by_market):
    fake_sm = types.ModuleType("source_manager")
    class _SM:
        def reset_stats(self):
            pass
        def fetch_with_fallback(self, sym, market):
            return kline_by_market.get(market, [])
        def get_priority(self, market):
            return ["tencent"]
        def per_symbol_status(self, sym):
            return {}
        def health_summary(self):
            return {}
    fake_sm.SourceManager = _SM
    monkeypatch.setitem(sys.modules, "source_manager", fake_sm)


def _call_fetch(tmp_path, monkeypatch, *, today, now, market, kline):
    monkeypatch.setattr(fetch, "datetime", _FrozenDatetime(now))
    monkeypatch.setattr(fetch, "load_symbols", lambda name: [{"symbol": "TEST", "market": market}])
    monkeypatch.setattr(fetch, "fetch_sector_flow", lambda: None)
    monkeypatch.setattr(fetch, "DATA_DIR", tmp_path / "data")
    _inject_fake_source_manager(monkeypatch, {market: kline})
    return fetch.fetch_all(today=today, force=True, markets=[market])


def _read_written(tmp_path, date_str, sym):
    p = tmp_path / "data" / date_str / "quotes" / f"{sym}.json"
    return json.loads(p.read_text(encoding="utf-8"))


# ── A5 · fetch.py 午盘过滤（A 股 12:53 抓当日未收盘 bar）────────────────────

def test_a5_fetch_drops_intraday_bar(tmp_path, monkeypatch):
    # 121 根：12/25 午盘（未收盘）+ 前 120 根定稿
    dates = []
    d = date(2026, 12, 25)
    for i in range(121):
        dates.append((d - timedelta(days=i)).isoformat())
    dates.reverse()  # 升序，最后一根 = 12/25
    kline = _build_kline(dates)
    now = _dt(2026, 12, 25, 12, 53)

    _call_fetch(tmp_path, monkeypatch, today=date(2026, 12, 25), now=now, market="A", kline=kline)

    bars = _read_written(tmp_path, "2026-12-25", "TEST")
    got = [e["date"] for e in bars]
    assert "2026-12-25" not in got          # 当日午盘 bar 被剥离
    assert "2026-12-24" in got              # 前一日定稿保留
    assert len(got) == 120


# ── A6 · fetch.py 港股半日市 12/24 13:06 正常保留 ────────────────────────────

def test_a6_fetch_keeps_hk_half_day_bar(tmp_path, monkeypatch):
    dates = []
    d = date(2026, 12, 24)
    for i in range(121):
        dates.append((d - timedelta(days=i)).isoformat())
    dates.reverse()
    kline = _build_kline(dates)
    now = _dt(2026, 12, 24, 13, 6)  # 半日市 12:00 收盘后

    result = _call_fetch(tmp_path, monkeypatch, today=date(2026, 12, 24), now=now, market="HK", kline=kline)

    bars = _read_written(tmp_path, "2026-12-24", "TEST")
    got = [e["date"] for e in bars]
    assert "2026-12-24" in got              # 半日市定稿 bar 保留
    assert got[-1] == "2026-12-24"
    assert result["date"] == "2026-12-24"
