# 阶段 7 · 服务器后端部署步骤（文档）

只写事实与命令；不写任何密钥/密码值。依据：`stage7_server_checklist.md`、`docs/qa4_server_deploy_record.md`、以及 `qa4/backend` / `qa4/frontend` 当前代码。  
**不连服务器执行；本文本身不构成已部署证明。**

服务器约定路径（与既有 qa4 ES/图谱部署一致）：

| 项 | 路径 |
|---|---|
| 代码（sparse clone） | `/opt/qa4_repo`（含 `qa4/`） |
| 后端工作目录 | `/opt/qa4_repo/qa4/backend` |
| 数据根（建议） | `/opt/qa4_repo/qa4/data` |
| Python venv | `/opt/qa4_venv` |
| 环境文件（仓库外） | `/etc/qa4/qa4.env`（权限 `600`） |
| 日志 | `/opt/qa4_logs` |
| 前端静态 | `/opt/qa4_frontend/dist` |
| 后端监听 | `127.0.0.1:8030` |

根路径约定：`qa4_root` = `/opt/qa4_repo/qa4`；`data_dir` = `QA4_DATA_DIR` 或默认 `{qa4_root}/data`。  
本机对照：仓库在 `G:\copypan`，数据在 `G:\copypan\qa4\data\...`（`qa4/.gitignore` 的 `/data/` 忽略整树，**不进 git**）。

---

## 1. Python 兼容（服务器 3.10.12）

### 1.1 3.11+ 特性扫描结果

在 `qa4/backend` 运行时相关 `.py` 检索：`tomllib`、`datetime.UTC`、`ExceptionGroup` / `except *`、`typing.Self`、`StrEnum`、`asyncio.TaskGroup` 等。

**结果：未发现。**（`zoneinfo.ZoneInfo` 为 3.9+，3.10.12 可用。）

### 1.2 在 3.10 上安装依赖

```bash
sudo python3.10 -m venv /opt/qa4_venv
sudo /opt/qa4_venv/bin/pip install -U pip
sudo /opt/qa4_venv/bin/pip install -r /opt/qa4_repo/qa4/backend/requirements.txt
```

---

## 2. 运行时依赖清单

下表覆盖 **进程启动 + 正常问答** 会读的本机数据与外部索引（不含仅离线 `tools/` 探针）。  
「服务器应放」以 `QA4_DATA_DIR=/opt/qa4_repo/qa4/data` 为例。

| 依赖 | 代码默认路径 | 环境变量 | 本机实际位置 | 服务器必需？ | 缺了会怎样 | 服务器应放 | 怎么传 |
|---|---|---|---|---|---|---|---|
| **reading_json** | `{data_dir}/reading_json` | `QA4_READING_JSON_DIR` | `qa4/data/reading_json`（约 4579 文件） | **必需**（生命读经/节期定向） | 定向 not_found / 目录不存在说明；进程仍启 | `/opt/qa4_repo/qa4/data/reading_json` | **需手动传**（已打 `qa4_json_data_*.tar.gz`） |
| **reading_json_supplement** | `{data_dir}/reading_json_supplement` | `QA4_READING_SUPPLEMENT_DIR` | `qa4/data/reading_json_supplement`（约 47 文件） | **仅个别**（补篇覆盖） | 无补篇时跳过；主目录仍可用 | 同根 `reading_json_supplement` | **需手动传**（同上包） |
| **map_note_json** | `{data_dir}/map_note_json` | `QA4_MAP_NOTE_JSON_DIR` | `qa4/data/map_note_json`（约 3501 文件） | **仅个别**（话题注解） | 启动继续；话题注解请求失败/预建日志报错 | 同根 `map_note_json` | **需手动传**（同上包） |
| **zhi_shi_html / read_life_v2** | `{data_dir}/zhi_shi_html/read_life_v2` | `QA4_LIFE_HTML_DIR` | `qa4/data/zhi_shi_html/read_life_v2`（1984 文件） | **可缺**（当前定向不读） | 见 §4；`life_study()` 已改走 reading_json | 同根 `zhi_shi_html/read_life_v2`（checklist 仍建议传） | **需手动传**（不在本次 json 包内） |
| **lookups（QA4_LOOKUP_DIR）** | `{qa4_root}/data/lookups`（**不**跟 DATA_DIR） | `QA4_LOOKUP_DIR` | `qa4/data/lookups`（含 MANIFEST + lexicon 等） | **必需**（普通真理问答核对） | `build_deps` 捕获后 `lookups=None`，步骤 3/4/5 降级；`/readyz` lookups 失败；**不**因缺查表而拒启进程 | `/opt/qa4_repo/qa4/data/lookups` | **需手动传**（gitignore） |
| **lookups/aliases.json** | `backend/lookups/aliases.json` | 无 | 仓库内 | **必需**（随代码） | 查表加载失败 → 同上降级 | 随 git sparse | **git 已含** |
| **bible_data** | `{data_dir}/bible_data` | 仅随 `QA4_DATA_DIR` | `qa4/data/bible_data` | **必需**（经文/注解） | `bible=None`，经文定向降级/失败 | 同根 `bible_data` | **需手动传** |
| **graph_annotations** | `{data_dir}/graph_annotations`；读 `truth_dictionary_3a3b.json` | `QA4_GRAPH_ANNOTATIONS_DIR` | `qa4/data/graph_annotations/` | **必需**（3a 定义/反查；可空库降级） | `DefinitionStore.available=False`，定义空；不崩 | 同根 `graph_annotations` | **需手动传**（gitignore；曾放 transfer） |
| **诗歌目录 JSON** | 硬编码默认 `G:\PanAI4.0专用\...\chunks_hymns.json`；**可被 env 覆盖** | `QA4_HYMN_CATALOG_JSON` | 本机默认 Windows 路径（约 6.4MB） | **服务器必需**（设 env + 传文件） | 未设且默认路径不存在 → `FileNotFoundError`（含「请设置 QA4_HYMN_CATALOG_JSON」）；诗歌题「诗歌目录不可用」 | `/opt/qa4_repo/qa4/data/hymns/chunks_hymns.json` | **需手动传**；设 `QA4_HYMN_CATALOG_JSON` 指向该文件 |
| **ES 诗歌检索索引** | 逻辑名 `hymns` → `qa4_hymns`（`index_map.json`） | `QA4_ES_*` | qa4-es 容器 | **仅诗歌取词/正文** | 目录核对过后取篇失败 | 已在 qa4-es | ES 已导入则无需再传文件 |
| **ES 诗歌目录索引（catalog）** | 代码常量 `DEFAULT_INDEX="panai4_hymns"` | 无 | 本机旧名；服务器为 `qa4_hymns` | 设计上可替代 JSON，**但调用方未传 `es=`** | 见 §10 | — | 需改代码才走 ES |
| **其它 ES 索引** | `outline_12490`→`qa4_outline_12490`（searchable:false）、`outline_feasts`、`bible`、`text_*`、`map_note` 等 | `QA4_ES_*` | qa4-es | **必需**（普通检索）；map_note ES ≠ 本地话题 JSON | 检索空/降级；进程可启 | 已在 qa4-es | 已导入 |
| **Neo4j** | URI 环境变量 | `QA4_NEO4J_*` | qa4-neo4j `:7689` | **必需**（反查/辩理）；可降级 | ping 失败 → ready 降级；功能空 | 已有容器 | 已有 dump |
| **Redis** | URL 环境变量；前缀默认 `qa4:` | `QA4_REDIS_URL`、`QA4_REDIS_PREFIX` | 本机 `127.0.0.1:6381` DB **0** | **强烈建议**（缓存/限流）；空 URL→MemoryStore | 无持久缓存/跨进程限流弱 | 专用 `qa4-redis` | compose；见 §3 Redis |
| **价格表** | `backend/config/prices.json` | `QA4_PRICES_PATH` | 仓库内 | **必需**（计费字段） | 计费路径异常 / `price_missing` | 随代码 | **git 已含** |
| **pipeline / retrieval / 其它 config JSON** | `backend/config/*.json` | 无（prices 除外） | 仓库内 | **必需** | 缺关键文件则 `get_settings`/`build_deps` 失败 → 流水线 503 | 随代码 | **git 已含** |
| **prompts** | `backend/prompts/registry.json` + `texts/` | `QA4_PROMPT_CHANNEL` | 仓库内 | **必需**（LLM 步） | live+占位 → 503；registry 坏 → deps 失败 | 随代码 | **git 已含** |
| **用户库 SQLite** | `{data_dir}/qa4_users.db` | 随 `QA4_DATA_DIR` | 运行时生成 | **必需**（可写目录） | 目录不可写则鉴权失败 | 同 data 根（自动建） | 无需传；保可写 |
| **traces SQLite** | `{data_dir}/qa4_traces.db` | 随 `QA4_DATA_DIR` | 运行时生成 | **建议** | 无痕迹/管理统计 | 同 data 根 | 无需传 |
| **简繁术语表** | 仓库根 `shared/zh_tw_terms.json` | 无 | `shared/zh_tw_terms.json` | **仅翻译** | 术语空；OpenCC 仍跑 | 随 git（注意 sparse 是否含 `shared/`） | **git 已含**（确认 checkout） |
| **scripture/data/*.json** | `backend/scripture/data/` | 无 | 仓库内 | **经文解析** | 解析失败 | 随代码 | **git 已含** |

### 2.1 Redis 端口与 DB（对照「DB 1、前缀 qa4:」）

| 项 | 现行代码/文档 | 说明 |
|---|---|---|
| 前缀 | `QA4_REDIS_PREFIX` 默认 **`qa4:`** | 与「前缀 qa4:」一致；用前缀隔离，不必再用 DB 1 |
| DB 号 | URL 路径；示例与 compose README 均为 **`/0`** | 阶段 0 曾写 DB 1；`qa4/deploy/redis/README.md` 已改为默认 **DB 0** |
| 本机端口 **6381** | `127.0.0.1:6381→容器 6379`（`QA4_REDIS_HOST_PORT` 默认） | **不是** Redis 协议端口魔法数 |
| 服务器 URL | 若同样部署 `qa4/deploy/redis/docker-compose.yml` 且未改 `QA4_REDIS_HOST_PORT` | 仍用 `redis://127.0.0.1:6381/0`（或带口令 `redis://:口令@127.0.0.1:6381/0`） |
| 若服务器改了宿主端口 | 把 URL 主机端口改成实际 `QA4_REDIS_HOST_PORT` | **DB 仍建议 `/0`**，除非主动改成 `/1` |

**结论：** 示例里的 `6381` 在服务器上 **仅当宿主映射端口变更时才改**；库号按现行方案用 **`/0` + 前缀 `qa4:`**，不要照搬旧「DB 1」 unless 运维另有约定。

---

## 3. 环境变量清单（补全）

### 3.1 env 文件

- 建议：`/etc/qa4/qa4.env`，`chmod 600`，仓库外。
- systemd `EnvironmentFile=` + 可选 `QA4_ENV_FILE`（不覆盖已存在环境键）。

### 3.2 绝不能设置（服务器）

| 变量 | 用途 |
|---|---|
| `QA4_DEV_AUTOLOGIN` | 本机免登录 |
| `QA4_DEBUG_TRACE` | 本机控制台 TRACE |

### 3.3 必须 / 强烈建议（线上 live）

| 变量 | 必须？ | 用途 |
|---|---|---|
| `QA4_JWT_SECRET` | **必须**（代码硬校验） | JWT |
| `QA4_ANTHROPIC_API_KEY`（或 `CLAUDE_API_KEY`） | **必须**（live LLM） | 模型调用 |
| `QA4_ES_URL` | **必须**（检索） | qa4-es |
| `QA4_ES_USER` / `QA4_ES_PASSWORD` | 集群开认证则必须 | ES 认证 |
| `QA4_NEO4J_URI` / `QA4_NEO4J_USER` / `QA4_NEO4J_PASSWORD` | **必须**（图谱功能） | qa4-neo4j |
| `QA4_REDIS_URL` | **强烈建议** | 缓存/限流；空→MemoryStore |
| `QA4_EMBED_BASE_URL` / `QA4_EMBED_API_KEY` | **必须**（向量检索） | 嵌入服务 |
| `QA4_RERANK_BASE_URL` / `QA4_RERANK_API_KEY` | **必须**（精排；Jina 等） | 重排 |
| `QA4_DATA_DIR` | **强烈建议** | 数据根 |
| `QA4_LLM_MODE=live` | **必须**（生产） | 真实模型 |
| `QA4_RETRIEVAL_MODE=live` | **必须**（生产） | 真实检索 |
| `QA4_ADMIN_TOKEN` | 管理功能必须 | 管理口令 |

### 3.4 功能可选

| 变量 | 必须？ | 用途 |
|---|---|---|
| `GEMINI_API_KEY` / `QA4_GEMINI_API_KEY` | 英译时必须 | Gemini 翻译 |
| `QA4_GEMINI_MODEL` | 可选 | 默认 `gemini-3.8-flash` |
| `MINIMAX_API_KEY` / `QA4_MINIMAX_API_KEY` | TTS 必须 | MiniMax 朗读 |
| `MINIMAX_GROUP_ID` / `QA4_MINIMAX_GROUP_ID` | TTS 必须 | MiniMax group |
| `OPENAI_API_KEY` / `QA4_OPENAI_API_KEY` | ASR 必须 | 语音识别 |
| `OPENROUTER_API_KEY` | 可选 | 备用网关键 |

### 3.5 路径与数据（可选覆盖）

| 变量 | 必须？ | 用途 |
|---|---|---|
| `QA4_ENV_FILE` | 可选 | 外部 env 路径 |
| `QA4_LOOKUP_DIR` | 强烈建议显式 | 查表目录 |
| `QA4_READING_JSON_DIR` | 可选 | reading_json |
| `QA4_READING_SUPPLEMENT_DIR` | 可选 | 补篇 |
| `QA4_MAP_NOTE_JSON_DIR` | 可选 | 话题注解 |
| `QA4_LIFE_HTML_DIR` | 可选 | read_life_v2（当前定向不用） |
| `QA4_GRAPH_ANNOTATIONS_DIR` | 可选 | 3a/3b 等 |
| `QA4_HYMN_CATALOG_JSON` | **服务器必须设** | 诗歌目录 `chunks_hymns.json`；未设则仍用本机默认 Windows 路径 |
| `QA4_PRICES_PATH` | 可选 | 价格表 |

服务器建议值：

| 变量 | 值 |
|---|---|
| `QA4_DATA_DIR` | `/opt/qa4_repo/qa4/data` |
| `QA4_LOOKUP_DIR` | `/opt/qa4_repo/qa4/data/lookups` |
| `QA4_READING_JSON_DIR` | `/opt/qa4_repo/qa4/data/reading_json` |
| `QA4_READING_SUPPLEMENT_DIR` | `/opt/qa4_repo/qa4/data/reading_json_supplement` |
| `QA4_MAP_NOTE_JSON_DIR` | `/opt/qa4_repo/qa4/data/map_note_json` |
| `QA4_HYMN_CATALOG_JSON` | `/opt/qa4_repo/qa4/data/hymns/chunks_hymns.json` |

### 3.6 其它可选（有默认）

| 变量 | 默认摘要 | 用途 |
|---|---|---|
| `QA4_PORT` | `8030` | 监听端口 |
| `QA4_BIND_HOST` | `0.0.0.0`（单元应设 `127.0.0.1`） | 绑定 |
| `QA4_REDIS_PREFIX` | `qa4:` | Redis 键前缀 |
| `QA4_ES_VERIFY` | `1` | TLS 校验 |
| `QA4_MODEL_FAST` / `QA4_MODEL_MAIN` | haiku/sonnet 名 | 旧别名 |
| `QA4_MODEL_HAIKU` / `QA4_MODEL_SONNET` | 覆盖上两项 | 模型名 |
| `QA4_ANTHROPIC_BASE_URL` | 官方 Anthropic | API 基址 |
| `QA4_LLM_MAX_CONCURRENCY_*` | 16 / 6 | 并发 |
| `QA4_LLM_TIMEOUT_*_S` | 30 / 120 | 超时 |
| `QA4_LLM_MAX_RETRIES` | `2` | 重试 |
| `QA4_LLM_STRICT_MODEL` | `0` | 模型名严格 |
| `QA4_FAKE_LLM` | `0` | 假模型 |
| `QA4_DAILY_LIMIT_DEFAULT` | `30` | 日限额 |
| `QA4_JWT_EXPIRE_DAYS` | `7` | JWT 天数 |
| `QA4_TZ` | `UTC` | 用量时区 |
| `QA4_RATE_LIMIT_PER_MINUTE` | `15` | 限流 |
| `QA4_EMBED_MODEL` / `QA4_RERANK_MODEL` | qwen / jina | 模型名 |
| `QA4_PROMPT_CHANNEL` | `stable` | 提示词通道 |
| `QA4_LOG_STEP8_TOKENS` | 关 | 本机 step8 日志 |
| `QA4_FAKE_STREAM_DELAY_MS` | `0` | fake 流延迟 |

### 3.7 密钥类变量名（只列名）

`QA4_JWT_SECRET`、`QA4_ADMIN_TOKEN`、`QA4_ES_PASSWORD`、`QA4_NEO4J_PASSWORD`、`QA4_ANTHROPIC_API_KEY`、`CLAUDE_API_KEY`、`OPENROUTER_API_KEY`、`QA4_EMBED_API_KEY`、`QA4_RERANK_API_KEY`、`GEMINI_API_KEY`、`QA4_GEMINI_API_KEY`、`MINIMAX_API_KEY`、`QA4_MINIMAX_API_KEY`、`MINIMAX_GROUP_ID`、`QA4_MINIMAX_GROUP_ID`、`OPENAI_API_KEY`、`QA4_OPENAI_API_KEY`、以及写入 `QA4_REDIS_URL` 的口令。

---

## 4. 「缺了会怎样」逐条核对（诗歌 / LOOKUP / zhi_shi_html）

### 4.1 诗歌目录（`hymn/catalog.py`）

- **受影响题型：** `main_type=="诗歌"`（号码核对、是否存在、歌词索引/取词前置）；普通真理问答里偶尔命中诗歌规则时同理。
- **不受影响：** 生命读经/节期/经文定向、话题注解、纯 ES 文本检索（非诗歌号码路径）。
- **机制：** 调用方 `ensure_loaded()` **不传 `es=`** → 读 JSON。优先 `QA4_HYMN_CATALOG_JSON`，否则本机默认 Windows 路径。服务器必须设 env 并放置文件（见 §10）。
- **另：** 正文取篇走 ES `qa4_hymns`。`DEFAULT_INDEX="panai4_hymns"` 仅 `ensure_loaded(es=...)` 使用；运行时无人传 `es=`，故未改该常量。

### 4.2 `QA4_LOOKUP_DIR`（查表）

- **受影响：**
  - **普通真理问答：** lexicon / 最内在 / 其它词表核对减弱或跳过；年份表软缺 → 年代过滤降级。
  - **生命读经：** `life_books.json` 空则书名/篇数核对变松或失败（`deps.life_books`）。
  - **节期：** `feasts.json` 空 → 特会名/月份码核对失败。
  - **诗歌：** `hymn_series.json` 仅为辅助；**号码真源是 HymnCatalog**，不靠此文件。
- **不受影响（相对）：** 已拿到 reading_json/map_note 正文的直出路径仍可能工作；鉴权/SSE 框架仍启。
- **机制：** `load_lookups` 校验 MANIFEST/SHA；失败被 `build_deps` 吃掉 → warning + `lookups=None`。

### 4.3 `zhi_shi_html` / `read_life_v2`

- **当前定向路径：** `TargetedFetcher.life_study()` **明确不读** read_life_v2，只读 **reading_json**（`targeted.py` 注释与实现）。
- **仍用 `life_html` 模块的：** `book_no_for_life_title` / `canonical_life_book_title` / `_life_books_index`——这些依赖 **书名映射与 `life_books` 查表**，**不打开** `life_*.json` HTML 文件。
- **缺目录时：** 正常「罗马书生命读经第 N 篇」只要 **reading_json + lookups.life_books** 在，**仍可答**。
- **会受影响的：** 任何仍调用 `load_life_message()` 的旧路径/测试/工具；运行时主问答 **不依赖**。
- **结论：** 服务器上 **可缺** 而不挡当前生命读经定向；checklist 仍建议传是为兼容与工具，不是现网取篇硬依赖。

---

## 5. systemd 单元 `back-qa4`

入口：`main:app`（`qa4/backend/main.py`）。

```ini
[Unit]
Description=qa4 backend (uvicorn)
After=network.target

[Service]
Type=simple
User=qa4
Group=qa4
WorkingDirectory=/opt/qa4_repo/qa4/backend
EnvironmentFile=/etc/qa4/qa4.env
Environment=QA4_ENV_FILE=/etc/qa4/qa4.env
Environment=QA4_BIND_HOST=127.0.0.1
Environment=QA4_PORT=8030
Environment=QA4_PROMPT_CHANNEL=stable
Environment=PYTHONUNBUFFERED=1
ExecStart=/opt/qa4_venv/bin/uvicorn main:app --host 127.0.0.1 --port 8030
Restart=on-failure
RestartSec=3
StandardOutput=append:/opt/qa4_logs/back-qa4.out.log
StandardError=append:/opt/qa4_logs/back-qa4.err.log

[Install]
WantedBy=multi-user.target
```

写入：`/opt/qa4_logs`（先 mkdir）；`{QA4_DATA_DIR}/qa4_users.db`、`qa4_traces.db`（目录可写即可自动建）。

---

## 6. 前端

```bash
cd qa4/frontend && npm ci && npm run build
```

产物：`qa4/frontend/dist/` → 服务器 `/opt/qa4_frontend/dist`。

---

## 7. nginx 模板

域名占位 `<QA4_DOMAIN>`；`/api/` 反代 `127.0.0.1:8030`；SSE：`proxy_buffering off`、长 `proxy_read_timeout`；静态 `root /opt/qa4_frontend/dist`；证书段落仅占位。

---

## 8. 启动后自检

```bash
cd /opt/qa4_repo/qa4/backend
export QA4_ENV_FILE=/etc/qa4/qa4.env
/opt/qa4_venv/bin/python tools/check_services.py
# 总体状态: ok|degraded → exit 0；not_ready → exit 1

curl -sS http://127.0.0.1:8030/healthz    # {"ok":true}
curl -sS -o /tmp/readyz.json -w "%{http_code}\n" http://127.0.0.1:8030/readyz
```

SSE（需真实用户 token；勿开 DEV_AUTOLOGIN）：

```bash
TOKEN=$(curl -sS http://127.0.0.1:8030/api/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"<USER>","password":"<PASS>"}' \
  | python3 -c 'import sys,json; print(json.load(sys.stdin)["token"])')
curl -sS -N http://127.0.0.1:8030/api/qa/stream \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"question":"罗马书生命读经第1篇","history":[]}'
```

---

## 9. 回滚与红线

```bash
sudo systemctl stop back-qa4
systemctl is-active back-mic back-qa back-cn   # 仍为 active
```

红线：只碰 qa4 容器与 `/opt/qa4_*`、`/etc/qa4`；不碰 `/opt/copypan`、`/opt/pansearch/code`、旧 ES/neo4j；**不用** `--remove-orphans`；禁止 `QA4_DEV_AUTOLOGIN` / `QA4_DEBUG_TRACE`。

---

## 10. 需要代码修改 / 已修项

1. **诗歌目录路径可配置 — 已修**  
   - `QA4_HYMN_CATALOG_JSON` 指向目录 JSON（`chunks_hymns.json`）。  
   - **服务器需设置** `QA4_HYMN_CATALOG_JSON=/opt/qa4_repo/qa4/data/hymns/chunks_hymns.json` **并传文件**（见 support 数据包 `hymns/chunks_hymns.json`）。  
   - 未设 env 时行为与本机一致（仍用原 Windows 默认路径）。  
   - `DEFAULT_INDEX="panai4_hymns"`：**未改**。运行时无人调用 `ensure_loaded(es=...)`，该常量仅内部 `_load_from_es` 默认参数；与 `index_map` 的 `qa4_hymns` 不一致但当前不可达。

2. **`QA4_LOOKUP_DIR` 默认不随 `QA4_DATA_DIR`**（未改代码）  
   - `settings.py` 约 L162–166；运维须显式设 `QA4_LOOKUP_DIR` 或保证 `{qa4_root}/data/lookups` 有数据。

3. **`read_life_v2` 配置残留**（非阻塞；取篇已走 reading_json）。

4. **工具/测试硬编码 `G:\PanAI4.0专用\...`**：不影响 `uvicorn main:app`。

---

## 11. Redis：服务器单独起 qa4-redis

依据：`qa4/deploy/redis/docker-compose.yml`、`qa4/deploy/redis/README.md`。

### 11.1 与现网容器不冲突（依据）

| 项 | qa4-redis | 服务器既有（部署记录） |
|---|---|---|
| 容器名 | `qa4-redis` | 公共 `redis`（名不同） |
| compose 项目名 | `qa4-redis`（`name: qa4-redis`） | 其它项目 |
| 宿主端口 | **仅** `127.0.0.1:6381→6379`（可用 `QA4_REDIS_HOST_PORT` 改） | 既有 redis 一般为默认 6379 或其它；**不占用 6381 则无冲突** |
| 数据卷 | 外部名 `qa4_redis_data` | 与旧卷名不同 |

不碰旧 `redis` / 文档中的 `redis-v4`（若存在）；**不要**加 `--remove-orphans`。

### 11.2 启动（无密码，与 compose 默认一致）

在含仓库的机器上（路径按实际 `/opt/qa4_repo`）：

```bash
cd /opt/qa4_repo
docker compose -f qa4/deploy/redis/docker-compose.yml up -d
docker compose -f qa4/deploy/redis/docker-compose.yml ps
```

### 11.3 可选口令（不进仓库、不进命令行）

1. 宿主机创建 `/etc/qa4/redis.env`，权限 `600`，内容一行：`REDIS_PASSWORD=...`（勿提交 git）。  
2. `export QA4_REDIS_ENV_FILE=/etc/qa4/redis.env`  
3. 当前 compose **默认无** `--requirepass`；要密码须由运维覆盖 command（见 README），**不要**在 `docker compose` 命令行写口令。  
4. 应用侧 URL 带口令时写在 `/etc/qa4/qa4.env`（600），勿打印。

### 11.4 `QA4_REDIS_URL` / 前缀

```text
# 无密码、默认宿主端口 6381、库 0（现行方案；前缀用 QA4_REDIS_PREFIX=qa4: 隔离，不用 DB 1）
QA4_REDIS_URL=redis://127.0.0.1:6381/0
QA4_REDIS_PREFIX=qa4:

# 有口令时（口令只在 env 文件）
QA4_REDIS_URL=redis://:口令@127.0.0.1:6381/0
```

若改了 `QA4_REDIS_HOST_PORT`，只改 URL 中的端口数字；库号仍建议 `/0`。

### 11.5 验证 / 停止

```bash
docker exec qa4-redis redis-cli ping    # PONG
# 有密码：docker exec -i qa4-redis redis-cli -a "$REDIS_PASSWORD" ping  （密码来自已加载的 env，勿手打进历史）

docker compose -f qa4/deploy/redis/docker-compose.yml stop
# 或：docker stop qa4-redis
```

---

## 12. 服务器 env 组装步骤

本机用 `qa4/tools/make_server_env.ps1`（**由 Srey 本机运行**；Agent 不运行、不读 `.env`）生成：

| 文件 | 内容 |
|---|---|
| `G:\PanAI4.0专用\qa4_transfer\qa4_server_env_keys.env` | 仅 API 密钥类白名单（从本机 `qa4/backend/.env` 抽取） |
| `G:\PanAI4.0专用\qa4_transfer\qa4_server_env_nonsecret.env` | 服务器非密钥约定值（无密码） |

**绝不可**进入 keys 文件：`QA4_ES_PASSWORD`、`QA4_NEO4J_PASSWORD`、`QA4_JWT_SECRET`、`QA4_ADMIN_TOKEN`、`QA4_REDIS_URL`、`QA4_DEV_AUTOLOGIN`、`QA4_DEBUG_TRACE`。

### 12.1 服务器准备目录

```bash
sudo mkdir -p /etc/qa4
sudo chmod 700 /etc/qa4
```

### 12.2 上传并合并为 `/etc/qa4/qa4.env`

在本机（路径按实际）scp 两个文件到服务器临时目录后：

```bash
# 在服务器上合并（先 nonsecret，再 keys）；权限 600、属主 root
sudo bash -c 'cat /tmp/qa4_server_env_nonsecret.env /tmp/qa4_server_env_keys.env > /etc/qa4/qa4.env'
sudo chown root:root /etc/qa4/qa4.env
sudo chmod 600 /etc/qa4/qa4.env
# 用完删除临时上传副本
sudo rm -f /tmp/qa4_server_env_nonsecret.env /tmp/qa4_server_env_keys.env
```

### 12.3 手工追加四项密钥（不回显、不进历史）

在服务器交互 shell 中（勿把值写进命令行参数）：

```bash
# ES / Neo4j 密码：read -rs 后追加到 qa4.env
umask 077
read -rs QA4_ES_PASSWORD
printf 'QA4_ES_PASSWORD=%s\n' "$QA4_ES_PASSWORD" | sudo tee -a /etc/qa4/qa4.env >/dev/null
unset QA4_ES_PASSWORD

read -rs QA4_NEO4J_PASSWORD
printf 'QA4_NEO4J_PASSWORD=%s\n' "$QA4_NEO4J_PASSWORD" | sudo tee -a /etc/qa4/qa4.env >/dev/null
unset QA4_NEO4J_PASSWORD

# JWT / 管理口令：openssl 生成后写入（不打印）
JWT=$(openssl rand -hex 32)
printf 'QA4_JWT_SECRET=%s\n' "$JWT" | sudo tee -a /etc/qa4/qa4.env >/dev/null
unset JWT

ADM=$(openssl rand -hex 32)
printf 'QA4_ADMIN_TOKEN=%s\n' "$ADM" | sudo tee -a /etc/qa4/qa4.env >/dev/null
unset ADM
```

补全 `QA4_EMBED_BASE_URL` / `QA4_RERANK_BASE_URL`（非密钥 URL，nonsecret 模板里为注释占位）后，确认文件仍为 `600`。

### 12.4 核对：只显示变量名与值长度（不显示值）

```bash
sudo awk -F= '
  /^[[:space:]]*#/ || NF==0 { next }
  {
    key=$1
    val=substr($0, index($0,"=")+1)
    printf "%s %d\n", key, length(val)
  }
' /etc/qa4/qa4.env
```

期望至少含：数据路径类、`QA4_ES_URL` / `QA4_NEO4J_URI` / `QA4_REDIS_URL`、API 密钥类（若本机有）、以及刚追加的四项。  
**不得**出现 `QA4_DEV_AUTOLOGIN`、`QA4_DEBUG_TRACE`。

```bash
sudo grep -E 'QA4_DEV_AUTOLOGIN|QA4_DEBUG_TRACE' /etc/qa4/qa4.env | wc -l
# 应为 0
```

---

## 13. 其它文档缺口

- `.env.example` 未列全 Gemini/MiniMax/OPENAI/reading_*/`QA4_HYMN_CATALOG_JSON` 等；以本文为准。  
- `stage7_server_checklist.md` 未单列 reading_json_supplement。  
- sparse clone 需确认是否包含仓库根 `shared/`（简繁术语）。  
- 旧记录 env 路径曾写 `/opt/qa4_repo/qa4/.env`；本文建议 `/etc/qa4/qa4.env`。
