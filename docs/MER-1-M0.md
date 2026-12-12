# MER-1 M0｜多交易所研究预检

2026-12-12 · 基线 [c9b9d2e](https://github.com/Tutdy66I/quant-lab/commit/c9b9d2eae59c3baa9648b76a071d6e047559c70d) · 所有者 13:55（UTC+8）授权。

**Conditional Go：只限统一契约及纯离线适配器。** 三家官方文档支持目标能力，未调用任何交易所行情接口，未验证实际可达性、留存覆盖或历史数据质量。正式研究仍为 `insufficient_evidence`；真实采集、生产、部署、实盘仍不放行。不得接入账户、密钥、资产、持仓、订单或资金，不新增权限、依赖、基础设施或定时任务。Phase 3C-1、QLIB-1A、POR-1 部署和旧实例原限制不变。不更改 #28、#35、#36 或冻结证据，不自行合并。

## 现有工程与缺口

| 可复用 | 不直接复用为统一契约 |
| --- | --- |
| `strategies/market_data.py`：Kraken 日线连续性、OHLC 区间校验；`strategies/history.py` 及 `strategies/cross_source.py`：冻结数据与 Coinbase 独立对齐 | 旧日线用秒和 float；要求当前开盘行；不能承载毫秒级跨场所合约和价格类型 |
| `strategies/derivatives_data.py`：Binance 现货、OI、成交方向、资金费率的原始响应与验证 | BTCUSDT 特定快照；不是三家通用客户端，未覆盖完整 mark/index K 线族；不运行旧 collector |
| `research/archive_normalizer.py`、`archive_observer.py`：精确数值、SHA-256、冲突与修订保留、as-of 回放 | 归档规格和授权不迁移；不启动 observer、复用其生产路径或把当前元数据回填到过去 |
| `strategies/offline_evaluation.py`：成本配置、数据/引擎指纹与重放；`tools/check_health.py`：标准库离线检查及 POR-1 | 与 QRI-1 共享方法而非共享许可；本轮不改策略、成本、协议或 CI |

已核对开放 Draft：[#28](https://github.com/Tutdy66I/quant-lab/pull/28)、[#35](https://github.com/Tutdy66I/quant-lab/pull/35)、[#36](https://github.com/Tutdy66I/quant-lab/pull/36)。MER-1 首批只增加文档；后续适配器独立模块，不与 QRI-1 同时改动引擎。

## 能力矩阵（文档级，非在线见证）

| 维度 | Binance：主源 | Bybit：独立核验 | OKX：第三源 |
| --- | --- | --- | --- |
| 成交 OHLCV | Spot `/api/v3/klines`，强制 UTC，最多 1000；USDⓈ-M `/fapi/v1/klines`；显式筛 USDT 永续，不能混交割或 COIN-M | V5 `/v5/market/kline`，显式 spot / linear（默认 linear 不可接受）；max 1000，按开盘时间倒序 | `/api/v5/market/candles` / `history-candles` 每页 max 300，近端 1440 条；`after` 向旧、`before` 向新；`1Dutc` 避免默认 UTC+8 日线 |
| 标记 / 指数 | `/fapi/v1/markPriceKlines` / `indexPriceKlines`，区分 symbol / pair，忽略占位成交字段 | `mark-price-kline` / `index-price-kline`，linear / inverse，纯价格 | mark/index 的历史端点独立、各 max 100，价格与确认位；指数标识从元数据查证，与合约代码分离 |
| 收盘 | REST 不靠隐式最后一行，使用原 close time、规范 end exclusive、捕获 as-of 与延迟保护 | REST 没有 confirm，未收盘 close 是最近成交价；显式 derived 校验，不把 WS 标志假定到 REST | 明确 `confirm=1` 且落盘时间门禁通过；独立缓存可能造成后请求返回更旧数据 |
| 成交量 | 现货与线性永续保留 base/quote；逆向不进首批 | Spot/linear 的 volume 为 base、turnover 为 quote；inverse 口径反转，首批排除 | spot 原 vol 为 base；衍生品原 vol 是张数；volCcy 为基础币、volCcyQuote 为报价币。三者分开，不盲乘面值 |
| 资金费率（M5） | `/fapi/v1/fundingRate`，按 fundingTime 显式页边界和预算，端点按页大小使用不同速率限制 | `/v5/market/funding/history` max 200，不能只传 startTime；由工具元数据与事件验证周期 | `/api/v5/public/funding-rate-history`，max 400、最多三个月；保留 realizedRate 与预测字段区别 |
| 速率和错误 | 观察请求权重与 Retry-After；429 有界退避，418/权限/地区限制停写 | 解析 HTTP 与 JSON（如 10006）；仅确认频控型 403 才按文档冷却；普通限制停 | 解析 HTTP 与业务码（如 50011）；不同端点预算分离；失败不报完整 |

来源（2026-12-12 查阅）：[Binance Spot](https://developers.binance.com/en/docs/catalog/core-trading-spot-trading/api/rest-api/market)、[API 通则](https://developers.binance.com/en/docs/products/spot/rest-api)、[USDⓈ-M](https://developers.binance.com/en/docs/catalog/core-trading-derivatives-trading-usd-s-m-futures/api/rest-api/market-data)；[Bybit 成交](https://bybit-exchange.github.io/docs/v5/market/kline)、[标记](https://bybit-exchange.github.io/docs/v5/market/mark-kline)、[指数](https://bybit-exchange.github.io/docs/v5/market/index-kline)、[单位 FAQ](https://bybit-exchange.github.io/docs/faq#what-is-the-difference-between-turnover-and-volume)、[资金费率](https://bybit-exchange.github.io/docs/v5/market/history-fund-rate)、[限流](https://bybit-exchange.github.io/docs/v5/rate-limit)；[OKX 市场](https://www.okx.com/docs-v5/en/#order-book-trading-market-data-get-candlesticks-history)、[标记](https://www.okx.com/docs-v5/en/#public-data-rest-api-get-mark-price-candlesticks-history)、[指数](https://www.okx.com/docs-v5/en/#public-data-rest-api-get-index-candlesticks-history)、[资金费率](https://www.okx.com/docs-v5/en/#public-data-rest-api-get-funding-rate-history)。

插件预检仅查看可见工具声明：Binance 有 spot/USDⓈ-M trade/mark/index/funding；Bybit 有 K 线、资金费率、工具和盘口；OKX 可见图表/对比/排行，不假定可输出原始 mark/index/funding 请求证据。三家均未执行插件请求。插件是人工交叉核验点，不是 Python、Codex、Actions 依赖，不将其摘要/投资建议写入策略验证。

## 数据契约草案 v0

- **SeriesKey**：`venue, instrument_id, market_type, base, quote, settle, contract_family, price_type, interval, bar_anchor=UTC`；行主键再加 `open_ms`。保存版本化的 symbol/合约面值/乘数币种/上市状态，附观测时间。BTCUSDT 与 BTC-USDT 可在同币种、同市场口径下对照，不拼接；USD 与 USDT、现货与永续、线性与反向、成交/标记/指数不可互换。
- **Bar**：UTC epoch 整数毫秒，`[open_ms, end_ms)`；精确 Decimal 以规范十进制字符串序列化，从原始字符串解析，禁止 NaN/Inf/bool、非正价格、不一致 OHLC、负量；量字段 `volume_base / volume_quote / volume_contracts` 各附单位和可空约束，未知和不适用记 null，不记零。第一版固定时长 1m/1h；1d 仅在 UTC 开盘锚点通过跨场所验证后加入；不支持的周期拒绝。
- **闭合与可用性**：`closed, closure_evidence, as_of_ms, available_at_ms, first_observed_at_ms`，无显式确认的适配器按捕获时钟、bar end 和预设安全余量推导并标来源。未知/暂态不进研究输入。回测只能在决策时刻已可知后使用；回补的历史响应不能用 open time 冒充当时发布，没证据就标未知。
- **RawReceipt / Snapshot**：留公开 host/path、精确参数、请求标识与页方向、接受时间 UTC、响应状态、必要限流头、原始响应字节/字节数/SHA-256（记录哈希所指字节层）、解析器版本、元数据版本、行引用、窗口、排除与缺失清单、规范化结果指纹。内容寻址，快照以 manifest 最后提交并写后回读，崩溃遗留不视为完成，修订新版本指向前序而不覆盖。SHA-256 证明字节同一，不代替来源认证或科研验收。
- **样本对齐**：半开窗、单调游标、有界预算、相同重复去重、冲突重复隔离且保留两份。开盘集合按各源先检缺，同窗交集用于对照但必须报告各源缺失及排除数；不填零、不前向填补价格、不用其他交易所覆盖主源。资金费率事件另表，区分实现/预测与事件/观测时间。

## 风险与阶段验收

| 阶段 | 最低退出标准和停点 |
| --- | --- |
| M0 | 证据锁定到 main；有官方出处的接口矩阵、候选冲突记录和离线回归；可达性、分辨率真实覆盖、条款/再分发和历史可用时间仍待证。不因文档可访问或插件安装认定 API 可达。 |
| M1 | 在独立模块中解析三家纯合成响应，不包含 HTTP 请求入口；手算覆盖 spot/linear trade、mark/index 空成交量、日期锚点、逆序与边界页。反例必能拒绝单位调换、错市场、错价格源、错误精度、未闭合、游标不进及冲突重复；专项、既有全量、双平台 CI、POR-1，独立复核。 |
| M2 | 合成快照端到端，幂等复验、原字节被改、缺页、manifest 失败、修订、未完整恢复、伪造未来发布等故障分离；真实覆盖、权限/来源条款和许可留待明确授权后的最小只读验收。 |
| M3 | BTC/ETH 基线：先登记假设、特征可用时间、固定窗口/成本/评价族；合成下穿、跳空、不可见未来、成本压力反例通过。未独立放行不跑正式历史研究。 |
| M4 | 获专项授权后冻结训练/验证/样本外切分，Walk-forward 隔离与预热契约、各所独立留出，同窗同类型同成本，报告样本缺失、效果区间与失败结果，控制多重检验；不据此推断实盘。 |
| M5 | 明确资金周期、实现/预测、盘口时点、量/成本单位；费用、价差、滑点与资金费率不重复，费率与流动性压力分开。窄历史不得拼接至长窗口制造证据。 |
| M6 | 独立审查者从锁定代码/快照重放，验收档案含 SHA、协议、失败结果、证据可达性；分别签收工程、科研、合并授权，生产/实盘继续 No-Go。 |

下一步在既有 09:30 研发节奏内排入 MER-1 M1 离线契约和可手算的合成反例，不新增排程，不挤掉待审的 QRI-1。正式历史、连接预检和策略研究仍按既有门禁，不由 M0 结论放行。

## M0 执行证据

- 在包含冻结基线的隔离完整 Git 副本检出上述 main，Python 3.12.16 执行 `python -B tools/check_health.py`：256 项，252 通过、4 跳过；POR-1 manifest、补丁及 7/7 重建文件复验通过。既有冻结快照只读重放，不是新历史研究。原始完整运行日志 SHA-256 `def4de32993c38f3e8e12747e977450d915bcb6e700f5ddbcc0520ff1e33ee83`。
- 先用无 Git 元数据的归档副本预跑时，POR-1 和一项冻结历史重放缺少 Git 提交而失败；改用同一 HEAD 的完整历史副本后通过。未修改源代码、回归或冻结文件。
- [基线 CI](https://github.com/Tutdy66I/quant-lab/actions/runs/48690731393)；Draft 候选 CI 以 GitHub 对应提交记录为准。该文档和测试通过不等于独立工程验收、研究许可或合并授权。
