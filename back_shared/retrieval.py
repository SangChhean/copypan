# -*- coding: utf-8 -*-
"""检索模块：BM25、Dense、RRF、Reranker。供 qa_service 编排调用，不负责流程编排。"""
import asyncio
import logging
from typing import Any

logger = logging.getLogger("qa")

from back_shared.embedding_adapter import get_embedding
import back_shared.reranker_service as reranker_service


async def bm25_search(
    es: Any,
    query: str,
    index: str,
    top_k: int = 30,
) -> list[dict[str, Any]]:
    """
    BM25 关键词检索。
    :param es: 已初始化的 Elasticsearch 客户端实例（同步）
    :param query: 查询字符串
    :param index: 索引名
    :param top_k: 返回条数（≤0 时不请求 ES，返回空列表）
    :return: [{"chunk_id", "text", "score", "source": "bm25", ...metadata}, ...]
    """
    if top_k <= 0:
        return []
    body = {
        "query": {
            "match": {
                "text": {"query": query, "analyzer": "ik_smart"},
            }
        },
        "size": top_k,
        "_source": [
            "chunk_id",
            "text",
            "book_title",
            "author",
            "source_zh",
            "message_key",
            "message_number",
            "message_title",
            "section_title",
            "paragraph_type",
            "tokens",
            "en",
            "source_en",
        ],
    }
    try:
        resp = await asyncio.to_thread(es.search, index=index, body=body)
    except Exception as e:
        logger.warning("[QA] BM25 检索失败: %s", e)
        return []
    out = []
    for hit in (resp.get("hits") or {}).get("hits") or []:
        src = (hit.get("_source") or {}).copy()
        src["score"] = hit.get("_score") or 0.0
        src["source"] = "bm25"
        src["_index"] = hit.get("_index") or ""
        src.setdefault("chunk_id", hit.get("_id", ""))
        out.append(src)
    return out


async def dense_search(
    es: Any,
    query_text: str,
    index: str,
    top_k: int = 30,
    num_candidates: int = 100,
) -> list[dict[str, Any]]:
    """
    向量 kNN 检索。
    :param es: Elasticsearch 客户端实例
    :param query_text: 查询文本
    :param index: 索引名
    :param top_k: 返回条数（≤0 时不请求 ES，返回空列表）
    :param num_candidates: kNN 候选数
    :return: [{"chunk_id", "text", "score", "source": "dense", ...metadata}, ...]
    """
    if top_k <= 0:
        return []
    try:
        query_vector = await get_embedding(query_text)
    except Exception as e:
        logger.warning("[QA] Embedding 失败: %s", e)
        return []
    body = {
        "size": top_k,
        "knn": {
            "field": "embedding",
            "query_vector": query_vector,
            "k": top_k,
            "num_candidates": num_candidates,
        },
        "_source": [
            "chunk_id",
            "text",
            "book_title",
            "author",
            "source_zh",
            "message_key",
            "message_number",
            "message_title",
            "section_title",
            "paragraph_type",
            "tokens",
            "en",
            "source_en",
        ],
    }
    try:
        resp = await asyncio.to_thread(es.search, index=index, body=body)
    except Exception as e:
        logger.warning("[QA] kNN 检索失败: %s", e)
        return []
    out = []
    for hit in (resp.get("hits") or {}).get("hits") or []:
        src = (hit.get("_source") or {}).copy()
        src["score"] = float(hit.get("_score") or 0.0)
        src["source"] = "dense"
        src["_index"] = hit.get("_index") or ""
        src.setdefault("chunk_id", hit.get("_id", ""))
        out.append(src)
    return out


async def phrase_search(
    es: Any,
    phrase: str,
    index: str,
    top_k: int = 10,
) -> list[dict[str, Any]]:
    """
    短语原文匹配（match_phrase，字词须连续出现）。用于问题里明说的词、职事惯用说法的字面命中。
    失败时返回空列表，不抛异常。
    """
    phrase = (phrase or "").strip()
    if top_k <= 0 or not phrase:
        return []
    body = {
        "query": {"match_phrase": {"text": {"query": phrase}}},
        "size": top_k,
        "_source": [
            "chunk_id",
            "text",
            "book_title",
            "author",
            "source_zh",
            "message_key",
            "message_number",
            "message_title",
            "section_title",
            "paragraph_type",
            "tokens",
            "en",
            "source_en",
        ],
    }
    try:
        resp = await asyncio.to_thread(es.search, index=index, body=body)
    except Exception as e:
        logger.warning("[QA] 短语检索失败 phrase=%s: %s", phrase, e)
        return []
    out = []
    for hit in (resp.get("hits") or {}).get("hits") or []:
        src = (hit.get("_source") or {}).copy()
        src["score"] = hit.get("_score") or 0.0
        src["source"] = "phrase"
        src["_index"] = hit.get("_index") or ""
        src.setdefault("chunk_id", hit.get("_id", ""))
        out.append(src)
    return out


_SOURCE_FIELDS = [
    "chunk_id", "text", "book_title", "author", "source_zh", "message_key", "message_number",
    "message_title", "section_title", "paragraph_type", "tokens", "en", "source_en",
]


def _hits_to_docs(resp: dict, source: str) -> list[dict[str, Any]]:
    out = []
    for hit in (resp.get("hits") or {}).get("hits") or []:
        src = (hit.get("_source") or {}).copy()
        src["score"] = float(hit.get("_score") or 0.0)
        src["source"] = source
        src["_index"] = hit.get("_index") or ""
        src.setdefault("chunk_id", hit.get("_id", ""))
        out.append(src)
    return out


def _wildcard_escape(s: str) -> str:
    return "".join("\\" + ch if ch in "*?\\" else ch for ch in s)


async def title_search(
    es: Any,
    term: str,
    index: str,
    top_k: int = 40,
) -> list[dict[str, Any]]:
    """
    篇题 / 小节标题包含某词（message_title、section_title 为 keyword 字段，用 *词* 通配）。
    返回命中的段落（同一篇可能多段），每段带 title_hit = "message" | "section"。失败返回空列表。
    """
    term = (term or "").strip()
    if top_k <= 0 or len(term) < 2:
        return []
    pat = f"*{_wildcard_escape(term)}*"
    body = {
        "query": {"bool": {"should": [
            {"wildcard": {"message_title": {"value": pat, "boost": 2.0}}},
            {"wildcard": {"section_title": {"value": pat}}},
        ], "minimum_should_match": 1}},
        "size": top_k,
        "_source": _SOURCE_FIELDS,
    }
    try:
        resp = await asyncio.to_thread(es.search, index=index, body=body)
    except Exception as e:
        logger.warning("[QA] 标题检索失败 term=%s: %s", term, e)
        return []
    out = _hits_to_docs(resp, "title")
    for d in out:
        d["title_hit"] = "message" if term in str(d.get("message_title") or "") else "section"
    return out


async def fetch_message_chunks(
    es: Any,
    message_keys: list[str],
    index: str,
    size: int = 3000,
) -> list[dict[str, Any]]:
    """取若干篇（message_key）的全部段落，不排序（调用方按 chunk_id 排阅读顺序）。失败返回空列表。"""
    keys = [k for k in dict.fromkeys(message_keys or []) if k]
    if not keys:
        return []
    body = {
        "query": {"terms": {"message_key": keys}},
        "size": size,
        "_source": _SOURCE_FIELDS,
    }
    try:
        resp = await asyncio.to_thread(es.search, index=index, body=body)
    except Exception as e:
        logger.warning("[QA] 取整篇段落失败 keys=%s: %s", keys[:3], e)
        return []
    return _hits_to_docs(resp, "message")


async def rrf_merge(
    bm25_results: list[dict],
    dense_results: list[dict],
    k: int = 60,
    bm25_weight: float = 1.0,
    dense_weight: float = 1.0,
) -> list[dict[str, Any]]:
    """
    RRF 融合路1与路2。
    """
    rrf_scores = {}
    doc_map = {}
    bm25_ids: set[str] = set()
    dense_ids: set[str] = set()
    for rank, doc in enumerate(bm25_results, 1):
        cid = doc.get("chunk_id") or doc.get("_id") or ""
        if not cid:
            continue
        rrf_scores[cid] = rrf_scores.get(cid, 0) + bm25_weight / (k + rank)
        doc_map[cid] = dict(doc)
        bm25_ids.add(cid)
    for rank, doc in enumerate(dense_results, 1):
        cid = doc.get("chunk_id") or doc.get("_id") or ""
        if not cid:
            continue
        rrf_scores[cid] = rrf_scores.get(cid, 0) + dense_weight / (k + rank)
        if cid not in doc_map:
            doc_map[cid] = dict(doc)
        dense_ids.add(cid)
    sorted_ids = sorted(rrf_scores.keys(), key=lambda x: rrf_scores[x], reverse=True)
    out = []
    for cid in sorted_ids:
        d = doc_map[cid]
        d["score"] = rrf_scores[cid]
        d["source"] = "rrf"
        routes: list[str] = []
        if cid in bm25_ids:
            routes.append("bm25")
        if cid in dense_ids:
            routes.append("dense")
        d["source_routes"] = routes
        out.append(d)
    return out


async def rerank(
    results: list[dict],
    query: str,
    top_n: int = 20,
) -> list[dict[str, Any]]:
    """
    使用 back_shared.reranker_service 精排，取 Top-N。
    失败时降级为按原 RRF 顺序截断。
    ⚠️ 注意：此函数与 reranker_service.rerank 同名但签名不同。
       调用方必须使用模块限定调用：import back_shared.retrieval as retrieval; retrieval.rerank(...)
       禁止：from back_shared.retrieval import rerank
    """
    if not results:
        return []
    texts = [d.get("text") or "" for d in results]
    try:
        indices, degraded = await reranker_service.rerank(query, texts, top_n=top_n)
        if degraded:
            logger.info("[QA] Reranker degraded=True（原序或解析失败）")
    except Exception as e:
        logger.warning("[QA] Reranker 调用异常，降级为 RRF 排序: %s", e)
        out = results[:top_n]
        for d in out:
            d["source"] = "reranked"
        return out
    out = []
    for i in indices:
        if i < len(results):
            d = dict(results[i])
            d["source"] = "reranked"
            out.append(d)
    return out
