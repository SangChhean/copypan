# qa4 — PanAI 4.0 问答

4.0 问答的独立工作区：后端、前端、装库脚本、数据构建脚本与文档都在这里。与 3.0 问答（`back_qa/`、`front_qa/`）和主站（`back_mic/` 等）并存、互不影响；共用逻辑复制进 qa4，不直接 import 业务仓代码。

## 目录

| 目录 | 内容 |
|---|---|
| `backend/` | 后端（FastAPI）。问答流程在 `pipeline/`，**全部提示词在 `prompts/prompts.py`**，配置在 `config/` |
| `frontend/` | 前端（Vue 3 + Vite） |
| `scripts/` | 数据构建与运维脚本：生成进展/汇集/注解/读经 JSON，本机启停（`restart_qa4.bat`、`stop_qa4.bat`），生成服务器 env |
| `data_prep/` | ES / Neo4j 装库与核对脚本（含 `linux/` 服务器版） |
| `infra/` | ES、Neo4j 的 docker-compose 与 IK 分词词典 |
| `deploy/` | Redis 容器配置 |
| `docs/` | 功能设计、流程设计、部署文档、数据清单 |
| `data/` | 运行数据（不进 git，见下） |

## data/（不进 git）

| 子目录 | 用途 | 来源 |
|---|---|---|
| `bible_data/` | 恢复本经文、注解、串珠 | 外部数据包（`docs/DATA_MANIFEST.md`） |
| `lookups/` | 词条、书名、节期等查表 | `backend/tools/gen_lookups.py` |
| `graph_annotations/` | 3a/3b 词典、有机发展 | 外部数据包 |
| `reading_json/` → `reading_json_server/` | 生命读经、节期纲目原文直出 | `scripts/export_reading_json.py` |
| `reading_json_supplement/` | 读经 JSON 补充 | `scripts/build_reading_supplement.py` |
| `map_note_json/` | 话题注解 | `scripts/build_map_note_json.py` |
| `zhi_shi_html/read_life_v2/` | 生命读经 HTML | 外部数据 |
| `collection/` | 汇集篇目表 | `scripts/build_collection_data.py` |
| `advance/` | 进展篇目 | `scripts/build_advance_data.py` |
| `advance_books/` | 进展的书目候选与关键词（构建进展数据的原始材料） | `scripts/build_advance_books.py` |
| `qa4_traces.db` / `qa4_users.db` | 问答记录 / 用户库 | 运行时生成 |

## 本机运行

```bat
:: 真实模型（花钱）；加 log8 会打印第 8 步逐 token 计时
qa4\scripts\restart_qa4.bat real
:: 假模型
qa4\scripts\restart_qa4.bat fake
qa4\scripts\stop_qa4.bat
```

后端单独启动、环境变量与测试见 `backend/README.md`；服务器部署见 `docs/deploy/后端部署步骤.md`。

## 命名约定

容器 `qa4-neo4j`、`qa4-es`；数据卷与 ES 索引前缀 `qa4_`；环境变量 `QA4_*`（模板 `backend/.env.example`）。大数据与密钥不进 git。
