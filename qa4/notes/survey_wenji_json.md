# 文集整篇文件：源资料字段摸底

日期：2026-11-24。范围：只摸底，不写转换方案、不改产品代码、不改源目录。  
探针：`qa4/tools/_diag_wenji_fields.py`（`--src cwwl|cwwn|both`）。  
原始数字：`qa4/data/reports/wenji_{cwwl|cwwn}_{inventory,catalog,align}.json`。

汇集定稿四类资料：倪文集、李文集、生命读经、节期纲目。**纲目索引 outline_12490 本摸底不查、不用。**

源目录（只读）：

- 李：`G:\PanAI用\Pansearch数据备份\pansearch\clear_data\cwwl`
- 倪：`G:\PanAI用\Pansearch数据备份\pansearch\clear_data\cwwn`

---

## A. 源目录结构

统计方法：探针 `inventory_shards` 枚举目录内文件；JSON 用 UTF-8 全量 `json.loads`。

| 项 | cwwl | cwwn |
|----|------|------|
| 子目录层级 | **0**（扁平，无子文件夹） | 同 |
| 文件总数 | **49** | **11** |
| 扩展名 | 全部 `.json` | 全部 `.json` |
| 总大小 | **442.07 MB**（463,543,670 B） | **99.96 MB**（104,813,395 B） |
| 命名 | `cwwl_<n>.json`，n=1…49 | `cwwn_<n>.json`，n=1…11 |
| 编码 | UTF-8，无 BOM（探针 utf-8 读入成功） | 同 |

**一个文件对应什么：**  
每个分片是 **多本书、多篇、多段落** 的 **JSON 数组**（块级记录），**不是**一篇一文件，也不是一册一文件。例：`cwwl_1.json` 含 5117 条记录、多种 `type`（bookname/title/text/heading…）。

**篇 / 书 的识别（源内）：**

- **一书（书名节点）**：`type=bookname` 的 `id`，或 tags「查看目录」→ 如 `cwwl_1932-1949-3-1`、`cwwn_1_1`（注意倪书名 id 用下划线）。
- **一篇**：tags「查看整篇」第二项 → 如 `cwwl_1932-1949-3-1#1`、`cwwn_1-1#0`。
- **一段/一块**：记录 `id`，常为 `…#<篇号>-<块序号>`。

| 单位 | cwwl | cwwn |
|------|------|------|
| 书（book_ids） | **918** | **62** |
| 篇（message_ids） | **7456** | **1366** |
| 块记录 | **245652** | **53082** |
| 块/篇 中位 | 31 | 27 |
| 块/篇 max | 359 | 1655 |

---

## B. 字段

### B.1 记录级字段（两种源同一 schema）

全量统计：每条记录键集合固定为 9 个；覆盖率均为 **1.0（nonempty）**（`wenji_*_inventory.json` → `fields`）。

| 字段 | 类型（实测） | 含义 | 举例（各截/示意） |
|------|--------------|------|-------------------|
| `id` | str | 块或书节点唯一 id | `cwwl_1932-1949-3-1`；`cwwl_1932-1949-3-1#1-1`；`cwwn_1-1#0-2` |
| `type` | str | 块角色 | `bookname` / `title` / `text`（见 B.2） |
| `zh` | str | 中文正文或标题 | 书名；「第一章　神的应许和事实」；正文前 60 字… |
| `en` | str | 英文对照 | `CWWL, 1932-1949, vol. 3, "The New Covenant"`；`CHAPTER ONE…`；段落英文 |
| `text` | str | 与检索用文本；抽样中与 `zh` 同或近 | 同 zh 三例 |
| `title` | str | 上下文标题（常=书名或「书名+篇题」粘连） | `李常受文集一九三二至一九四九年第三册，什么是新约`；同书名+第一章… |
| `index` | list[str] | 次级索引标签 | `["cwwl","cwwl_booknames"]`；`["cwwl","cwwl_titles"]`；`["cwwl"]` |
| `tags` | list[list] | 导航/整篇锚点 | `[["查看目录", book_id]]`；`[["查看整篇", msg_id],["只看标题", msg_id+"-heading"]]` |
| `source` | list[str] | 中英出处说明 | `[中文书名, 英文书名]`；`[（…篇题）, (…ch. 1)]`；`[（…第一段）, (…)]` |

**重点字段对照：**

| 需求 | 源里怎么来 | 备注 |
|------|------------|------|
| 书名 | `type=bookname` 的 `zh`；或 `title`/`source[0]` | 篇记录的 `title` 常把书名与篇题粘在一起 |
| 册 | 编码在 `id`：`cwwl_<年段>-<册>-<书序>`；`cwwn_<辑>-<册>` | 无独立 `volume` 字段 |
| 篇号 | `message_id` 中 `#` 后数字；亦有 `#0`（序/介言类）、`#A`（少见） | cwwl 含 `#0`/`#A` 约 881 篇级 id（探针样例） |
| 篇题 | `type=title` 的 `zh` / `en` | 对齐阅读 JSON 的 title block |
| 作者 | **无独立字段**；由语料库隐含（cwwl=李，cwwn=倪） | — |
| 年份 | **无独立 year 字段**；从 `id`/书名抽四位年 | cwwl 书 id 年段 1932–1997；区间取**首年**作阶段启发式 |
| 正文结构 | `type`：`text`、`heading`/`heading_1`…`heading_4`、`bible_reading`、`preface`、`preface_heading` | 小标题分层；读经块；序言块 |
| 经文标注 | `type=bible_reading`（cwwl 3981；cwwn 363） | 非独立脚注字段 |
| 脚注 | **未见**专用 footnote 类型/字段 | **待核实**是否埋在 text 内 |
| 英文与对齐 | 每块并行 `zh`+`en`；同 `id` 下标对齐 | cwwl `empty_en=0`；cwwn `empty_en=1` |
| 唯一标识一篇 | 源侧推荐 **`tags「查看整篇」` → message_id**（如 `cwwl_1932-1949-3-1#1`） | 与 ES `message_key` **不完全同形**（见 D） |

### B.2 `type` 取值全量（含脏值）

**cwwl（15 种，记录数）：**  
`text` 179286；`heading_1` 28692；`heading_2` 12533；`heading` 8371；`title` 6621；`bible_reading` 3981；`heading_3` 2732；`bookname` 918；`preface` 903；`preface_heading` 849；`heading_4` 728；另有脏值：` heading ` 28、` heading` 8、`headings` 1、以及一条 type 竟为英文句子 `A message given by Brother Witness Lee…`（1）。

**cwwn（11 种）：**  
`text` 39923；`heading` 11291；`title` 1431；`bible_reading` 363；`bookname` 62；脏值：`Title` 5、` heading` 3、`tilte` 1、`title ` 1、`bible reading` 1、` bible_reading` 1。

### B.3 英文

- 字段级：`en` 键覆盖率 100%；内容几乎皆非空（上表）。
- 对齐方式：**同一块记录内** zh/en 配对；不是单独英文件。
- `source` 数组常见 `[中文出处, 英文出处]`。

---

## C. 现有格式对照（生命读经 / 节期纲目 reading_json）

以下逐字对照代码与本机数据目录（`QA4_READING_JSON_DIR` 默认 `qa4/data/reading_json`）。

### C.1 目录与命名

| | 生命读经 | 节期纲目 |
|--|----------|----------|
| 子目录 | `reading_json/life/` | `reading_json/feasts/` |
| 本机篇数 | **1984** 个 `*.json` | **2593**（主站）；supplement `feasts` **46** |
| 文件命名 | `life_<book_no>-<message_number>.json` | `feasts_<year>-<conference_code>_<message_number>.json` |
| 路径函数 | `message_path`：`reading_json.py:115-117` | 同，按 id 前缀选子目录 `:102-112` |

### C.2 单篇 JSON 字段（夹具 + 本机抽样）

生命读经（`tests/fixtures/.../life_45-13.json`；本机 keys 一致）：

- 顶层：`id`, `kind`=`life`, `bread[]`, `blocks[]`, `book_no`, `message_number`
- `blocks[]`：`i`, `type`（`title`/`text`/`heading`/`b_read` 等）, `zh`, `en`
- **无**磁盘上的 `level`（读取时现算：`reading_json.py:120-137`）

节期（`feasts_2020-st_1.json`）：

- 顶层另有：`year`, `conference_code`, `conference_name`, `message_number`
- `blocks` 类型偏纲目：`ot1`/`ot2`/`ot3`/`b_read` 等

### C.3 Loader 与阅读接口（文件:行号）

| 环节 | 位置 | 作用 |
|------|------|------|
| 解析目录 | `reading_json.py:43-98` | `default_reading_json_dir` / `resolve_*`；supplement 默认 `{data_dir}/reading_json_supplement` |
| 读一篇 | `load_message` `:175-266` | 主站优先，缺则 supplement；feasts 可走 corrections 改挂 |
| 节期篇目表 | `build_feast_index` `:342-377`；`_ingest_feast_dir` `:281-318` | **扫 feasts/\*.json**，聚合成 `(year, conference_code) → {name, message_numbers}` |
| 生命读经定向 | `targeted.py:265-350` `life_study` | 书名→`book_no`→`life_{bno}-{mn}`→`load_message`→`life_doc_to_block` |
| 节期定向 | `targeted.py` feast 路径（约 352+） | `resolve` 场次 + `load_message`→`feast_doc_to_block` |
| HTML 块 | `reading_render.py:190-255` | 产出 `html_zh` / `html_zh_tw` / `html_en`，`source=reading_json` |
| 编排直出 | `orchestrator.py:400-427`、`339-344` | SSE `direct`；跳过模型 |
| 前端 | `Qa4Page.vue:824-832`；`streamState.js` life/feast HTML 识别 | `v-html` 展示三语 |

### C.4 篇目表怎么来

- **节期**：运行时扫描磁盘 JSON 建索引（`build_feast_index`），**不是**单独 catalog 文件。  
- **生命读经**：定向靠 `life_books` 表 + `book_no_for_life_title`（`targeted.py:284-306`）；磁盘即「一篇一文件」清单。  
- **Supplement**：`load_message` / `build_feast_index` 在主站缺篇时补文件；同 id **主站优先**（`reading_json.py:186-187,259-260`）。本机 supplement 仅见 feasts 46 篇。

### C.5 与文集 clear_data 的形态差（事实）

| | reading_json life/feasts | clear_data cwwl/cwwn |
|--|-------------------------|---------------------|
| 粒度 | 一篇一文件 | 多书多篇块数组分片 |
| 中英 | blocks[].zh/en | 每块 zh/en |
| 元数据 | 顶层 book_no/year/… | 挤在 id/title/tags |
| 导航 | bread | tags 查看目录/整篇 |

---

## D. 与已有检索库对齐（text_cwwl / text_cwwn，不查纲目）

方法：源 message_id 全集 vs ES `message_key` composite 全集；映射规则见探针。报告：`wenji_*_align.json`。

### D.1 映射规则（实测）

- **cwwn**：源篇 id 与 ES `message_key` **同形**（`cwwn_辑-册#篇`）。  
  结果：**1366 = 1366**，src_only 0，es_only 0，multi 0。
- **cwwl**：源 `cwwl_<年段>-<册>-<书序>#<篇>` → ES 常为去掉 `<书序>` 的 `cwwl_<年段>-<册>#<篇>`。  
  例：源 `cwwl_1932-1949-3-1#1` ↔ ES `cwwl_1932-1949-3#1`（chunk_id 仍带 `-1`）。

### D.2 数量

| | cwwl | cwwn |
|--|------|------|
| 源篇数 | 7456 | 1366 |
| ES message_key 数 | 7663 | 1366 |
| 源侧能映射上的篇 | **6463** | **1366** |
| 映射到的不同 ES key | **5695** | 1366 |
| 源有、映射后 ES 无 | **993** | 0 |
| ES 有、无源映射命中 | **1968** | 0 |
| 多源篇→同一 ES key | **223** 组 | 0 |

### D.3 例子

**源多、ES 一把抓（multi）** — 同一 ES key 对应多本书的「第 N 章」：

1. `cwwl_1932-1949-3#1` ← `…-3-1#1`, `…-3-2#1`, `…-3-3#1`, `…-3-4#1`  
2. 同册 `#2`、`#3` 同理（报告 `multi_src_to_one_es_examples5`）

**源有、ES 无（src_only 例）：**  
`cwwl_1932-1949-4-1#1`…`#13` → 映射键 `cwwl_1932-1949-4#1` 等不在 ES。

**ES 有、源 clear_data 无（es_only 例）：**

1. `cwwl_0-0-0#0`（year=0，书名却像「一九六四年…」，chunk `…#A-2`）  
2. `cwwl_1931-1-1#0`（圣经笔记与诗歌，year=1931）  
3. `cwwl_1998-1-3#1`（信函与拾遗等，year=1998）  
4–5. 同系列 `cwwl_1931-1-1#1`…  

### D.4 对不上原因归类

1. **粒度/键设计**：ES `message_key` 去掉书序，多书共一 key（223 组）；源以「书+篇」更细。  
2. **源覆盖窄于 ES**：clear_data 书 id 年段仅 **1932–1997**；ES 另有 year&lt;1932（mk≈39）、year≥1998（mk≈213）、以及异常 year=0。  
3. **映射后仍缺**：约 985 条「mapped_key_absent_in_es」（如 1932-1949 第四册若干章）— 可能导入源与 clear_data 分片不一致，**待核实**。  
4. **非常规篇号**：`#A` 等 8 条源 id 正则未映射（`src_id_pattern_unexpected`）。  
5. **书名写法**：对齐用 id/key，未用书名字符串；书名差异不直接计入上表。  
6. **cwwn 书名 id 下划线 vs 篇 id 连字符**（`cwwn_1_1` vs `cwwn_1-1#0`）：不影响与 ES 篇级对齐（已 100%）。

---

## E. 建议保留字段（仅清单，非方案）

### E.1 一篇一个文件（对齐 life/feasts 习惯）

建议顶层至少：

| 字段 | 说明 | vs life/feasts |
|------|------|----------------|
| `id` | 稳定篇 id（建议保留源 `message_id`，如 `cwwl_1932-1949-3-1#1`） | life 用 `life_{book}-{n}`；文集无 book_no 体系 |
| `kind` | `cwwl` / `cwwn` | 同 `kind` 模式 |
| `bread` | 首页 / 文集 / 书名 / 篇 | 同结构 |
| `blocks[]` | `{i,type,zh,en}`；type 规范化自源（title/text/heading*/bible_reading/preface…） | 同；feasts 多用 ot* |
| `book_title` / `message_title` | 拆开，勿仅靠粘连 `title` | life 常从 bread/title block 推 |
| `message_number` | 自 `#` 后解析；`#0`/`#A` 需约定 | 有 |
| `year` / `year_end` | 自 id 年段解析写入 | life 无 year；feasts 有 year |
| `volume` / `set_label` | 册、年段或辑 | life 用 book_no；feasts 用 conference_* |
| `author` | 李常受 / 倪柝声 | 源无字段，可常数写入 |
| `source_message_id` | 源 tags 整篇 id | 便于回指 clear_data |
| `es_message_key` | 若需挂检索库，单独存（可多对一） | life 不挂 ES |

### E.2 篇目表

建议每行：`id`, `kind`, `book_title`, `message_number`, `message_title`, `year`, `year_end`, `author`, `path`。  
节期篇目表现况是 **扫目录现算**（`build_feast_index`）；文集亦可同样扫盘，或另存 `catalog.json`（**待裁定**，此处不写方案）。

### E.3 用源年份判定阶段

| 源 | 规则（探针） | 可判定 | 无法判定 |
|----|--------------|--------|----------|
| cwwl | id/书名抽首年 → 李五档（1932–1997） | **7456 / 7456** | **0**（在 clear_data 内） |
| cwwn | 整库 → 倪柝声弟兄职事（无 year） | **1366**（作者库） | 0（阶段名可定；**无年代细分**） |

说明：cwwl 对「一九三二至一九四九年」整段取 **1932** 归第一阶段——与设计「按年份」一致程度 **待核实**（跨年册一刀切）。  
clear_data **不含** 1998+ / 1931 笔记等；那些只在 ES，不在本源包。

无法判定书名 top30：本源包内为 **空**（`no_year_book_title_top30=[]`）。若把「ES 有而源无」也算缺口，见 D.3，不属源内年份失败。

### E.4 体积估计

| | 源 MB | 一篇一文件粗估（×1.05–1.25） |
|--|-------|------------------------------|
| cwwl | 442 | **约 464–553 MB** + 篇目表 |
| cwwn | 100 | **约 105–125 MB** + 篇目表 |
| 合计 | ~542 | **约 570–680 MB** 量级 |

---

## F. 缺口与风险

1. **形态**：源是检索块分片，不是阅读用一篇一文件；需重组（本文件不写怎么转）。  
2. **ES 键粒度过粗（cwwl）**：多书共 `message_key`；用 ES key 当「一篇」会混书。  
3. **源 ⊂ ES（cwwl）**：缺 1931 笔记、1998+、year=0 异常篇等；仅 clear_data **不能**覆盖现网 text_cwwl 全部篇。  
4. **源有、ES 无**：约 993 篇级 id（映射后）；原因未逐本核对 → **待核实**。  
5. **`type` 脏值**：首尾空格、`tilte`、`Title`、`bible reading`、甚至整句英文当 type——影响结构归类。  
6. **无独立 year/author/volume/footnote 字段**；年份靠解析 id。  
7. **书名与篇题粘连**（`title` 字段）；拆分靠 bookname/title 块，边界情况 **待核实**。  
8. **cwwn 书 id 下划线 vs 篇 id 连字符** 不一致。  
9. **`#0` / `#A` 篇号**：序言/非常规；与「第 N 篇」产品语义需约定。  
10. **超长篇**：cwwn 单篇最多 **1655** 块；单文件体积与前端直出性能风险。  
11. **重复 id**：源内 `duplicate_ids_n=0`（本探针）；与历史笔记中「内容相同不同 id」是另一问题（`qa4/notes/spec/...` 曾记 cwwl 22 组等同文）→ 内容级重复 **待核实**（本探针未做文本哈希）。  
12. **outline_12490**：按定稿不使用；若旧流程仍混纲目，与文集阅读 JSON 职责需划清（产品外本摸底仅记录）。

---

## 附录：复现命令

```text
python qa4/tools/_diag_wenji_fields.py --src cwwl
python qa4/tools/_diag_wenji_fields.py --src cwwn
```

摘要行：`SUMMARY` / `SUMMARY_STAGE` / `SUMMARY_ALIGN` / `SUMMARY_TYPES`。
