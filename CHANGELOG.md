# Changelog — market-data-collector

> 扁平列表，每次迭代一条。本文件为 holdings-briefing 子模块的独立 CHANGELOG。
> 格式: `## vN — 日期 — 标题`，附改动文件表、回滚方法。

---

## v15.13 — 2026-12-16 — indicators 补算 atr_14 / hv_20d

| 属性 | 值 |
|------|-----|
| **父项目** | holdings-briefing（A/港策略与监控优化 brief P0-2） |
| **Plan** | Antigravity P0-2 brief |

### 背景

A/港标的无美股期权快照（hv20）且指标 JSON 无 ATR 字段 → 自选股周报止损位永久 UNKNOWN 死锁。

### 改动文件

| 文件 | 改动 |
|------|------|
| `scripts/indicators.py` | 新增 `calc_atr`（14 日 Wilder 平滑）+ `calc_hv`（20 日年化波动率，小数），`IndicatorResult`/`to_dict` 增加 `atr_14`/`hv_20d` 顶层字段（0 API 全市场通用） |

### 回滚

`git revert 8eb1c16`。

---

## v15.12 — 2026-09-27 — 期权墙过期日过滤（dte < 0 排除）

| 属性 | 值 |
|------|-----|
| **父项目** | holdings-briefing（task-watchlist-holdings-unified-fix A-P0） |
| **Plan** | `plans/options-wall-expiry-filter-design-2026-09-27.md`（父仓库） |

### 背景

`options_wall.py::_pick_expiration` 只按「总 OI 最高」选到期日，无已到期过滤。数据日期落在月度到期日之后时，刚到期合约仍带最大 stale OI → 墙（max pain / call wall / put wall）算在已过期合约上。改为跳过 `dte < 0`（marketdata.app 权威「距到期天数」，负 = 已到期），保留 `dte >= 0`（含 0DTE 同日）与 `dte` 缺失（不误杀）；全到期 → `None`（上层 lenient 跳过）。

### 改动文件

| 文件 | 改动 |
|------|------|
| `scripts/options_wall.py` | `_pick_expiration` 增加 `dte < 0` 过滤（3 行）；OI 排序 / expiration 选择策略 / 渲染均不变，无时区改动 |

### 验证

- 父仓库 `tests/test_options_wall.py` RT1–RT5 全过（importlib 按路径加载本模块）；父仓库 pytest **445 passed**（440 + 5）。

### 回滚

删除 `_pick_expiration` 内 `dte < 0` 过滤三行即回滚；父项目经 importlib 加载、无契约变化。

---

## v15.11 — 2026-09-21 — holdings.json 公开暴露修复（secret 注入 fail-closed + untrack）

| 属性 | 值 |
|------|-----|
| **父项目** | holdings-briefing（security-privacy-audit-2026-09-18 待办 #1，task-mdc-holdings-exposure） |
| **Plan** | `plans/mdc-holdings-exposure-optimization.md`（方案 A） |

### 背景

market-data-collector 已转回 PUBLIC（保 DSA 无认证 raw URL 读 `watchlist.json` 不断供），`config/holdings.json`（真实持仓 ticker + 中文名）随仓库公开，泄露「这些 ticker 是真金白银持有」的持仓语义标签（ticker 本身已随 `data/quotes` 公开、无可消除；唯一可消的是该语义标签）。方案 A：holdings.json 移出 public 仓库，CI 运行时从 GitHub Secret `HOLDINGS_JSON` fail-closed 注入。

### 改动文件

| 文件 | 改动 |
|------|------|
| `.github/workflows/fetch-daily.yml` | 新增 "Inject holdings.json (fail-closed)" 步：secret 缺失/非法 JSON/错 schema 均 `exit 1`，不静默降级 |
| `.github/workflows/fetch-weekly.yml` | 同上 |
| `.gitignore` | 加 `config/holdings.json` |
| `config/holdings.json` | `git rm --cached` 移出跟踪（工作区保留，本地 `fetch_local.py` / `sync_holdings_to_marketdata.py` 照读） |

### 验证

- E2E `run 35598098819` success：`total_holdings==15`、31/32 OK 1 skipped 0 errors、日志无 secret 泄露（`HOLDINGS_JSON: ***` 仅 masked，持仓 JSON/中文名 0 出现）。

### 运营约束（Option A 引入，非阻断）

持仓变化需手动重设 secret，否则 CI 抓旧持仓：

```
gh secret set HOLDINGS_JSON --repo alex00ccc-lab/market-data-collector < config/holdings.json
```

已知滞后缺口：`holdings.xlsx` 更新不自动触发 `sync_holdings_to_marketdata.py`（父项目 backlog `todo-025` 待补漂移自检）。

### 回滚

`git reset HEAD config/holdings.json` + 删 `.gitignore` 对应行恢复跟踪；`gh secret delete HOLDINGS_JSON`；`git checkout` 两个 workflow。

---

## v15.10 — 2026-09-09 — 宏观 Event/Positioning State 数据层（Phase 2 三 state 架构）

| 属性 | 值 |
|------|-----|
| **父项目** | holdings-briefing v14.75（消费层 options_income.py 接三 state gate） |

### 背景

Phase 2 扩展：现有慢速 `macro_regime.py` 只有「杠杆/流动性/预期」三力，无法回答
「CPI 出炉后债市如何重新解释 Fed reaction function」这类快事件，也没有 ex-ante 持仓拥挤度。
本条目新增两个**平级**数据层（谁都不嵌套谁）：

- `event_state`（快）：CPI 质量 → 2Y/10Y 确认 → HY OAS 信用确认 → 8 状态 A-H + risk_signals。
- `positioning`（慢）：CFTC TFF SOFR 期货持仓拥挤度（周频），只记原始事实 + 机械分位。

三份 JSON 都只存事实 + risk_signals，**不含任何 CC/CSP 预算字段**（策略层负责）。

### 改动文件

| 文件 | 改动 |
|------|------|
| `scripts/market_reaction.py` | 新增：CPI→Rates→Credit 事件状态机，产 `data/{date}/event_state.json`（state/confirmation/cpi/rates/hy_oas/risk_signals + identity_check） |
| `scripts/positioning.py` | 新增：CFTC TFF SOFR 期货持仓（数据集 gpe5-46if，免费免 key），产 `cache/positioning.json`（positioning_state ∈ crowded_short/neutral/crowded_long） |

### 验证

- `market_reaction.py --mock` → state A（clean disinflation）；真实 FRED → identity `DGS10−T10YIE≈DFII10` ✅
- `positioning.py` 真实 CFTC → `leveraged_funds_net ≈ −2.6M`（净空重仓，percentile 0.03 → crowded_short）
- median/trimmed 为 Cleveland Fed 年化率（非 MoM），与 core_mom 不同单位，已分字段隔离

### 回滚

`git rm scripts/market_reaction.py scripts/positioning.py` 即回（`macro_regime.py` 未动，无污染）。

---

## v15.9 — 2026-09-08 — JP 免费源复测：stooq 仍被 Cloudflare 拦，Alpha Vantage 实测无 JP（维持接受缺口）

| 属性 | 值 |
|------|-----|
| **父项目** | holdings-briefing v14.74（未 bump 指针，本条目为纯文档记录） |

### 背景

2026-09-08 本地 fetch（A/HK/JP）中 6981.T 报「all sources failed (tried: yfinance, yahoo_chart)」。
JP 有效源链只剩 Yahoo 同 IP 池两源，周期封禁时双双失败（v15.5 已定位）。本次对两个此前
**未做过结论性 JP 实测**的免费源做一次性复测，确认是否还有免费独立 JP 源可用。

### 实测结论（脚本 `scripts/test_jp_sources.py`）

| 源 | 实测 | 结论 |
|----|------|------|
| stooq | `GET stooq.com/q/d/l/?s=6981.jp&i=d` → 返回 HTML/Cloudflare 挑战 | 仍被拦（2026-08-06 禁用后未解除） |
| Alpha Vantage | `TIME_SERIES_DAILY` 试 `6981.T`/`TSE:6981`/`6981.TOK`/`6981.JP` → 全部 `Error Message: Invalid API call` | 免费档无 JP 覆盖（证实此前「US-only」配置假设，非陈旧而是根本无此符号） |

**结论：无免费同日 JP 独立源。** 维持接受缺口（村田处减仓优先级，Yahoo 单源 + v15.5 已把 US
请求量降到 0、解除封禁触发条件）。唯一干净同日独立源仍是 J-Quants Light（¥1,650/月），用户未选择订阅。

### 改动文件

| 文件 | 改动 |
|------|------|
| `scripts/test_jp_sources.py` | 新增：一次性免费源实测脚本（stooq CSV + Alpha Vantage 多符号格式探测，只读 key、可复跑） |

### 回滚

删除 `scripts/test_jp_sources.py` 即回（无其他代码/配置改动）。

---

## v15.8 — 2026-09-04 — 宏观 regime（杠杆/流动性/预期三力 → 期权下单门数据层）

| 属性 | 值 |
|------|-----|
| **父项目** | holdings-briefing v14.71（期权 CC/CSP 下单门）+ daily_stock_analysis（周报③宏观段） |

### 背景

第一性原理：市场不是预测价格，而是资本在「杠杆约束 + 流动性约束 + 预期变化」下不断重定价。
对期权卖方，赚的是「约束稳定」的钱，亏的是「约束突变」的钱。故先立「宏观 regime」数据层，回答
「当前环境值不值得承担卖方期权尾部风险」——只出 regime + 指标灯，不做 GO/AVOID 执行决策
（执行层留给 options_income.py，下一迭代再加 IV Rank/财报/0-10 评分不用改宏观层）。

数据源：FRED 免费 API（5 序列）+ 静态事件日历（FOMC/CPI/PPI）。5 序列 = 5 req/天，零持续成本。

### 改动文件

| 文件 | 改动 |
|------|------|
| `scripts/macro_regime.py` | 新增：FRED 5 序列（T10Y2Y/HY-OAS/WALCL/SOFR/T10YIE）→ level+trend 合判分类（含 T10Y2Y dis-inversion 陷阱、WALCL 周频 WoW/4 周趋势、SOFR 相对近期中位数跳升检测）→ 合成 regime（稳/中性/险/事件临近）→ 写 `data/{date}/macro_regime.json`。支持 `--mock` 无 key 跑通框架；无 key 且非 mock 时跳过不写盘（lenient） |
| `config/event_calendar.json` | 新增：2026 全年 FOMC 8 次（决策日）+ CPI/PPI 月度（BLS 2026 日程，12 月近似） |
| `scripts/key_loader.py` | ENV_MAP 增 `fred_api_key` → `FRED_API_KEY` |
| `config/keys.example.yaml` | 增 `fred_api_key` 字段（含注册链接/免费额度/5 序列说明） |
| `.github/workflows/fetch-daily.yml` | env 增 `FRED_API_KEY` secret；「Compute indicators」后新增「Fetch macro regime」步骤 |

### 效果

- 每日随 fetch-daily 产出 `data/{date}/macro_regime.json`：`regime/regime_light` + 每指标 `{value,trend,light,watch}` + `events.next`（下一事件倒计时）+ 可选 `context`（VIX/10Y/油价）。
- JSON 为纯数据层（无 go/avoid/sell/skip 字段）；holdings-briefing options_income.py 读它映射 CC/CSP 风险预算。

### 回滚

`git revert` 本次提交；删 `scripts/macro_regime.py`、`config/event_calendar.json`，从 fetch-daily.yml 移除「Fetch macro regime」步骤与 `FRED_API_KEY`，ENV_MAP/keys.example 移除 `fred_api_key`。

---

## v15.7 — 2026-09-03 — 期权墙指标（max pain / call wall / put wall / ATM IV / IV-HV）

| 属性 | 值 |
|------|-----|
| **父项目** | daily_stock_analysis（DSA 周报②b 段消费） |

### 背景

DSA 自选股周报需要「期权墙」指标做机构持仓磁吸 + 隐含波动率判断。数据源选定 marketdata.app
（免费档，期权链列过滤后 1 credit/链，17 只美股/周 ≈ 17 credits，零持续成本）。
范围：max pain + call wall + put wall + ATM IV + IV-HV gap（ATM IV 与 20 日已实现波动率的差）。
单次抓取选「总 OI 最高」的到期日计算 max pain/wall（链返回多到期日，需确定性选取）。

### 改动文件

| 文件 | 改动 |
|------|------|
| `scripts/options_wall.py` | 新增：读 holdings.json+watchlist.json 的 US 标的 → marketdata.app 期权链（列过滤 `strike,openInterest,side,expiration,dte,iv`，1 credit/链）→ 算 max pain / call wall / put wall / ATM IV / HV-20d / IV-HV → 写 `data/{date}/options/{SYM}.json`。底层价从 `quotes/{SYM}.json` 取收盘（链响应不含 underlyingPrice）；新标的无 quotes 则 ATM IV/HV/IV-HV 置 null 优雅降级 |
| `scripts/key_loader.py` | ENV_MAP 增 `marketdata_app_token` → `MARKETDATA_APP_TOKEN` |
| `config/keys.example.yaml` | 增 `marketdata_app_token` 字段（含注释：免费档 10000 credit/天试用，期权链列过滤 1 credit/链） |
| `.github/workflows/fetch-weekly.yml` | env 增 `MARKETDATA_APP_TOKEN` secret；「Fetch fundamentals」后新增「Fetch options wall」步骤（`python scripts/options_wall.py --date $TODAY`） |

### 效果

- 每周六 08:00 BJT 随 fetch-weekly 产出 `data/{date}/options/{SYM}.json`（17 只美股）。
- DSA 周报②b 段读该数据渲染「期权墙」；新标的/抓取失败返回 null 降级「待回填」。

### 回滚

`git revert` 本次提交；删除 `scripts/options_wall.py`、从 fetch-weekly.yml 移除「Fetch options wall」步骤、ENV_MAP/keys.example 移除 `marketdata_app_token` 即可（不影响其余管线）。

---

## v15.6 — 2026-09-03 — watchlist 扩 17 只美股（新增 LITE/BE/MRVL/SPCX/RKLB）

| 属性 | 值 |
|------|-----|
| **父项目** | holdings-briefing（子模块指针） |

### 背景

自选股分析（daily_stock_analysis）复用本仓库 `config/watchlist.json` 作为单一事实源。用户新增 5 只美股候选标的。

### 改动文件

| 文件 | 改动 |
|------|------|
| `config/watchlist.json` | symbols 12→17：新增 LITE(光通信/CPO)、BE(燃料电池/数据中心供电)、MRVL(AI 定制芯片)、SPCX(SpaceX 商业航天)、RKLB(Rocket Lab 商业航天) |

### 效果

- 下一轮 fetch-daily 自动抓取 5 只新标的的指标；fetch-weekly 自动抓取基本面（PE/PB/股息/市值）。
- DSA 周报（周六）将覆盖 17 只自选股。

### 回滚

从 `config/watchlist.json` 删除 5 条 `added: 2026-09-03` 的记录即可（或 `git revert`）。

---

## v15.5 — 2026-09-02 — source 优先级重排：US 独立源前置，解除 Yahoo 周期封禁（6981.T 失败根因）

| 属性 | 值 |
|------|-----|
| **父项目** | holdings-briefing v14.70（子模块指针） |

### 背景

Yahoo（yfinance + yahoo_chart 同一 IP 池）自 2026-08-31 起被周期封禁（成功率 0%↔100% 循环，请求量触发），
导致 6981.T（JP）抓取失败告警。根因：全局 `priority` 把 `yfinance` 排最前，US 每日 run 先对 ~30 个标的
各打 yfinance+yahoo_chart（~60 次 Yahoo 请求全 "failed"）才轮到 twelvedata——而 twelvedata 已 100% 覆盖
17 个 US 标的。JP/EU 无独立源（twelvedata/finnhub/alpha_vantage 免费档仅 US，stooq 已 Cloudflare 禁用），
有效链只剩 Yahoo，被封即失败。

免费 JP 独立源已逐一实测/查证，无干净可靠选择：stooq CSV 端点也被 Cloudflare 拦；J-Quants 免费档日足
延迟 ~12 周（仅回测可用，当日数据需付费 Light 档）；Yahoo Japan Finance 需逆向端点 + 反爬/ToS 风险。
故本轮不新增 JP 源，仅 reorder。

### 改动文件

| 文件 | 改动 |
|------|------|
| `config/sources.json` | 全局 `priority` 重排为 `["twelvedata","finnhub","alpha_vantage","yfinance","yahoo_chart","stooq"]`（原 yfinance 最前） |

### 效果

- US 改走 twelvedata 优先 → Yahoo 请求量 ~60/run → ~0 → 打破封禁触发条件；JP 仍单源 Yahoo 但 2 请求/run 不触发封禁。
- JP/EU/A/HK 有效链不变（`get_priority` 按 `supports_market` 过滤；A/HK 走各自 override）。

### 回滚

`git checkout -- config/sources.json` 即退（恢复 yfinance 最前）。

---

## v15.4 — 2026-09-01 — fetch_local 新增 cache/prices 合并步（本地累积库不再滞后）

| 属性 | 值 |
|------|-----|
| **父项目** | holdings-briefing v14.69（子模块指针） |

### 背景

本地 scheduled task（`fetch_local.py`）每天跑 `sync_holdings → fetch → indicators → git push`，但
**从不把每日行情合并进主仓 `cache/prices/` 累积库**——该合并只在 CI 的 `daily_briefing_*.yml` 里跑，
而 CI 的 cache 是云上临时环境，与本地 `D:\holdings-briefing\cache\prices\` 不互通。结果本地累积库
停在最后一次手动 `data_collector.py --merge-local`，pre-push 烟测的「数据新鲜度门」据此判落后
5 个交易日而阻断 push，主仓提醒引擎/周报也读到过期收盘价。

### 改动文件

| 文件 | 改动 |
|------|------|
| `scripts/fetch_local.py` | 新增 `step_merge_prices()`（Step 3.5，indicators 之后 / git push 之前），调主仓 `src/report/data_collector.py --merge-local --all`（离线、无 API、幂等，只追加新日期） |

### 回滚

`git checkout -- scripts/fetch_local.py` 即退（合并步删去，回到 fetch → indicators → push 三态）。

---

## v15.3 — 2026-08-30 — yfinance 周末 NaN-close bar 校验（回退独立源补周五数据）

| 属性 | 值 |
|------|-----|
| **父项目** | holdings-briefing v14.68（子模块指针） |

### 背景

yfinance 免费源在**非交易时段**（周六）返回的最后一根 bar（周五）OHLC=NaN、仅 volume 真实。
`source_manager.fetch_with_fallback` 只判「非空即成功」，不校验 NaN，于是这根 NaN bar 被当成
成功数据落盘并算指标，周涨跌一路传播成 `+nan%`，且吞掉「缺周五」的事实——独立源 twelvedata
（周五真实收盘价齐全）的回退永不触发。DSA 周报曾因周涨跌显示 `+nan%` 暴露此问题。

### 改动文件

| 文件 | 改动 |
|------|------|
| `scripts/source_manager.py` | `fetch_with_fallback` 收数据后加「末根 close 是有效正数」校验，NaN/None/≤0 → 记 failed 并 `continue` 回退下一 adapter（twelvedata） |
| `scripts/indicators.py` | `compute_all` 骨架检测加 NaN 识别（原 `close<=0` 拦不住 NaN） |

### 验证

- 语法：`py_compile` 通过
- 逻辑：NaN/0/负值/None 均判为无效 close，正常正数放行
- `compute_all` 单根 NaN-close bar → `skeleton=True`（编辑后代码路径实测）

### 回滚方法

```bash
git revert <commit>   # 恢复「非空即成功」，yfinance 周末 NaN 重新流入（缺周五）
```

---

## v15.2 — 2026-08-21 — 上证指数改走 yfinance（efinance 被 CI 海外 IP 封禁）

| 属性 | 值 |
|------|-----|
| **父项目** | holdings-briefing v14.57（子模块指针，Plan: `woolly-herding-reef.md`） |

### 背景

v15.1 修了 `_efinance_secid` 映射（`000001.SH → 1.000001` 上证指数），但手动触发 `fetch-daily` 验证发现：`000001.SH` 的 `source=efinance`（东财）**被 GitHub Actions 美国 runner 封禁**（日志 `efinance HTTP error: Remote end closed connection without response`），CI 里该指标每次都被静默丢弃，从未进 macro.json。这正是 CLAUDE.md 记录的老问题（东财专封海外 IP，A/HK 股票早已换腾讯源），宏观指标里的上证指数漏了换源。改走 yfinance（Yahoo 原生 `000001.SS`，同一 fetch 里 `^HSI`/`^N225`/`^SOX` 均成功，证明 CI 可达）。

### 改动文件

| 文件 | 改动 |
|------|------|
| `config/macro.json` | 上证指数 `000001.SH`+`efinance` → `000001.SS`+`yfinance`（`market:A` 保留语义，fetch 端非 efinance 分支本就硬编码 market="US" 不加后缀，`000001.SS` 直通 Yahoo） |

### 验证

- 直连 eastmoney 确认 `1.000001`=上证指数 close 3905.20（secid 正确，v15.1）✅
- yfinance `000001.SS` 为 Yahoo 原生上证指数 symbol；macro fetch 非 efinance 分支硬编码 market="US" 不加后缀 → `yf.Ticker("000001.SS")` ✅
- 触发 `fetch-daily` 后核对 `data/{date}/macro.json` 出现 `000001.SS`、price ≈3900

### 回滚方法

```bash
git revert <commit>   # 上证指数回到 efinance（CI 继续缺失该指标；本地 efinance 走 v15.1 修正后的 secid）
```

---

## v15.1 — 2026-08-21 — 修复「上证指数」secid 映射（000001.SH 误抓平安银行）

| 属性 | 值 |
|------|-----|
| **父项目** | holdings-briefing v14.56（子模块指针，Plan: `woolly-herding-reef.md`） |

### 背景

宏观指标「上证指数」`000001.SH` 在 `_efinance_secid()` 里被**代码前缀启发式**误判：剥后缀后 code=`000001` 以 `0` 开头 → 判为深圳 `0.000001` = 平安银行（股价 ~11.4），而非上证指数 `1.000001`（约 3300+）。实测 `data/2026-08-21/macro.json` 里 `000001.SH` price=11.41 被污染，直接带偏 DSA 自选股周报第③段宏观周环比。

### 改动文件

| 文件 | 改动 |
|------|------|
| `scripts/fetch.py` | `_efinance_secid()`：显式 `.SH`/`.SZ` 后缀优先于代码前缀启发式（`000001.SH → 1.000001`）；无后缀时沿用原启发式 |

### 验证

- `000001.SH→1.000001`、`002008.SZ→0.002008`、`600519.SH→1.600519`、`513010`(无后缀)→`1.513010`、`300750`→`0.300750` ✅
- 回归安全：全项目唯一受影响 A 股符号即 `000001.SH`；A 股持仓 `513010/588080/588710` 无后缀、以 5 开头 → 仍 `1.xxxxx` 沪市，行为不变 ✅
- 观察验证：08-22 `fetch-daily` 后 `macro.json` 的 `000001.SH` price 应 ≈3300

### 回滚方法

```bash
git revert <commit>   # 恢复代码前缀启发式（000001.SH 回到平安银行，宏观段继续污染）
```

---

## v15 — 2026-08-21 — finnhub `fetch_fundamentals` 兜底（修复基本面 0 文件断供）

| 属性 | 值 |
|------|-----|
| **父项目** | holdings-briefing v14.55（security_gate 白名单「自选股」+ 子模块指针，Plan: `woolly-herding-reef.md`） |

### 背景

`fetch-weekly.yml`（周六 08:00 BJT 抓 US 基本面）自 2026-07-25 起写 0 文件。排查确认：全项目只有 `yfinance_adapter` 实现 `fetch_fundamentals`（读 `ticker.info`），finnhub/twelvedata/alpha_vantage 都继承 `base.py` 返回 None；yfinance `.info` 自 08-01 起被 Yahoo 全局限流（本地实测 GOOGL/KO/MSFT/NOK 全返回 "Too Many Requests"/"Failed to connect"），整条链无兜底 → 0 文件。finnhub 免费档 `metric` 端点可用，是现成逃生舱。

### 改动文件

| 文件 | 改动 |
|------|------|
| `scripts/adapters/finnhub_adapter.py` | 新增 `fetch_fundamentals`：`/stock/metric?metric=all` 取 `peTTM`/`pbQuarterly`/`dividendYieldIndicatedAnnual`/`marketCapitalization` + `/stock/profile2` 取 `finnhubIndustry`；schema 逐字段对齐 `yfinance_adapter.fetch_fundamentals`；`dividendYieldIndicatedAnnual` 百分比 /100 成 fraction、`marketCapitalization` 百万美元 ×1e6 对齐 yfinance 约定 |

### 验证

- 本地 `SourceManager().fetch_fundamentals('GOOGL','US')` → `source=finnhub`、`pe=17.31`、`mcap=$4.2T` ✅
- KO 股息 3.14% → fraction `0.0314`（单位正确，§6.2 精度）✅
- 链顺序不变：yfinance 先试（限流快速失败）→ 自动落到 finnhub，零 `sources.json` 配置改动 ✅

### 回滚方法

```bash
git revert <commit>   # 移除 finnhub 兜底，yfinance 链恢复原样（基本面继续降级）
```

---

## v14 — 2026-08-21 — 指标发布 `vwap` + 自选股扩到 12 只美股（供 DSA 复用）

| 属性 | 值 |
|------|-----|
| **父项目** | holdings-briefing v14.54（DeepSeek 峰谷迁移 + 自选股周更化，Plan: `woolly-herding-reef.md`） |

### 背景

持仓系统已有 `calc_vwap` 但从未接入 `compute_all`/`to_dict`（grep 只有 def，无调用）。自选股(DSA)周更化需要读这里的公开指标判定「距前高 + AVWAP 偏离 + 追高闸」，故把 `vwap`（日内 VWAP + 60 日锚点 AVWAP）算进每标的 JSON；同时把 watchlist 从 2 只美股扩到 12 只（对齐 DSA 自选股与持仓指标体系）。

### 改动文件

| 文件 | 改动 |
|------|------|
| `scripts/indicators.py` | `IndicatorResult` 加 `vwap` 字段；`compute_all` 在 support/resistance 后算 `intraday` + `avwap_60d`（60 日 swing-low 锚点）；`to_dict()` 按 `indicator_flags.json` 的 `vwap.publish` 条件输出 `vwap` key（纯增量，向后兼容） |
| `config/indicator_flags.json` | 新增 `{"vwap": {"publish": true, "anchor_window": 60}}`（回滚开关） |
| `config/watchlist.json` | 美股 2 → 12 只（GOOGL/KO + AAPL/MSFT/AMZN/META/NFLX/AMD/INTC/AVGO/COST/JPM） |

### 验证

- 旧消费方仍能 parse：`vwap` 为纯增量 key，不破坏现有 `resonance`/`ma`/`rsi` 等字段 ✅
- 本地 `data/2026-08-21/indicators/GOOGL.json` 结构核对：`resonance.five_q`（trend/position/structure/volume/momentum）、`ma`/`rsi`/`macd`/`kdj`/`bollinger`/`volume`/`fibonacci`/`supports`/`resistances`/`frame` 齐备；`vwap` 待今晚抓取+算指标后回填 ✅

### 数据源配额注记

US 切片约 4(持仓) + 12(自选) = 16 只/日。链 `yfinance→finnhub→twelvedata→alpha_vantage`；真实风险是 yfinance 连发 16 次突发 429 与 alpha_vantage 25 次/日上限（若 yfinance 大面积失败）。finnhub(60/min)、twelvedata(800/day) 对 16 只绰绰有余。缓解：alpha_vantage 保持最后；`cooldown_on_rate_limit:900` + `fail-fast:false` 已隔离单标的失败。

### 回滚方法

```bash
# 关 vwap 发布（字段消失，DSA 优雅降级）：
#   market_data/config/indicator_flags.json → {"vwap": {"publish": false, ...}}
# 缩回 2 只自选：git revert watchlist.json 相关 commit
```

---

## v13 — 2026-08-21 — A/HK 抓取搬进 GitHub Actions CI（腾讯海外可达，本地保留备用）

| 属性 | 值 |
|------|-----|
| **父项目** | holdings-briefing v14.52+（A/HK 数据管道：电脑离线不再断 A/HK 数据） |

### 背景

A/HK 每日行情之前绑死本机 Windows 定时任务 `fetch_local.py`，电脑没开/睡眠就抓取失败（08-20 已实证：`MarketFetch-Afternoon` 16:30 任务因 Surface 睡眠被系统终止，退出码 0xC000013A，0 数据）。历史根因是老源东财专封海外 IP，故 A/HK 只能本机抓。v14.41 换源腾讯后，验证腾讯财经（qt.gtimg.cn 公开 CDN）**从 GitHub Actions 美国 runner 可达**，遂把 A/HK 搬进 CI，与用户电脑彻底解耦。本地 `fetch_local.py` + 定时任务**保留备用**（不删）。

### 改动文件

| 文件 | 改动 |
|------|------|
| `.github/workflows/fetch-daily.yml` | `--markets US,JP,EU` → `US,JP,EU,A,HK`；workflow name + 17:05 注释同步更新 |
| `config/sources.json` | A 链加 `yfinance` 兜底（`tencent→mootdx→efinance→aktools→yfinance`）；yfinance adapter `markets` 加 `A` |
| `scripts/adapters/yfinance_adapter.py` | `supports_market` 加 `"A"`（yfinance A 股 `.SS` 后缀逻辑早已存在） |

### 验证

- **CI workflow_dispatch run #32439940701**：`Fetch complete: 14/14 OK, 0 errors` — 6 A/HK 全走 `tencent`（513010/588080/588710/9992.HK/2631.HK/1888.HK 各 121 bars），8 US/JP/EU 走 `yfinance`。**腾讯从美国 runner 可达已实证**。
- 数据已 commit+push 到 market-data-collector（`data/2026-08-21/` 含 A/HK quotes + indicators）。

### 已知缺口

- **A 股板块资金流（sector_flow）从 CI 失败**（efinance 东财封海外 IP，日志 `Remote end closed`/`404`），非关键、优雅降级（`sector_flow: fetch failed (non-critical)`）。板块流此前本就不在 CI 抓取范围，本次因 A 进入 markets 才被触发。如需板块流，仍走本机 `fetch_local.py` 或后续换海外可达源。

### 回滚方法

```bash
git revert <v13 commit>   # 退回 US,JP,EU-only CI
# 本地 fetch_local.py + MarketFetch-Afternoon/Morning 定时任务未动，即备用链
```

---

## v12 — 2026-08-21 — 宏观指标补齐：^TYX(30Y) + ^SOX(半导体) + ^IXIC(纳指)

| 属性 | 值 |
|------|-----|
| **父项目** | holdings-briefing v14.50（宏观轻量版：美债→DCF 传导 + 半导体指数 + 拐点预警） |

### 背景

父项目 v14.50「宏观轻量版」报告需补三指标：30 年期美债收益率 `^TYX`（长端，配 10Y−13W 期限结构）、费城半导体指数 `^SOX`（半导体产业链敞口佐证）、纳斯达克综合 `^IXIC`（成长股估值风向标）。三者均走 yfinance 免费档，与现有 `^TNX`/`^IRX`/`^FVX` 同链。

### 改动文件

| 文件 | 改动 |
|------|------|
| `config/macro.json` | `indicators` 新增 3 项：`^TYX`(30Y 美债)、`^SOX`(费城半导体)、`^IXIC`(纳指)，source=yfinance |

### 验证

- `json.load` 解析通过，3 新符号在列
- 消费方 `briefing_engine` 用 `macro.get("^TYX", {})` 空值回退，抓取前不崩

### 回滚方法

```bash
git revert <v12 commit>
# 或从 macro.json indicators 移除 ^TYX/^SOX/^IXIC 三项
```

---

## v11 — 2026-08-20 — dividend_yield 单位修复（yfinance 百分比 → fraction）

| 属性 | 值 |
|------|-----|
| **父项目** | holdings-briefing v14.49（dividend_yield 单位一致性修复） |

### 背景

父项目 v14.49 修复了 `src/fundamental.py` 的 yfinance `dividendYield` 单位 bug：yfinance 返回**百分比**（KO=2.39、GOOGL=0.26），框架按 **fraction**（`0.02`=2%）读。market_data 子模块里 `yfinance_adapter.py` 与 `fetch.py` 有同款写法（`info.get("dividendYield")` 存原值、未 `/100`），口径不一致，统一修复。

### 改动文件

| 文件 | 改动 |
|------|------|
| `scripts/adapters/yfinance_adapter.py` | `fetch_fundamentals` 的 `dividend_yield` 由存原值改为 `/100`（percent → fraction，None/负数安全） |
| `scripts/fetch.py` | `fetch_yfinance_fundamentals` 同款 `/100` |

### 验证

- 单位换算：`2.39 → 0.0239`、`0.26 → 0.0026`、None → None
- 两文件 `ast.parse` 语法通过

### 回滚方法

```bash
git revert <v11 commit>
# 或恢复 dividend_yield: info.get("dividendYield") 原写法
```

---

## v10 — 2026-08-19 — A/HK 数据源换源：腾讯财经(primary) + mootdx(兜底) + 东财降级

| 属性 | 值 |
|------|-----|
| **父项目** | holdings-briefing v14.41（A/HK 数据源换源） |

### 背景

C1-C7 加固后 A/HK 仍缺价——根因是**东财对大陆住宅 IP 的连接级间歇封锁**（本机在大陆）+ **akshare 未装**。换源根治、不靠换 IP：新增腾讯财经（HTTP、大陆直连、不被封）作 A/HK primary，mootdx（通达信 TCP）作 A股兜底，东财降为最后。

### 改动文件

| 文件 | 改动 |
|------|------|
| `scripts/adapters/tencent_adapter.py` | **新增**：腾讯财经 adapter。`fetch_kline`(fqkline GBK 解码、`qfqday`/`day` 键回退、bar 序 `[date,open,close,high,low,volume]` close 在 index 2)、`fetch_realtime`(qt.gtimg.cn)；代码映射 `sh`/`sz`/`hk`+zfill5；403/429→`RateLimitError` |
| `scripts/adapters/mootdx_adapter.py` | **新增**：通达信 TCP adapter（仅 A股，港股 K 不成熟）。lazy import + `AdapterNotAvailableError`；`bars(frequency=9)` 日线；best-effort 降级（服务器池失效返回 None 不阻塞） |
| `scripts/source_manager.py` | 注册 `TencentAdapter` + `MootdxAdapter` |
| `config/sources.json` | A 链 `tencent→mootdx→efinance→aktools`、HK 链 `tencent→efinance→aktools→yfinance`；新增两条 adapter 配置 |
| `scripts/adapters/__init__.py` | 导出新 adapter |

### 验证

- `fetch.py --lenient --markets A,HK --force` → **6/6 全走 tencent**（513010/588080/588710 + 9992/2631/1888），`_fetch_log` source_health `tencent 100%`、latest 2026-08-18
- 父项目 `pytest tests/test_discipline_conformance.py -q` → 10 passed

### 回滚方法

```bash
git revert <v10 commit>
# 删两个新 adapter + revert source_manager 注册 + sources.json 优先级链 即退「东财-only」旧链
# pip uninstall mootdx 即退依赖
```

### 备注（mootdx 现状）

mootdx（通达信）免费服务器池已大面积失效（38 服务器抽样 5 个仅 1 个 TCP 通且返回空 DataFrame），`bestip` 在 Python 3.14 上因 `asyncio.get_event_loop()` 移除而失败。已接线为 best-effort 兜底，服务器池恢复后自动生效；当前由腾讯独立支撑 A/HK 主链路。

---

## v9 — 2026-08-19 — 数据源加固(C1-C7) + 未来函数修复 + 五问共振重构（随 holdings-briefing v14.38 Phase 1）

| 属性 | 值 |
|------|-----|
| **父项目** | holdings-briefing v14.38（投资决策体系修复 Phase 1） |

### 背景

父项目诊断：旧「六指共振」是反向指标（KDJ≡布林、MACD∝−RSI、「超卖=看多」误标为接飞刀）。同时 A/HK/JP 数据源 08-18 全挂（东财 IP 连接级阻断 + akshare 缺失 + HK secid 未补零）。本版修未来函数 + 去共线性 + 五问共振重构 + 数据源加固。

### 改动文件

| 文件 | 改动 |
|------|------|
| `scripts/indicators.py` | **A1**: `calc_support_resistance` 窗口 `closes[i-5:i+6]`(含 5 根未来)→point-in-time；`_weekly_divergence` 只算一次 MACD；新增 `rolling_ma_series` 唯一口径；**B1**: 六指→五问共振（去 KDJ 共线票、修「超卖=看多」误标） |
| `scripts/adapters/efinance_adapter.py` | **C1**: HK secid 补零 `116.{code.zfill(5)}`；`RemoteDisconnected`→`GeoBlockError` |
| `scripts/fetch.py` | **C2**: `_efinance_secid` HK zfill(5)；**C7**: err_msg 追加各源失败原因（限流 vs 断连） |
| `scripts/adapters/aktools_adapter.py` | **C3**: akshare 缺失/过旧抛 `AdapterNotAvailableError`（区分「没装」vs「抓取失败」） |
| `scripts/source_manager.py` | **C6**: 通用异常日志 DEBUG→WARNING；捕获 GeoBlockError/AdapterNotAvailableError；新增 `per_symbol_status`；health_summary 计入 geo_blocked/unavailable |
| `config/sources.json` | **C5**: HK 链追加 `yfinance` 兜底 |

### 验证

- 父项目 `python -m pytest tests/test_discipline_conformance.py -q` → 10 passed
- 五问共振合成测试：CLEAN_UPTREND → mildly_bullish；CLEAN_DOWNTREND → neutral（旧逻辑误标 bullish，接飞刀已修）

### 回滚方法

```bash
git revert <v9 commit>
# 数据源: sources.json HK 链 + secid 补零小改，逐条 revert；akshare 卸载即退
# 五问重构: revert indicators.py 即退六指
```

---

## v8 — 2026-08-17 — calc_vwap（日内/锚定 VWAP，随 holdings-briefing v14.36 双轨报告三指标）

| 属性 | 值 |
|------|-----|
| **父项目** | holdings-briefing v14.36（日报/周报升级：日内 VWAP + 周报 AVWAP） |

### 背景

日报「日内 VWAP」与周报「AVWAP（锚定 VWAP）」需要典型价加权累计，但 `indicators.py` 无 VWAP 函数。新增 `calc_vwap`，纯 list 实现（对齐现有 `calc_ma` 接口，不依赖 pandas/numpy）。

### 改动文件

| 文件 | 改动 |
|------|------|
| `scripts/indicators.py` | **新增** `calc_vwap(highs, lows, closes, volumes, start_idx=0, mode="intraday")`：`typical=(H+L+C)/3`，逐 bar 累计 `Σ(typical×vol)/Σ(vol)`；`mode="intraday"` 单日序列、`mode="anchor"` 从 `start_idx` 起不重置；返回 `round(pv/vol, 4)` |

### 验证

- `python -m pytest ../tests/ -q` → 56 passed（含 `tests/test_stream_b_upgrade.py` 的 `test_calc_vwap_intraday`/`test_calc_vwap_anchor` 已知序列验算）
- 纯新增，日线 `calc_*` 零行为变化

### 回滚方法

```bash
git revert <v8 commit>
# calc_vwap 为纯新增函数，删除即回滚；父项目 obsidian_writer 经 importlib 加载、缺失降级 None（不阻断）
```

---

## v7 — 2026-08-16 — 周线 OHLCV 聚合（随 holdings-briefing v14.28 Phase 4 反事实引擎）

| 属性 | 值 |
|------|-----|
| **父项目** | holdings-briefing v14.28（Phase 4 反事实损失归因，周线破位规则） |

### 背景

反事实引擎的「周线破位」规则（连续 2 周收盘低于周 MA60）需要周线聚合，但 `indicators.py` 原本只有日线 `calc_*`。新增点状周线聚合（ISO 周、每周最后一个交易日），供 loss_attribution 回溯消费，无 lookahead。

### 改动文件

| 文件 | 改动 |
|------|------|
| `scripts/indicators.py` | **新增** `calc_weekly_ohlc()`（周 OHLCV 聚合）、`weekly_ma_series()`（周简单均线，前 period-1 根返回 0）、周 RSI/MACD/顶底背离标记；纯函数吃 list，不读文件、不写缓存 |

### 验证

- `python -m pytest ../tests/ -q` → 29 passed（含 13 新增反事实测试，其中周线破位路径复用本函数）
- 纯新增，日线 `calc_*` 零行为变化（父项目零行为变化保证）

### 回滚方法

```bash
git revert <v7 commit>
# indicators.py 周线函数为纯新增，删除即回滚；日线消费方不受影响
```

---

## v6 — 2026-08-14 — Twelve Data + finnhub 独立源 key 接入（免费档覆盖实测）

| 属性 | 值 |
|------|-----|
| **父项目** | holdings-briefing v14.8（P3/P4 独立源 key + fallback 链） |

### 背景

plan §2.4 目标把 Twelve Data 作为日股/欧股的独立 fallback（`yfinance → twelve_data`）。实测（2026-08-14）发现两个关键事实：

1. **Twelve Data 免费档仅覆盖美股**——东京 (JPX)、港交所 (HKEX)、台湾 (TWSE)、斯德哥尔摩 (XSTO) 均需 Pro/Venture 付费档。因此 Twelve Data 只能作为**美股第三独立源**（800 次/天，远优于 alpha_vantage 的 25 次/天），JP/EU 独立源仍是缺口。
2. **finnhub 免费档不含 `/stock/candle`（历史 OHLCV）**——`/quote` 正常返回（key 有效），但 `/stock/candle` 返回 403 "You don't have access"。故 `FinnhubAdapter.fetch_kline` 在免费档下恒返回 None，仅能降级到 twelvedata/alpha_vantage。

### 改动文件

| 文件 | 改动 |
|------|------|
| `scripts/adapters/twelvedata_adapter.py` | 新增：Twelve Data time_series adapter。`supports_market` 仅 US（诚实反映免费档覆盖）；429→cooldown、401→KeyInvalidError、404/付费档→静默降级；最新在前→归一化为日期升序 |
| `scripts/adapters/finnhub_adapter.py` | docstring 补充免费档限制：`fetch_kline` 免费档恒返回 None（candle 付费），仅 quote/company_profile2/news 可用，key 本身有效 |
| `scripts/source_manager.py` | `_register_defaults()` 注册 `TwelveDataAdapter` |
| `config/sources.json` | 全局 priority 插入 `twelvedata`（finnhub 之后、alpha_vantage 之前）；新增 `twelvedata` adapter 配置，note 标注「免费档 US only，JP/EU 仍是缺口」 |
| `config/keys.yaml` | 填入 `twelvedata_api_key` + `finnhub_api_key`（git-ignored，不入库） |

### 验证

- `TwelveDataAdapter.fetch_kline('NOK', 'US')` → 10 bars 升序，close 10.56 与 indicators 一致 ✅
- US 四只持仓 NOK/TSLA/LRCX/SGOV 全部可抓（含 ETF SGOV）✅
- `FinnhubAdapter` key 有效性：`/quote?symbol=AAPL` 正常返回 ✅；`/stock/candle?symbol=NOK` 返回 403（免费档无 OHLCV）⚠️
- `SourceManager.get_priority('US')` → `[yfinance, yahoo_chart, finnhub, twelvedata, alpha_vantage]` ✅
- `get_priority('JP')` → `[yfinance, yahoo_chart]`（twelvedata 被正确过滤，缺口如实暴露）✅
- `gh secret set TWELVEDATA_API_KEY` + `FINNHUB_API_KEY` 已配置于 `market-data-collector` ✅

### 回滚方法

```bash
cd D:\holdings-briefing\market_data && git revert <v6 commit>
# keys.yaml 为 git-ignored，不影响回滚
```

### 待办（缺口）

- **JP 独立源**：Twelve Data 免费档不含东京；finnhub/alpha_vantage 免费档仅美股。需付费档或另寻免费独立源（用户已接受/暂缓）。
- **finnhub OHLCV**：免费档无 candle，key 仅可用于 fetch_realtime / fetch_fundamentals 扩展（P10 备用方向），不是 OHLCV 逃生舱。

---

## v5 — 2026-08-13 — A股交易日历扩展到 2020–2026（多年度休市日）

| 属性 | 值 |
|------|-----|
| **父项目** | holdings-briefing v14.6（cache_status 假阳性告警修复） |

### 背景

`cache_status()` 用「工作日数」估算应有交易日，把 A股节假日误算为「缺失」。A股缓存跨 2020–2026，而 `CN_HOLIDAYS_2026` 只含 2026，导致 513010/588080 误报「缺失 95/105 天」。

### 改动文件

| 文件 | 改动 |
|------|------|
| `scripts/utils/calendar_utils.py` | `CN_HOLIDAYS_2026` → `CN_HOLIDAYS`，补 2020–2025 各年休市日（仅工作日闭市日；周末由 `is_trading_day` 的 weekend 检查覆盖）；`TradingCalendar.__init__` 引用同步更新 |

### 验证

- `--cache-status`：513010 missing 95→3、588080 105→3（均 < 20 告警阈值）✅

### 回滚方法

```bash
cd D:\holdings-briefing\market_data && git revert <v5 commit>
```

---

## v4 — 2026-08-13 — 死代码清理（随 holdings-briefing v14.3）

| 属性 | 值 |
|------|-----|
| **父项目** | holdings-briefing v14.3（Phase 3 死代码清理 · M17） |

### 改动文件

| 文件 | 改动 |
|------|------|
| `scripts/fetch.py` | 删除死函数 `fetch_efinance_realtime`（全仓零调用；efinance 实时行情已由 source_manager / `EFinanceAdapter` 路径替代） |

### 保留说明

`fetch_stooq_history` 未删除 —— 仍被 holdings-briefing `src/report/data_collector.py` 的 backfill 路径（US 回退 / JP 主源）调用。

### 回滚方法

```bash
cd D:\holdings-briefing\market_data && git revert <M17 commit>
```

---

## v3 — 2026-08-09 — CI 告警代码清理（随 holdings-briefing v13）

| 属性 | 值 |
|------|-----|
| **父项目** | holdings-briefing v13 |

### 改动文件

| 文件 | 改动 |
|------|------|
| `.github/workflows/fetch-daily.yml` | 清理 inline webhook Python 代码，改为结构化调用（待 vendored wechat_alert.py 后切换） |

### 回滚方法

```bash
git revert <commit>
```

---

## v2 — 2026-07-31 — 本地抓取管线 + 币种后缀回退 + CI schedule 禁用

| 属性 | 值 |
|------|-----|
| **父项目** | holdings-briefing v9 |
| **涉及仓库** | market-data-collector |

### 改动文件

| Commit | 文件 | 改动 |
|--------|------|------|
| `a080813` | `scripts/fetch_local.py` | 新建 — 本地一体抓取管线 (sync→fetch→indicators→push) |
| `992edcf` | `scripts/fetch_local.py` | 修复 — fetch.py 从 4次/市场 改为 1次全局调用 |
| `a080813` | `scripts/fetch.py` | `CURRENCY_SUFFIX_MAP` + 币种→交易所后缀回退 (SEK→.ST 等) |
| `a080813` | `scripts/adapters/yfinance_adapter.py` | 北欧交易所后缀候选列表 |
| `a080813` | `.github/workflows/fetch-daily.yml` | schedule 禁用，保留 workflow_dispatch |
| `a080813` | `.github/workflows/fetch-weekly.yml` | schedule 禁用，保留 workflow_dispatch |
| `a080813` | `config/holdings.json` | 同步 12 只持仓（含 currency 字段，6981 JP/JPY） |
| `a080813` | `.gitignore` | 新增 `logs/` |

### 关键结果

- 本地抓取恢复：A 股 efinance 2/2 OK（之前 CI 上 0%）
- 数据抓取入口统一：仅 fetch_local.py 写入 data/
- 币种后缀回退就绪：SIVE (SEK→.ST) 等北欧股票可自动适配 yfinance
- CI schedule 禁用：不再重复抓取

### 回滚方法

```bash
cd D:\holdings-briefing\market_data && git revert 992edcf
```

---

## v1 — 2026-07-16 — 多源适配器 + SourceManager + Key 管理

| 属性 | 值 |
|------|-----|
| **父项目** | holdings-briefing v7 |
| **涉及仓库** | market-data-collector |

### 改动文件

| Commit | 文件 | 改动 |
|--------|------|------|
| `64c0ecf` | `scripts/key_loader.py` | 新建 — 子模块独立 key_loader，env > keys.yaml 优先级 |
| `972dd65` | `config/keys.yaml` | 新建 — 本地 API key 存储（git-ignored） |
| `7126fed` | `scripts/fetch.py` | efinance 加入优先级，per-market source overrides |
| `a1c67cf` | `scripts/source_manager.py` | 新建 — 多源调度器 + AlphaVantageAdapter + 健康统计 |
| `a1c67cf` | `scripts/adapters/` (5文件) | 新建 — BaseAdapter + YFinance/Stooq/EFinance/AlphaVantage 适配器 |
| `f2d8a4a` | `scripts/fetch.py` | Rate limiter 增加到 1.5s 缓解 yfinance 限流 |
| `c879978` | `scripts/fetch.py` | yfinance 错误分类、5天回退、stooq 市场感知后缀、--lenient 标志 |
| `4be0f40` | `.gitignore` | data/ 加入 gitignore，per_symbol log 记录 quote_date |

### 关键结果

- 数据采集恢复：0/13 → 8/13 (yfinance) → 6/6 US via alpha_vantage
- 多源自动回退：primary → fallback 无人工干预
- 健康统计：per-source 成功率追踪

### 回滚方法

```bash
cd D:\holdings-briefing\market_data && git revert 64c0ecf
```

---

## v0.2 — 2026-07-07 — Stooq 回退 + Obsidian 导出

| 属性 | 值 |
|------|-----|
| **父项目** | holdings-briefing v6 |
| **Commit** | `486d518` |

### 改动文件

| 文件 | 改动 |
|------|------|
| `scripts/fetch.py` | 新增 Stooq CSV 备用源、sources.json 配置优先级、错误回退逻辑 |
| `config/sources.json` | 新建 — 数据源优先级配置，默认 yfinance -> stooq |
| `scripts/export_to_obsidian.py` | 新建 — Obsidian 导出脚本 |
| `config/holdings.json` | 同步本地 holdings 更新 |

### 回滚方法

```bash
cd D:\holdings-briefing\market_data && git revert 486d518
```

---

## v0.1 — 2026-07-03 — JP 市场支持

| 属性 | 值 |
|------|-----|
| **父项目** | holdings-briefing v5 |
| **Commit** | `66dd284` |

### 改动文件

| 文件 | 改动 |
|------|------|
| `scripts/fetch.py` | JP 收盘时间(14:00 BJT)、.T 后缀、JPY、yfinance 抓取 |
| `scripts/utils.py` | TSE 2026 节假日、交易日判断 |
| `config/macro.json` | ^N225 日经225 宏观指标 |
| `config/holdings.json` | 6981.T 村田製作所 |

### 回滚方法

```bash
cd D:\holdings-briefing\market_data && git revert 66dd284
```