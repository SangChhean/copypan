# 汇集功能说明

日期：2026-11-24。范围：规则触发或模型判汇集 → 本地篇目表匹配 → SSE `collection_data` 清单 → 前端折叠目录与整篇阅读。清单路径不经 ES；规则命中不调模型，模型判汇集仅保留 step3 分类与第1层取词。

## 做了什么

1. **数据**：从 `reading_json`（cwwl / cwwn / life / feasts）生成 `qa4/data/collection/collection_catalog.jsonl` 篇目表（书名、篇题、阶段组、`src_level` 等）；工具 `qa4/tools/build_collection_data.py`。
2. **规则触发**（`collection/parse.py` + `pipeline/step03_rules.py`）：
   - **汇集**：问句任意位置含「汇集」则候选；经文类 / 「什么是|为什么|怎么|如何」开头排除。空主题仍触发（提示「请输入具体的主题」）；>30 字不触发。
   - **要清单**（与汇集同路径、只算一次）：须同时抽出主题，且命中下列线索之一——篇章类：`所有篇章` / `全部篇章` / `所有篇目` / `全部篇目` / `篇章列出来` / `列出…篇章|篇目` / `有哪些…篇章|篇目` / `哪些篇`；位置类：`在哪些书里` / `在哪些信息里` / `在哪些篇里` / `都在哪些书`。取不到主题不触发。
   - **明确不纳入**：「X的真理有哪些」「X的资料有哪些」「X方面的信息」；「X是什么」「X与Y的关系」「请解释…」；「为什么/怎么/如何/什么是」开头；含「经文」的问句。
   - 生命读经、节期、注解、经文、诗歌识别优先于汇集/要清单。主题一律走 `extract_collection_topic`（要清单先剥线索字眼再抽取）。命中走 `collection_rule`，**不调模型**。提示行：`规则识别汇集主题：…`。
3. **模型判汇集**（`orchestrator.py`）：规则未命中但 step3 `main_type=汇集` 时，只跑第1层取词；用 `filter_collection_topics` 去掉泛词后最多取前 3 个主题，`query_collection_topics` 合并（按篇 id 去重）发 `collection_data`；跳过推荐词 / 把关 / 回答，不写缓存。无可用主题 →「没能从问题里确定汇集的主题，请换成「汇集某某」的问法」。提示行：`模型识别汇集主题：…`。卡片多主题标题：`汇集「A」「B」`。
4. **查询**（`collection/query.py`）：主题字面包含书名（可剥固定字眼）或篇题；七组阶段桶；零命中提示；书节点按 kind+书名合并。
5. **流水线**：汇集路径发 `collection_data`；入口缓存忽略「汇集」命中（规则或模型）。
6. **整篇阅读**：`GET /api/reading/message?id=` 读本地 `reading_json`（`reading_json.py` / `reading_render.py`），不连 ES。
7. **前端**：`CollectionMessage`（阶段组 → 书节点 → 篇目，书默认折叠；清单一次显示全书节点）；`CollectionReader`（全文 + 小标题目录定位，无 `content-visibility`）；Copy 复制整份目录纯文本。

## 数据目录与环境变量

| 用途 | 路径（相对 `QA4_DATA_DIR` 或仓库 `qa4/data`） | 环境变量 |
|------|-----------------------------------------------|----------|
| 汇集篇目表目录 | `collection/`（内含 `collection_catalog.jsonl`、`_build_meta.json`） | `QA4_COLLECTION_DIR`（可选；默认 `{QA4_DATA_DIR}/collection`） |
| 李文集阅读 JSON | `reading_json/cwwl/` | 与现有 reading 配置一致（通常随 `QA4_DATA_DIR`） |
| 倪文集阅读 JSON | `reading_json/cwwn/` | 同上 |
| 生命读经 / 节期（打开篇目用） | `reading_json/life/`、`reading_json/feasts/` | 同上 |

模板：`qa4/backend/.env.example` 中的 `QA4_COLLECTION_DIR=`。

## 服务器同步清单（目录与约略大小，本机 2026-11-24）

部署时至少同步下列数据（只碰 qa4 数据目录；代码走 git）：

| 目录 / 文件 | 约略规模 | 说明 |
|-------------|----------|------|
| `qa4/data/collection/collection_catalog.jsonl` | ~4.8 MB（+ `_build_meta.json` 很小） | 篇目表；**必需** |
| `qa4/data/reading_json/cwwl/` | ~7456 文件 / ~241 MB | 点开李文集篇 |
| `qa4/data/reading_json/cwwn/` | ~1366 文件 / ~56 MB | 点开倪文集篇 |
| `qa4/data/reading_json/life/` | ~1984 文件 / ~65 MB | 点开生命读经篇（汇集命中时） |
| `qa4/data/reading_json/feasts/` | ~2593 文件 / ~41 MB | 点开节期篇 |

可选：设 `QA4_COLLECTION_DIR` 指向服务器上篇目表目录。不必为汇集单独同步 ES 索引。

## 触发规则、泛词与书名固定字眼剥除

- **规则触发 / 主题抽取**：`qa4/backend/collection/parse.py`（`match_collection_question` / `match_collection_list_question` / `extract_collection_topic`；要清单线索在 `_LIST_CLUE_RX` / `_LIST_PHRASE_STRIP`）；step3 接入：`qa4/backend/pipeline/step03_rules.py`（仍只调 `match_collection_question`）。
- **模型路径主题**：同文件 `COLLECTION_GENERIC_WORDS`、`filter_collection_topics`（去泛词、保序去重、最多 3 个）；编排：`pipeline/orchestrator.py` 在 `main_type==汇集` 且非 `collection_rule` 时走清单。
- **书名固定字眼剥除清单**：`qa4/backend/collection/title_strip.py`（`STRIP_FIXED_TITLE_WORDS`、`_FIXED_PATTERNS`；可用常量一键关闭）。CLI：`qa4/tools/collection_query.py --question "…"` / `--topic …`。

## 已知限制

- 李常受文集覆盖以现有 `reading_json/cwwl` 为准：**不含 1932 年以前笔记**，也**不含 1998 年以后**篇（节期在独立 feasts 组）。
- **跨阶段册按首年**归组（见 `_build_meta.json` 的 `cross_band_books`）。
- **序言 / 介言**等有 `message_number=0` 的篇仍列入目录；无篇题显示为「（无篇题）」。
- 超长篇（如倪文集 `cwwn_1-2#34`，约 1655 块）打开时服务端生成 HTML 约数百毫秒～1 秒量级；为目录定位准确已去掉 `content-visibility`。
- 同义 / 近义主题扩展未做：只做字面包含匹配。
- 模型是否把问句判成「汇集」取决于 step3 分类；误判会进清单路径（见样本表），分类规则本身未为汇集单独改写。

## 仍可再议（非阻塞）

- 书名固定字眼剥除清单是否还需增删（`title_strip.py` 可改后影响匹配，无需重建篇目表）。
- 是否需要同义词表 / 词条扩展。
