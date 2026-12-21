# -*- coding: utf-8 -*-
"""
3.0 问答 v2.0（2026-12-20）：问题理解 → 多路检索 → 逐段把关（不够则放宽重试一次）→ 引文核对。
v2.3：检索加强——篇题/小节题路、各索引配额、跨书近重复去除、按判断要点补缺、取前后邻段。

只用于「一般问题」这条路；经文、定向两条路不经过这里。
索引、图谱与 3.0 相同（kg-rag_* 七个索引、3.5 图谱的 Concept 词表）。
编排在 qa_service._run_pipeline_until_step4 里，本模块只提供各步函数。
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
from typing import Any

logger = logging.getLogger("qa")

# ---------------------------------------------------------------------------
# 参数（可用环境变量调整）
# ---------------------------------------------------------------------------
QUERY_ROUTE_TOP_N = int(os.environ.get("QA_V2_QUERY_TOP_N", "12"))      # 每条检索句精排后留几段
DEEP_ROUTE_TOP_N = int(os.environ.get("QA_V2_DEEP_TOP_N", "5"))         # 每个深层词扩展路留几段
MAX_DEEP_ROUTES = int(os.environ.get("QA_V2_MAX_DEEP", "3"))            # 深层词扩展路最多几条
PHRASE_TOP_K = int(os.environ.get("QA_V2_PHRASE_TOP_K", "8"))           # 每个词字面匹配取几段
MAX_PHRASE_TERMS = int(os.environ.get("QA_V2_MAX_PHRASE_TERMS", "6"))   # 字面匹配最多几个词
CANDIDATE_N = int(os.environ.get("QA_V2_CANDIDATES", "30"))             # 送把关的段落数
PER_MESSAGE_CAP = int(os.environ.get("QA_V2_PER_MESSAGE", "3"))         # 同一篇最多几段
JUDGE_CHARS = int(os.environ.get("QA_V2_JUDGE_CHARS", "500"))           # 把关时每段看多少字
GEN_MAX_PASSAGES = int(os.environ.get("QA_V2_GEN_MAX", "20"))           # 送生成的段落上限
RETRY_TERM_TOP_N = int(os.environ.get("QA_V2_RETRY_TERM_TOP_N", "6"))   # 重试时每个词精排后留几段
RETRY_PHRASE_TOP_K = int(os.environ.get("QA_V2_RETRY_PHRASE_TOP_K", "15"))
RETRY_CANDIDATE_N = int(os.environ.get("QA_V2_RETRY_CANDIDATES", "20"))

SHAPES = ("term", "question", "verify", "compare", "practice")
PRACTICE_CANDIDATE_N = int(os.environ.get("QA_V2_PRACTICE_CANDIDATES", "36"))  # 生活应用类送把关的段落数
PRACTICE_GEN_MAX = int(os.environ.get("QA_V2_PRACTICE_GEN_MAX", "24"))          # 生活应用类送生成的段落上限

# v2.3 检索加强
TITLE_ROUTE_ON = os.environ.get("QA_V2_TITLE_ROUTE", "1") != "0"
TITLE_MAX_TERMS = int(os.environ.get("QA_V2_TITLE_MAX_TERMS", "3"))       # 篇题路最多几个词
TITLE_HITS_K = int(os.environ.get("QA_V2_TITLE_HITS_K", "40"))            # 每个词标题命中取几段
TITLE_MAX_MESSAGES = int(os.environ.get("QA_V2_TITLE_MAX_MESSAGES", "2")) # 篇题命中：最多取几篇的开头
TITLE_OPENING_N = int(os.environ.get("QA_V2_TITLE_OPENING_N", "2"))       # 每篇取开头几段
TITLE_SECTION_N = int(os.environ.get("QA_V2_TITLE_SECTION_N", "4"))       # 小节题命中：留几段
TITLE_RESERVED = int(os.environ.get("QA_V2_TITLE_RESERVED", "4"))         # 篇题路保底进候选的段数
INDEX_MIN = int(os.environ.get("QA_V2_INDEX_MIN", "2"))                   # 每个有命中的索引至少几段
INDEX_MAX_SHARE = float(os.environ.get("QA_V2_INDEX_MAX_SHARE", "0.5"))   # 单一索引最多占候选的比例
DUP_JACCARD = float(os.environ.get("QA_V2_DUP_JACCARD", "0.6"))           # 近重复判定（8 字片段 Jaccard）
GAP_MAX_POINTS = int(os.environ.get("QA_V2_GAP_MAX_POINTS", "3"))         # 补缺最多几个判断要点
GAP_ROUTE_TOP_N = int(os.environ.get("QA_V2_GAP_TOP_N", "8"))
GAP_CANDIDATE_N = int(os.environ.get("QA_V2_GAP_CANDIDATES", "15"))
NEIGHBOR_ON = os.environ.get("QA_V2_NEIGHBORS", "1") != "0"
NEIGHBOR_TOP = int(os.environ.get("QA_V2_NEIGHBOR_TOP", "12"))            # 前几段取邻段
NEIGHBOR_BASE_MAX = int(os.environ.get("QA_V2_NEIGHBOR_BASE_MAX", "700")) # 本段超过这个字数就不再加邻段
NEIGHBOR_CHARS = int(os.environ.get("QA_V2_NEIGHBOR_CHARS", "300"))       # 每边邻段最多取多少字


def _uniq(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for x in items:
        x = str(x or "").strip()
        if x and x not in seen:
            seen.add(x)
            out.append(x)
    return out


def _msg_key(doc: dict) -> str:
    mk = doc.get("message_key")
    if mk:
        return str(mk)
    cid = str(doc.get("chunk_id") or "")
    # 退一步：chunk_id 去掉最后一段序号
    return re.sub(r"[-_]\d+(_p\d+)?$", "", cid) or cid


# ---------------------------------------------------------------------------
# 第 2 步：问题理解（Sonnet 5.5）
# ---------------------------------------------------------------------------

async def understand(question: str, neo4j_client, history: list[dict] | None = None) -> dict:
    """
    返回 dict，字段：
      standalone_question, intent, shape, surface, ministry_terms, deep, queries[{angle,q}], key_points,
      concepts（surface 中在词表里的 + deep，供图谱参考）, rewritten_query（=第一条检索句，兼容旧字段）,
      greek_terms_context, key_verses_context, graph_context, cost_usd, failed(bool)
    失败时退回原问题，不中断。
    """
    from back_qa.qa.prompts import QUESTION_UNDERSTANDING
    from back_qa.qa.qa_service import STEP1_MODEL, _call_llm, _calc_cost, _safe_parse_json

    history = history or []
    lines = [
        f"第{i + 1}轮：{str(t.get('question', '')).strip()}"
        for i, t in enumerate(history[-3:])
        if str(t.get("question", "")).strip()
    ]
    history_questions = ("对话历史（仅供理解追问上下文）：\n" + "\n".join(lines) + "\n\n") if lines else ""

    try:
        concept_names = neo4j_client.get_concept_names() if neo4j_client is not None else []
    except Exception:
        concept_names = []
    vocab = set(concept_names)
    concept_list = "\n".join(f"- {n}" for n in concept_names) if concept_names else "（词表暂不可用，deep 留空）"

    prompt = QUESTION_UNDERSTANDING.format(
        history_questions=history_questions,
        question=question,
        concept_list=concept_list,
    )

    out: dict[str, Any] = {
        "standalone_question": question,
        "intent": question,
        "shape": "question",
        "surface": [],
        "ministry_terms": [],
        "deep": [],
        "queries": [{"angle": "原问题", "q": question}],
        "key_points": [],
        "cost_usd": 0.0,
        "failed": False,
    }

    parsed = None
    try:
        raw, usage = await _call_llm(
            prompt,
            STEP1_MODEL,
            temperature=0,
            max_tokens=int(os.environ.get("QA_V2_UNDERSTAND_MAX_TOKENS", "6000")),
            system="你是一位深研圣经与职事文献的神学助手。请严格按要求的格式输出 JSON，不输出其他内容。",
        )
        out["cost_usd"] = _calc_cost(STEP1_MODEL, usage)
        parsed = _safe_parse_json(raw)
        if not parsed:
            logger.warning("[QA-v2] 问题理解 JSON 解析失败，raw=%s", (raw or "")[:300])
    except Exception as e:
        logger.warning("[QA-v2] 问题理解调用失败，退回原问题: %s", e)

    if not parsed:
        out["failed"] = True
    else:
        sq = str(parsed.get("standalone_question") or "").strip()
        if sq:
            out["standalone_question"] = sq
        it = str(parsed.get("intent") or "").strip()
        if it:
            out["intent"] = it
        sh = str(parsed.get("shape") or "").strip().lower()
        out["shape"] = sh if sh in SHAPES else "question"

        def _strs(key: str, limit: int) -> list[str]:
            v = parsed.get(key)
            if not isinstance(v, list):
                return []
            return _uniq([str(x) for x in v])[:limit]

        out["surface"] = _strs("surface", 3)
        out["ministry_terms"] = _strs("ministry_terms", 6)
        deep = _strs("deep", 5)
        if vocab:
            dropped = [d for d in deep if d not in vocab]
            if dropped:
                logger.info("[QA-v2] deep 不在词表，去掉：%s", dropped)
            deep = [d for d in deep if d in vocab]
        out["deep"] = deep
        out["key_points"] = _strs("key_points", 4 if out["shape"] == "practice" else 3)

        qs: list[dict] = []
        seen_q: set[str] = set()
        for item in parsed.get("queries") or []:
            if isinstance(item, dict):
                q = str(item.get("q") or "").strip()
                angle = str(item.get("angle") or "").strip() or "检索"
            else:
                q, angle = str(item or "").strip(), "检索"
            if q and q not in seen_q:
                seen_q.add(q)
                qs.append({"angle": angle[:12], "q": q[:60]})
        if qs:
            out["queries"] = qs[: 6 if out["shape"] == "practice" else 5]

    # 供图谱参考的概念：surface 中在词表里的 + deep
    concepts = _uniq([s for s in out["surface"] if s in vocab] + out["deep"])
    out["concepts"] = concepts
    out["rewritten_query"] = out["queries"][0]["q"] if out["queries"] else question
    out["reasoning"] = out["intent"]

    # 图谱参考（与 3.0 相同的三项；只取得到词表里有的词）
    out["greek_terms_context"] = ""
    out["key_verses_context"] = ""
    out["graph_context"] = ""
    if concepts and neo4j_client is not None:
        try:
            gm = neo4j_client.get_greek_terms(concepts)
            if gm:
                out["greek_terms_context"] = "\n【相关原文参考】\n" + "\n".join(f"- {c}：{g}" for c, g in gm.items()) + "\n"
        except Exception as e:
            logger.warning("[QA-v2] get_greek_terms 失败: %s", e)
        try:
            vm = neo4j_client.get_key_verses(concepts)
            if vm:
                vl = [f"- {sid}：{stext}" for _c, vs in vm.items() for sid, stext in vs[:3]]
                if vl:
                    out["key_verses_context"] = "\n【相关关键经文】\n" + "\n".join(vl) + "\n"
        except Exception as e:
            logger.warning("[QA-v2] get_key_verses 失败: %s", e)
        try:
            rels = neo4j_client.get_concept_relations(concepts)
            if rels:
                labels = {"CONTAINS": "包含", "OPPOSES": "对立", "LEADS_TO": "引导",
                          "EXPERIENCES": "经历", "PRACTICED_AS": "实践", "LOCATED_IN": "位于"}
                rl = [f"- {r['from']} [{labels.get(r['rel'], r['rel'])}] {r['to']}" for r in rels]
                out["graph_context"] = "\n【概念关系参考】\n" + "\n".join(rl) + "\n"
        except Exception as e:
            logger.warning("[QA-v2] get_concept_relations 失败: %s", e)

    logger.info(
        "[QA-v2] 理解 shape=%s intent=%s queries=%s terms=%s deep=%s failed=%s",
        out["shape"], out["intent"][:60], [q["q"] for q in out["queries"]],
        out["ministry_terms"], out["deep"], out["failed"],
    )
    return out


# ---------------------------------------------------------------------------
# 第 3 步：多路检索
# ---------------------------------------------------------------------------

async def _hybrid_route(es_client, query: str, top_n: int, bm25_k: int, dense_k: int) -> list[dict]:
    """与 3.0 主路相同：BM25 + 向量 → RRF → 精排。"""
    import back_shared.retrieval as retrieval
    from back_qa.qa.qa_service import QA_INDEX, RRF_K

    bm25, dense = await asyncio.gather(
        retrieval.bm25_search(es_client, query, QA_INDEX, top_k=bm25_k),
        retrieval.dense_search(es_client, query, QA_INDEX, top_k=dense_k),
    )
    merged = await retrieval.rrf_merge(bm25, dense, k=RRF_K)
    return await retrieval.rerank(merged, query, top_n=top_n)


async def _phrase_route(es_client, phrase: str, top_k: int) -> list[dict]:
    import back_shared.retrieval as retrieval
    from back_qa.qa.qa_service import QA_INDEX

    return await retrieval.phrase_search(es_client, phrase, QA_INDEX, top_k=top_k)


async def _run_routes(routes: list[tuple[str, Any]]) -> tuple[list[dict], list[dict]]:
    """routes: [(name, coroutine)] → (去重合并后的段落, 各路统计)。段落带 routes 字段。"""
    results = await asyncio.gather(*(c for _n, c in routes), return_exceptions=True)
    pool: dict[str, dict] = {}
    order: list[str] = []
    stats: list[dict] = []
    for (name, _c), res in zip(routes, results):
        if isinstance(res, Exception):
            logger.warning("[QA-v2] 检索路失败 %s: %s", name, res)
            stats.append({"route": name, "n": 0, "error": str(res)[:120]})
            continue
        stats.append({"route": name, "n": len(res)})
        for d in res:
            cid = d.get("chunk_id")
            if not cid:
                continue
            if cid not in pool:
                dd = dict(d)
                dd["routes"] = [name]
                pool[cid] = dd
                order.append(cid)
            elif name not in pool[cid]["routes"]:
                pool[cid]["routes"].append(name)
    return [pool[c] for c in order], stats


def _index_of(doc: dict) -> str:
    idx = str(doc.get("_index") or "")
    if idx:
        return idx
    cid = str(doc.get("chunk_id") or "")
    m = re.match(r"(map_note|7feasts|map_7feasts|life|cwwl|cwwn|others|bib)", cid)
    return m.group(1) if m else "?"


_DUP_PUNCT = re.compile(r"[\s　，。、：:；;“”\"‘’'（）()《》〈〉「」『』—\-–·？?！!,.…\[\]【】]")


def _shingles(text: str, k: int = 8, head: int = 400) -> set[str]:
    t = _DUP_PUNCT.sub("", text or "")[:head]
    if len(t) <= k:
        return {t} if t else set()
    return {t[i:i + k] for i in range(0, len(t) - k + 1, 2)}


def _dedupe_near(docs: list[dict]) -> tuple[list[dict], int]:
    """跨书近重复（同一篇信息收在不同书里）只留排前的一段；被去掉的出处记在 dup_sources。"""
    kept: list[dict] = []
    sigs: list[set[str]] = []
    removed = 0
    for d in docs:
        sg = _shingles(d.get("text") or "")
        dup_of = None
        if sg:
            for j, other in enumerate(sigs):
                if not other:
                    continue
                inter = len(sg & other)
                if inter and inter / len(sg | other) >= DUP_JACCARD:
                    dup_of = j
                    break
        if dup_of is not None:
            removed += 1
            tgt = kept[dup_of]
            alt = (d.get("source_zh") or d.get("book_title") or "").strip()
            if alt:
                tgt.setdefault("dup_sources", [])
                if alt not in tgt["dup_sources"]:
                    tgt["dup_sources"].append(alt)
            continue
        kept.append(d)
        sigs.append(sg)
    return kept, removed


async def _rank_and_cap(docs: list[dict], rank_query: str, n: int,
                        reserved_ids: list[str] | None = None) -> list[dict]:
    """
    按问题整体精排 → 去近重复 → 选 n 段：
      ① 保底段（篇题路等，reserved_ids，最多 TITLE_RESERVED 段）；
      ② 每个有命中的索引至少 INDEX_MIN 段；
      ③ 其余按名次补满；同一篇最多 PER_MESSAGE_CAP 段，单一索引最多占 INDEX_MAX_SHARE。
    最后按精排名次排列。
    """
    import math
    import back_shared.retrieval as retrieval

    if not docs:
        return []
    ranked = await retrieval.rerank(docs, rank_query, top_n=min(len(docs), max(n * 2, n + 10)))
    # 精排结果里没有的（top_n 截掉的）按原序补在后面，避免丢段
    seen = {d.get("chunk_id") for d in ranked}
    ranked += [d for d in docs if d.get("chunk_id") not in seen]
    # 精排返回的是副本，把 routes 等字段带回来
    by_id = {d.get("chunk_id"): d for d in docs}
    for d in ranked:
        src = by_id.get(d.get("chunk_id"))
        if src is not None and src is not d:
            for k in ("routes", "title_hit"):
                if k in src and k not in d:
                    d[k] = src[k]
    ranked, n_dup = _dedupe_near(ranked)
    if n_dup:
        logger.info("[QA-v2] 去近重复 %d 段", n_dup)

    pos = {d.get("chunk_id"): i for i, d in enumerate(ranked)}
    idx_cap = max(INDEX_MIN, math.ceil(n * INDEX_MAX_SHARE))
    per_msg: dict[str, int] = {}
    per_idx: dict[str, int] = {}
    chosen: list[dict] = []
    chosen_ids: set[str] = set()

    def _take(d: dict, ignore_idx_cap: bool = False) -> bool:
        cid = d.get("chunk_id")
        if cid in chosen_ids or len(chosen) >= n:
            return False
        mk, ix = _msg_key(d), _index_of(d)
        if per_msg.get(mk, 0) >= PER_MESSAGE_CAP:
            return False
        if not ignore_idx_cap and per_idx.get(ix, 0) >= idx_cap:
            return False
        per_msg[mk] = per_msg.get(mk, 0) + 1
        per_idx[ix] = per_idx.get(ix, 0) + 1
        chosen.append(d)
        chosen_ids.add(cid)
        return True

    # ① 保底
    res = [r for r in (reserved_ids or []) if r in pos][:TITLE_RESERVED]
    for cid in res:
        _take(ranked[pos[cid]], ignore_idx_cap=True)
    # ② 各索引最少段数
    need: dict[str, int] = {}
    for d in ranked:
        need.setdefault(_index_of(d), 0)
    for ix in need:
        for d in ranked:
            if per_idx.get(ix, 0) >= INDEX_MIN:
                break
            if _index_of(d) == ix:
                _take(d)
    # ③ 按名次补满
    for d in ranked:
        if len(chosen) >= n:
            break
        _take(d)
    chosen.sort(key=lambda d: pos.get(d.get("chunk_id"), 10 ** 6))
    return chosen


def _rank_query(und: dict) -> str:
    sq = und.get("standalone_question") or ""
    it = und.get("intent") or ""
    return f"{sq}\n{it}".strip() if it and it != sq else sq


def _chunk_order(doc: dict) -> tuple:
    """同一篇内的阅读顺序：chunk_id 去掉 message_key 前缀后的各段数字（_p1/_p2 也排进去）。"""
    cid = str(doc.get("chunk_id") or "")
    mk = str(doc.get("message_key") or "")
    tail = cid[len(mk):] if mk and cid.startswith(mk) else cid
    nums = tuple(int(x) for x in re.findall(r"\d+", tail))
    return nums or (10 ** 9,)


def _title_terms(und: dict) -> list[str]:
    terms = _uniq((und.get("surface") or []) + (und.get("ministry_terms") or []))
    return [t for t in terms if 2 <= len(t) <= 12][:TITLE_MAX_TERMS]


async def _title_route(es_client, term: str, rank_query: str) -> list[dict]:
    """
    篇题 / 小节题含此词：
      篇题命中 → 取精排靠前的 TITLE_MAX_MESSAGES 篇，各取开头 TITLE_OPENING_N 段（title_hit=message）；
      小节题命中 → 取精排靠前的 TITLE_SECTION_N 段（title_hit=section）。
    """
    import back_shared.retrieval as retrieval
    from back_qa.qa.qa_service import QA_INDEX

    hits = await retrieval.title_search(es_client, term, QA_INDEX, top_k=TITLE_HITS_K)
    if not hits:
        return []
    msg_hits = [h for h in hits if h.get("title_hit") == "message"]
    sec_hits = [h for h in hits if h.get("title_hit") != "message"]
    out: list[dict] = []
    if msg_hits:
        # 每篇留一段代表，按问题精排，挑最相关的几篇
        reps: dict[str, dict] = {}
        for h in msg_hits:
            reps.setdefault(_msg_key(h), h)
        rep_list = list(reps.values())
        if len(rep_list) > TITLE_MAX_MESSAGES:
            rep_list = await retrieval.rerank(rep_list, f"{term}\n{rank_query}", top_n=TITLE_MAX_MESSAGES)
        keys = [_msg_key(h) for h in rep_list[:TITLE_MAX_MESSAGES]]
        chunks = await retrieval.fetch_message_chunks(es_client, keys, QA_INDEX)
        by_msg: dict[str, list[dict]] = {}
        for c in chunks:
            by_msg.setdefault(_msg_key(c), []).append(c)
        for k in keys:
            lst = sorted(by_msg.get(k) or [], key=_chunk_order)
            for c in lst[:TITLE_OPENING_N]:
                c = dict(c)
                c["title_hit"] = "message"
                out.append(c)
    if sec_hits:
        if len(sec_hits) > TITLE_SECTION_N:
            sec_hits = await retrieval.rerank(sec_hits, f"{term}\n{rank_query}", top_n=TITLE_SECTION_N)
        for c in sec_hits[:TITLE_SECTION_N]:
            c = dict(c)
            c["title_hit"] = "section"
            out.append(c)
    return out


async def retrieve(und: dict, es_client, params: dict | None = None) -> tuple[list[dict], list[dict]]:
    """多路检索，返回 (送把关的候选段落, 各路统计)。"""
    params = params or {}
    bm25_k = int(params.get("bm25_top_k", 30))
    dense_k = int(params.get("dense_top_k", 30))
    q_top = int(params.get("query_top_n", QUERY_ROUTE_TOP_N))
    rq = _rank_query(und)

    routes: list[tuple[str, Any]] = []
    for item in und.get("queries") or []:
        routes.append((f"检索句·{item.get('angle', '')}：{item['q']}",
                       _hybrid_route(es_client, item["q"], q_top, bm25_k, dense_k)))
    sq = und.get("standalone_question") or ""
    if sq and sq not in [i["q"] for i in und.get("queries") or []]:
        routes.append((f"原问题：{sq}", _hybrid_route(es_client, sq, q_top, bm25_k, dense_k)))
    first_q = (und.get("queries") or [{"q": sq}])[0]["q"]
    for c in (und.get("deep") or [])[:MAX_DEEP_ROUTES]:
        routes.append((f"深层词：{c}", _hybrid_route(es_client, f"{first_q} {c}", DEEP_ROUTE_TOP_N, 15, 15)))
    for t in _uniq((und.get("surface") or []) + (und.get("ministry_terms") or []))[:MAX_PHRASE_TERMS]:
        if len(t) >= 2:
            routes.append((f"字面：{t}", _phrase_route(es_client, t, PHRASE_TOP_K)))
    if TITLE_ROUTE_ON:
        for t in _title_terms(und):
            routes.append((f"篇题：{t}", _title_route(es_client, t, rq)))

    docs, stats = await _run_routes(routes)
    reserved = [d.get("chunk_id") for d in docs
                if any(r.startswith("篇题：") for r in d.get("routes") or [])]
    # 篇题命中的「篇开头」优先于「小节题」
    reserved.sort(key=lambda cid: 0 if next((d for d in docs if d.get("chunk_id") == cid), {}).get("title_hit") == "message" else 1)
    default_n = PRACTICE_CANDIDATE_N if und.get("shape") == "practice" else CANDIDATE_N
    cands = await _rank_and_cap(docs, rq, int(params.get("candidates", default_n)), reserved_ids=reserved)
    logger.info("[QA-v2] 检索 路数=%d 合并=%d 候选=%d 篇题保底=%d", len(routes), len(docs), len(cands), len(reserved))
    return cands, stats


def uncovered_points(und: dict, jr: dict) -> list[str]:
    """把关后没被材料覆盖的判断要点（把关失败或已「够」时返回空）。"""
    kp = und.get("key_points") or []
    if not kp or jr.get("failed") or jr.get("verdict") == "够":
        return []
    covered: set[int] = set()
    for x in jr.get("covered") or []:
        try:
            covered.add(int(x))
        except (TypeError, ValueError):
            continue
    return [k for i, k in enumerate(kp, 1) if i not in covered][:GAP_MAX_POINTS]


async def retrieve_gaps(und: dict, points: list[str], es_client, exclude_ids: set[str]) -> tuple[list[dict], list[dict]]:
    """按没覆盖的判断要点逐点再找：每点一条「要点」路 + 一条「主词＋要点」路；排除已看过的段落。"""
    terms = _uniq((und.get("surface") or []) + (und.get("ministry_terms") or []))
    head = terms[0] if terms else ""
    routes: list[tuple[str, Any]] = []
    for p in points:
        routes.append((f"补缺·要点：{p}", _hybrid_route(es_client, p, GAP_ROUTE_TOP_N, 20, 20)))
        if head and head not in p:
            routes.append((f"补缺·主词＋要点：{head} {p}",
                           _hybrid_route(es_client, f"{head} {p}", GAP_ROUTE_TOP_N, 20, 20)))
    docs, stats = await _run_routes(routes)
    docs = [d for d in docs if d.get("chunk_id") not in exclude_ids]
    rq = (und.get("standalone_question") or "") + "\n" + "；".join(points)
    cands = await _rank_and_cap(docs, rq, GAP_CANDIDATE_N)
    logger.info("[QA-v2] 补缺检索 要点=%s 新段落=%d 候选=%d", points, len(docs), len(cands))
    return cands, stats


def _tail_text(text: str, limit: int) -> str:
    """取一段的末尾，从句子开头切入（尽量不从半句开始）。"""
    t = (text or "").strip()
    if len(t) <= limit:
        return t
    cut = t[-limit:]
    m = re.search(r"[。！？；]", cut)
    return cut[m.end():].strip() if m and m.end() < len(cut) - 10 else cut


def _head_text(text: str, limit: int) -> str:
    """取一段的开头，到句末为止（尽量不停在半句）。"""
    t = (text or "").strip()
    if len(t) <= limit:
        return t
    cut = t[:limit]
    ends = [m.end() for m in re.finditer(r"[。！？；]", cut)]
    return cut[:ends[-1]] if ends and ends[-1] > 20 else cut


async def expand_neighbors(passages: list[dict], es_client) -> tuple[list[dict], dict]:
    """
    给排前的段落接上同一篇里紧挨着的前后段（不跨小节；邻段若本身已入选则不重复），
    使引文上下文完整。返回 (新段落列表, 统计)。失败时原样返回。
    """
    stats = {"expanded": 0, "neighbors": 0}
    if not NEIGHBOR_ON or not passages:
        return passages, stats
    import back_shared.retrieval as retrieval
    from back_qa.qa.qa_service import QA_INDEX

    targets = [
        i for i, p in enumerate(passages[:NEIGHBOR_TOP])
        if p.get("message_key") and "bib" not in _index_of(p)
        and len((p.get("text") or "")) < NEIGHBOR_BASE_MAX
    ]
    if not targets:
        return passages, stats
    keys = _uniq([passages[i]["message_key"] for i in targets])
    try:
        chunks = await retrieval.fetch_message_chunks(es_client, keys, QA_INDEX)
    except Exception as e:
        logger.warning("[QA-v2] 取邻段失败: %s", e)
        return passages, stats
    by_msg: dict[str, list[dict]] = {}
    for c in chunks:
        by_msg.setdefault(_msg_key(c), []).append(c)
    for k in by_msg:
        by_msg[k].sort(key=_chunk_order)
    in_use = {p.get("chunk_id") for p in passages}
    out = list(passages)
    for i in targets:
        p = passages[i]
        lst = by_msg.get(_msg_key(p)) or []
        ids = [c.get("chunk_id") for c in lst]
        if p.get("chunk_id") not in ids:
            continue
        j = ids.index(p.get("chunk_id"))
        sec = p.get("section_title")
        before = after = ""
        used: list[str] = []
        if j > 0:
            c = lst[j - 1]
            if c.get("chunk_id") not in in_use and c.get("section_title") == sec:
                before = _tail_text(c.get("text") or "", NEIGHBOR_CHARS)
                if before:
                    used.append(c.get("chunk_id"))
        if j + 1 < len(lst):
            c = lst[j + 1]
            if c.get("chunk_id") not in in_use and c.get("section_title") == sec:
                after = _head_text(c.get("text") or "", NEIGHBOR_CHARS)
                if after:
                    used.append(c.get("chunk_id"))
        if not used:
            continue
        np_ = dict(p)
        np_["core_text"] = p.get("text") or ""
        np_["text"] = "\n".join(x for x in (before, (p.get("text") or "").strip(), after) if x)
        np_["neighbors"] = used
        out[i] = np_
        in_use.update(used)
        stats["expanded"] += 1
        stats["neighbors"] += len(used)
    logger.info("[QA-v2] 邻段 扩展=%d 段，接上邻段 %d 段", stats["expanded"], stats["neighbors"])
    return out, stats


async def retrieve_retry(und: dict, raw_question: str, es_client, exclude_ids: set[str]) -> tuple[list[dict], list[dict]]:
    """放宽重试：用户原话、每个词单独检索、加大字面匹配；排除已看过的段落。"""
    routes: list[tuple[str, Any]] = []
    sq = und.get("standalone_question") or ""
    if raw_question and raw_question != sq:
        routes.append((f"重试·用户原话：{raw_question}", _hybrid_route(es_client, raw_question, QUERY_ROUTE_TOP_N, 30, 30)))
    terms = _uniq((und.get("surface") or []) + (und.get("ministry_terms") or []) + (und.get("deep") or []))[:MAX_PHRASE_TERMS + 2]
    for t in terms:
        routes.append((f"重试·单词：{t}", _hybrid_route(es_client, t, RETRY_TERM_TOP_N, 20, 20)))
        if len(t) >= 2:
            routes.append((f"重试·字面：{t}", _phrase_route(es_client, t, RETRY_PHRASE_TOP_K)))
    if not routes:
        routes.append((f"重试·原问题：{sq}", _hybrid_route(es_client, sq, QUERY_ROUTE_TOP_N * 2, 60, 60)))
    docs, stats = await _run_routes(routes)
    docs = [d for d in docs if d.get("chunk_id") not in exclude_ids]
    cands = await _rank_and_cap(docs, _rank_query(und), RETRY_CANDIDATE_N)
    logger.info("[QA-v2] 重试检索 路数=%d 新段落=%d 候选=%d", len(routes), len(docs), len(cands))
    return cands, stats


# ---------------------------------------------------------------------------
# 第 4 步：逐段把关（Haiku 5.5）
# ---------------------------------------------------------------------------

async def judge(und: dict, passages: list[dict]) -> dict:
    """
    返回 {"keep": [passage...], "keep_idx": [1-based], "verdict": 够|部分够|不够|未判断,
          "covered": [...], "missing": str, "cost_usd": float, "failed": bool}
    调用失败时全部放行（verdict=未判断）。
    """
    from back_qa.qa.prompts import PASSAGE_JUDGE
    from back_qa.qa.qa_service import STEP3_MODEL, _call_llm, _calc_cost, _safe_parse_json

    if not passages:
        return {"keep": [], "keep_idx": [], "verdict": "不够", "covered": [], "missing": "没有找到材料",
                "cost_usd": 0.0, "failed": False}

    lines = []
    for i, p in enumerate(passages, 1):
        text = re.sub(r"\s+", " ", (p.get("text") or "").strip())[:JUDGE_CHARS]
        src = (p.get("book_title") or "").strip()
        mt = (p.get("message_title") or "").strip()
        lines.append(f"[{i}] {src}{('，' + mt) if mt else ''}\n{text}")
    kp = und.get("key_points") or []
    key_points = "\n".join(f"{i}. {k}" for i, k in enumerate(kp, 1)) if kp else "1. 讲到这个问题的实质内容"
    prompt = PASSAGE_JUDGE.format(
        question=und.get("standalone_question") or "",
        intent=und.get("intent") or "",
        key_points=key_points,
        passages="\n---\n".join(lines),
    )
    try:
        raw, usage = await _call_llm(prompt, STEP3_MODEL, temperature=0, max_tokens=1500)
        cost = _calc_cost(STEP3_MODEL, usage)
    except Exception as e:
        logger.warning("[QA-v2] 把关调用失败，全部放行: %s", e)
        return {"keep": list(passages), "keep_idx": list(range(1, len(passages) + 1)), "verdict": "未判断",
                "covered": [], "missing": "", "cost_usd": 0.0, "failed": True}

    parsed = _safe_parse_json(raw)
    if not parsed or not isinstance(parsed.get("keep"), list):
        logger.warning("[QA-v2] 把关 JSON 解析失败，全部放行，raw=%s", (raw or "")[:300])
        return {"keep": list(passages), "keep_idx": list(range(1, len(passages) + 1)), "verdict": "未判断",
                "covered": [], "missing": "", "cost_usd": cost, "failed": True}

    idx: list[int] = []
    for x in parsed.get("keep") or []:
        try:
            n = int(x)
        except (TypeError, ValueError):
            continue
        if 1 <= n <= len(passages) and n not in idx:
            idx.append(n)
    idx.sort()
    verdict = str(parsed.get("verdict") or "").strip()
    if verdict not in ("够", "部分够", "不够"):
        verdict = "部分够" if idx else "不够"
    if len(idx) < 2:
        verdict = "不够"
    elif verdict == "不够":
        verdict = "部分够"
    res = {
        "keep": [passages[i - 1] for i in idx],
        "keep_idx": idx,
        "verdict": verdict,
        "covered": parsed.get("covered") if isinstance(parsed.get("covered"), list) else [],
        "missing": str(parsed.get("missing") or "").strip(),
        "cost_usd": cost,
        "failed": False,
    }
    logger.info("[QA-v2] 把关 候选=%d 保留=%d verdict=%s missing=%s",
                len(passages), len(idx), verdict, res["missing"][:60])
    return res


# ---------------------------------------------------------------------------
# 第 7 步：引文核对（只记录，不改答案）
# ---------------------------------------------------------------------------

_PUNCT = re.compile(r"[\s　，。、：:；;“”\"‘’'（）()《》〈〉「」『』—\-–·？?！!,.…\[\]【】]")
_QUOTE = re.compile(r"「([^「」]{2,800})」")


def _norm(s: str) -> str:
    return _PUNCT.sub("", s or "")


def check_quotes(answer: str, passages: list[dict]) -> dict:
    """答案中每段「」内容是否逐字出现在送入的段落里（去掉标点与空白后比对）。"""
    body = (answer or "").split("【引用书目】", 1)[0]
    corpus = _norm("\n".join((p.get("text") or "") for p in passages or []))
    total = 0
    bad: list[str] = []
    for m in _QUOTE.finditer(body):
        q = m.group(1)
        nq = _norm(q)
        if len(nq) < 4:
            continue
        total += 1
        if nq not in corpus:
            bad.append(q[:60])
    if bad:
        logger.warning("[QA-v2] 引文核对：%d/%d 段对不上原文，例：%s", len(bad), total, bad[:3])
    return {"total": total, "n_unverified": len(bad), "unverified": bad[:20]}
