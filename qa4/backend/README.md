# qa4 backend

FastAPI 后端。入口 `main.py`，问答接口 `api/qa.py`。

## 目录

| 目录 | 内容 |
|---|---|
| `pipeline/` | 问答流程：`orchestrator.py` 编排第 1–9 步（`step01_entry` … `step09_record`）；`verse_list.py` 经节清单（问「与某主题有关联的经节」） |
| `prompts/` | **`prompts.py` 是全部提示词的唯一来源**（第 2/3/4/5/7/8 步、候选词表前缀、中翻英、语音校对）；`loader.py` 按步骤取用并填变量 |
| `config/` | 配置：`settings.py`（环境变量）、`pipeline.json`、`retrieval.json`、`llm_policy.json`（模型思考与 token 上限）、`prices.json`、`enabled_types.json` 等 |
| `api/` | 路由：问答、登录、管理、反馈、读经、翻译/朗读/语音 |
| `core/` | 基础设施：模型客户端、ES / Neo4j / Redis、鉴权、限流、计价、就绪检查、翻译、语音 |
| `retrieval/` | 检索（ES BM25 + 向量 + rerank）与定向取篇（生命读经、节期、注解） |
| `scripture/` | 经文出处识别、恢复本经文数据、反找经文 |
| `hymn/` `collection/` `advance/` | 诗歌、汇集、进展 |
| `lookups/` | 查表加载、词条定义、作者名规范、年代表 |
| `tools/` | 常用工具（见下） |
| `tests/` | 单元测试 |

## 改提示词

只改 `prompts/prompts.py`。改了哪一步，就把文件末尾 `PROMPTS` 里那一步的 `version` 加一（旧回答缓存随之失效）。然后跑：

```bash
python tools/check_prompts.py          # 变量、残留占位、禁止写法
python -m pytest tests/test_prompts.py
```

## 安装与启动

```bash
python -m venv .venv && .venv\Scripts\activate      # Linux: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env                                # 填值，不要提交
python tools/check_services.py --dry-run              # 检查 ES / Neo4j / Redis / 模型连通
uvicorn main:app --host 127.0.0.1 --port 8030
```

主要环境变量（完整见 `.env.example`、`config/settings.py`）：`QA4_ENV_FILE`、`QA4_DATA_DIR`、`QA4_ES_*`、`QA4_NEO4J_*`、`QA4_REDIS_URL`、`QA4_ANTHROPIC_API_KEY`、`QA4_MODEL_HAIKU` / `QA4_MODEL_SONNET`（两个角色默认都是 `claude-opus-5-5`）、`QA4_LLM_MODE` / `QA4_RETRIEVAL_MODE`（`live` / `fake`）、`QA4_JWT_SECRET`、`QA4_ADMIN_TOKEN`、`QA4_DAILY_LIMIT_DEFAULT`。

## tools/

| 工具 | 用途 |
|---|---|
| `check_services.py` | 检查外部服务连通 |
| `check_prompts.py` | 检查 `prompts/prompts.py` |
| `smoke_models.py` | 模型冒烟测试 |
| `prompt_trial.py` | 用题集（默认 `tools/inputs/dev_questions_draft.csv`）批量试跑提示词 |
| `dev_server_fake.py` | 假模型 + 假检索的本地开发服务器 |
| `gen_lookups.py` | 生成 `data/lookups/` 查表（输入路径写在 `sources.json`，照 `sources.example.json` 填） |
| `build_bible_manifest.py` | 生成经文数据清单 |

## 测试

```bash
cd qa4/backend
set PYTHONPATH=tests;.        # Linux: export PYTHONPATH=tests:.
python -m pytest tests
```

部分测试需要本机数据（`data/bible_data`、`G:\PanAI4.0专用\` 下的数据包），缺数据时会跳过。
