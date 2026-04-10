# quant-market
Real-time financial market data pipeline: RSS news, SEC filings, Reddit sentiment, and macro indicators — built for quantitative research and RL-driven trading models.

# MarketSense - 市场感知 AI 技能

MarketSense 是一个开源的市场资讯聚合与分析系统，专为 OpenClaw AI 助手设计。它能自动抓取财经新闻、SEC 监管文件、社交媒体讨论及宏观经济数据，并通过 NLP 分析提炼关键信号。

## 特性
- 📰 多源数据聚合（Reuters, Bloomberg, SEC, Reddit, X, FRED）
- 🤖 内置 FinBERT 情感分析与实体识别
- 🔍 全文搜索支持（Meilisearch）
- ⏰ 可配置的定时调度
- 🔌 无缝集成 OpenClaw 技能系统

## 快速开始
### 1. 安装依赖
```bash
pip install -r requirements.txt
```

### 2. 配置文件
```bash
cp skills/marketsense/config.example.yaml skills/marketsense/config.yaml
# 编辑 config.yaml 填入 API 密钥
```

### 3. 启动服务
```bash
# 启动 API 服务
python skills/marketsense/scripts/api/server.py

# 或运行一次性数据采集
python skills/marketsense/scripts/main.py crawl --source all
```

好的，我理解了。参考 `quant-trade` 的项目结构，我们可以将 MarketSense 重构为更符合开源项目最佳实践的形式：

- **核心代码放在 `skills/marketsense/scripts/` 下**，便于作为 OpenClaw 技能分发。
- **数据、日志、缓存统一放在 `data/marketsense/` 下**。
- **配置使用 YAML 文件**，支持示例配置。
- **提供清晰的 README 和测试入口**。

下面是完整的项目结构和核心代码实现。

---

## 📁 优化后的项目结构

```
marketsense/
├── README.md
├── README-zh.md
├── LICENSE
├── requirements.txt
├── assets/                           # 文档图片
│   └── architecture.png
├── data/                             # 所有数据存储
│   └── marketsense/
│       ├── db/                       # SQLite / PostgreSQL 数据
│       ├── logs/                     # 日志文件
│       ├── cache/                    # 请求缓存
│       └── models/                   # 下载的 NLP 模型缓存
├── tests/                            # 测试脚本
│   ├── test_all.py
│   ├── test_crawlers.py
│   └── test_processors.py
└── skills/
    └── marketsense/
        ├── SKILL.md                  # OpenClaw 技能描述（英文）
        ├── SKILL-zh.md               # 中文技能描述
        ├── config.yaml               # 实际配置（不提交敏感信息）
        ├── config.example.yaml       # 配置模板（提交到 Git）
        ├── hooks/                    # 预留钩子脚本
        └── scripts/
            ├── main.py               # 统一 CLI 入口
            ├── core/                 # 核心配置与基础类
            │   ├── __init__.py
            │   ├── config.py         # 配置加载器
            │   ├── models.py         # ORM 模型
            │   └── base_crawler.py   # 爬虫基类
            ├── crawlers/             # 数据爬取模块
            │   ├── __init__.py
            │   ├── rss_crawler.py
            │   ├── sec_crawler.py
            │   ├── social_crawler.py
            │   └── macro_crawler.py
            ├── processors/           # 数据处理模块
            │   ├── __init__.py
            │   ├── scheduler.py      # 定时调度
            │   ├── nlp_engine.py     # 情感分析/实体识别
            │   └── deduplicator.py   # 去重清洗
            ├── storage/              # 数据存取模块
            │   ├── __init__.py
            │   ├── db_client.py      # PostgreSQL/SQLite 操作
            │   ├── redis_client.py   # Redis 缓存队列
            │   └── search_client.py  # Meilisearch 全文索引
            ├── api/                  # FastAPI 服务
            │   ├── __init__.py
            │   └── server.py
            └── utils/                # 辅助工具
                ├── __init__.py
                ├── logger.py
                └── helpers.py
```

---

## 1. 根目录文件

### `requirements.txt`

```
# Core
python-dotenv>=1.0.0
pyyaml>=6.0.1
pydantic>=2.5.0
sqlalchemy>=2.0.23
psycopg2-binary>=2.9.9
redis>=5.0.1
meilisearch>=0.28.4
click>=8.1.7

# Crawlers
feedparser>=6.0.11
httpx>=0.25.2
sec-edgar-api>=1.1.0
praw>=7.7.1
tweepy>=4.14.0
yfinance>=0.2.36
fredapi>=0.5.2

# Processors
apscheduler>=3.10.4
transformers>=4.36.0
torch>=2.1.0
vaderSentiment>=3.3.2
spacy>=3.7.2

# API
fastapi>=0.105.0
uvicorn>=0.24.0

# Testing
pytest>=7.4.0
pytest-asyncio>=0.21.0
```

### `README-zh.md` (概要)

```markdown
# MarketSense - 市场感知 AI 技能

MarketSense 是一个开源的市场资讯聚合与分析系统，专为 OpenClaw AI 助手设计。它能自动抓取财经新闻、SEC 监管文件、社交媒体讨论及宏观经济数据，并通过 NLP 分析提炼关键信号。

## 特性
- 📰 多源数据聚合（Reuters, Bloomberg, SEC, Reddit, X, FRED）
- 🤖 内置 FinBERT 情感分析与实体识别
- 🔍 全文搜索支持（Meilisearch）
- ⏰ 可配置的定时调度
- 🔌 无缝集成 OpenClaw 技能系统

## 快速开始
### 1. 安装依赖
```bash
pip install -r requirements.txt
```

### 2. 配置文件
```bash
cp skills/marketsense/config.example.yaml skills/marketsense/config.yaml
# 编辑 config.yaml 填入 API 密钥
```

### 3. 启动服务
```bash
# 启动 API 服务
python skills/marketsense/scripts/api/server.py

# 或运行一次性数据采集
python skills/marketsense/scripts/main.py crawl --source all
```

## 与 OpenClaw 集成
将 `skills/marketsense/` 目录复制到 `~/.openclaw/workspace/skills/` 即可激活技能。
```
