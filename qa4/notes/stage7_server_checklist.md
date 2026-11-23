# 阶段 7 · 服务器部署检查清单（摘录）

## 2026-11-19 图谱 / ES 同步状态（已完成）

- **`qa4_pano_catalog`、`mutuality` 已在本机与服务器删除**（九索引合计 360931；图谱 `mutuality` 非空为 0）。
- **服务器图谱**已于 2026-11-19 用本机 dump（SHA256 `5D82F173…6B695`）重新载入：nodes **7331** / rels **52426** / Scripture **4848** / **4** 约束 / 索引 **ONLINE**；指纹与本机 `fp_now2.json` **0 差异**（见 `fp_server_after_graph_20261119.json`）。
- **Dump 位置（服务器）**：原始 11-09 dump 仍在 `/opt/qa4_data/graph`（另有 `neo4j.dump.20261109.bak`）；新 dump 在 `/opt/qa4_data/graph_20261119b`。`graph_load.sh` 的 `EXPECTED_SHA` 已改为 20261119b。
- **`qa4_outline_12490`**：生命读经定向已改为本地 `read_life_v2` HTML，不再依赖该索引取篇（一般检索若仍用可另议）。

载入步骤见 `server_graph_load_20261119b.md`；本机删除记录见 `remove_pano_mutuality_20261119.md`。

## 本机免登录 / 调试跟踪开关

- **服务器环境文件里绝不能有 `QA4_DEV_AUTOLOGIN`；部署前用 grep 检查为 0。**
- **服务器环境文件里绝不能有 `QA4_DEBUG_TRACE`；部署前用 grep 检查为 0。**（本机控制台请求跟踪，默认关；仅 `restart_qa4.bat` 本机设为 1。）

```bash
# 在服务器 env / 单元文件 / 部署目录中检查；命中行数应为 0
grep -R "QA4_DEV_AUTOLOGIN" /opt/qa4_data /etc/systemd/system --include='*.env' --include='*.service' 2>/dev/null | wc -l
grep -R "QA4_DEBUG_TRACE" /opt/qa4_data /etc/systemd/system --include='*.env' --include='*.service' 2>/dev/null | wc -l
```

`QA4_DEV_AUTOLOGIN` 仅供本机 `restart_qa4.bat` 调试；线上即使误开，非回环绑定也会拒绝启动，但仍应以配置层杜绝。  
`QA4_DEBUG_TRACE` 仅供本机看步骤/模型/费用摘要；服务器绝不能开启。

## 数据与静态资源

- **圣经数据**：把本机 `qa4/data/bible_data/` **整个目录**传到服务器；`QA4_DATA_DIR` 指向含该目录的数据根（与配置读取路径一致）。
- **生命读经 HTML（read_life_v2）**：约 **30.3 MB**（1984 个 `life_{书号}-{篇号}.json`）。把本机 `qa4/data/zhi_shi_html/read_life_v2/` **整个目录**传到服务器数据根下同路径；定向取篇、页面显示、给模型的整篇与逐字核对均读此目录（不经 ES）。配置：默认 `{QA4_DATA_DIR}/zhi_shi_html/read_life_v2`，可用 `QA4_LIFE_HTML_DIR` 覆盖。
- **话题注解 map_note_json**：把本机 `qa4/data/map_note_json/`（含 `MANIFEST.json` + 3500 个 `map_note_*.json`）**整个目录**传到服务器数据根下同路径；传输方式同 `reading_json`，**只碰 qa4 的数据目录**。话题注解读此目录（不经 ES）；`qa4_map_note` ES 仍供通用检索。配置：默认 `{QA4_DATA_DIR}/map_note_json`，可用 `QA4_MAP_NOTE_JSON_DIR` 覆盖。
- **诗歌**：代码侧仍可能回退读 Windows 本机诗歌目录；**服务器上 `qa4_hymns`（或等价）ES 索引必须完整导入**，否则按首数/歌词取诗会失败。
- **生命读经 PDF**：`/lsm/`（或前端静态映射的 LSM PDF）放到服务器静态目录，保证经文/生命读经相关页能打开 PDF。

## 外部依赖与密钥（不在仓库填值）

上线环境需自行配置（勿提交 `.env`）：

- **Gemini**（英文翻译等）：`GEMINI_API_KEY` / `QA4_GEMINI_API_KEY`
- **MiniMax 朗读**：`MINIMAX_API_KEY` + `MINIMAX_GROUP_ID`（或 `QA4_*` 同名）
- **OpenAI**（语音 ASR）：`OPENAI_API_KEY` / `QA4_OPENAI_API_KEY`
- **OpenCC**（简繁）：Python 包 `opencc-python-reimplemented`（见 `qa4/backend/requirements.txt`）
- 部署前核对 `requirements.txt` 是否有本批新增依赖并已安装

（`QA4_DEV_AUTOLOGIN` 上线前 grep 为 0：见上文，不重复。）
