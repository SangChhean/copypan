# -*- coding: utf-8 -*-
"""只读探针：一般问答 MCP 化前的数据摸底（图谱关系、辩证资料、原文共现）。

用法（在 G:\\copypan 下）：
    qa4\\backend\\.venv\\Scripts\\python.exe qa4/backend/tools/probe_mcp_general.py
输出：qa4/backend/tools/outputs/probe_mcp_general_<时间>.md
只读，不写图谱、不写索引；不打印任何密钥。
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_BACKEND))
import os  # noqa: E402

if not os.environ.get("QA4_ENV_FILE") and (_BACKEND / ".env").is_file():
    os.environ["QA4_ENV_FILE"] = str(_BACKEND / ".env")  # 与 restart_qa4.bat 相同；只加载，不打印

from config import get_settings  # noqa: E402

# ---------- 要查的词 ----------
GROUPS = [
    ["生命", "构成", "基督的身体", "新耶路撒冷"],
    ["神的经纶", "基督的身体"],
    ["神人调和", "混合"],
    ["人成为神", "神格"],
]
FUZZY = ["构成", "身体", "混合", "神格", "擘饼", "离婚", "主的桌子"]
CLASS_RELS = ["BELONGS_TO_TRUNK", "OF_BRANCH_DIRECTLY", "OF_BRANCH_INDIRECTLY", "GRAFTING", "SUPPORTED_BY"]

# ---------- 原文共现（同一段里同时出现） ----------
COOCCUR = [
    ["擘饼"], ["主的桌子"], ["离婚"], ["擘饼", "离婚"], ["主的桌子", "离婚"], ["再婚"], ["擘饼", "再婚"],
    ["生命", "构成"], ["生命", "新耶路撒冷"], ["构成", "基督的身体"], ["基督的身体", "新耶路撒冷"],
    ["神的经纶", "基督的身体"], ["神人调和", "混合"],
]
TEXT_INDICES = ["text_cwwl", "text_cwwn", "text_life", "text_others", "outline_feasts", "outline_12490", "map_note"]

out: list[str] = []


def p(s: str = "") -> None:
    out.append(s)
    print(s)


def neo_part(s) -> None:
    from neo4j import GraphDatabase, READ_ACCESS

    drv = GraphDatabase.driver(s.neo4j_uri, auth=(s.neo4j_user, s.neo4j_secret))
    with drv.session(default_access_mode=READ_ACCESS) as ss:
        def q(cy, **params):
            """每条查询单独捕获错误，出错只记一行，继续往下。"""
            try:
                return [dict(r) for r in ss.run(cy, parameters=params)]
            except Exception as e:
                p(f"  （查询出错：{type(e).__name__}: {str(e)[:160]}｜参数={params}）")
                return []
        p("## 一、图谱")
        p("### 1. 关系类型与数量")
        for r in q("MATCH ()-[r]->() RETURN type(r) AS t, count(*) AS c ORDER BY c DESC"):
            p(f"- {r['t']}: {r['c']}")

        p("\n### 2. 词名是否存在（精确），以及包含该字的词（前 15 个）")
        for w in sorted({w for g in GROUPS for w in g} | set(FUZZY)):
            ex = (q("MATCH (n:Truth_Point) WHERE n.name = $word RETURN count(n) AS c", word=w) or [{"c": 0}])[0]["c"]
            like = [r["n"] for r in q(
                "MATCH (n:Truth_Point) WHERE n.name CONTAINS $word RETURN n.name AS n ORDER BY size(n.name) LIMIT 15", word=w)]
            p(f"- 「{w}」精确={'有' if ex else '无'}；包含：{'、'.join(like) or '（无）'}")

        p("\n### 3. 词组内两两之间：直接关系、最短路径（只走 29 种语义关系，最多 3 步）")
        for g in GROUPS:
            p(f"\n**{' / '.join(g)}**")
            for i in range(len(g)):
                for j in range(i + 1, len(g)):
                    a, b = g[i], g[j]
                    direct = [f"{r['a']} -{r['t']}-> {r['b']}" for r in q(
                        "MATCH (x:Truth_Point)-[r]-(y:Truth_Point) WHERE x.name = $na AND y.name = $nb "
                        "AND NOT type(r) IN $cls RETURN startNode(r).name AS a, type(r) AS t, endNode(r).name AS b",
                        na=a, nb=b, cls=CLASS_RELS)]
                    rows = q(
                        "MATCH (x:Truth_Point) WHERE x.name = $na MATCH (y:Truth_Point) WHERE y.name = $nb "
                        "MATCH pth = shortestPath((x)-[*..3]-(y)) "
                        "WHERE all(r IN relationships(pth) WHERE NOT type(r) IN $cls) "
                        "RETURN [n IN nodes(pth) | n.name] AS ns, [r IN relationships(pth) | type(r)] AS rs",
                        na=a, nb=b, cls=CLASS_RELS)
                    path = rows[0] if rows else None
                    ptxt = "（无）"
                    if path:
                        ns, rs = path["ns"], path["rs"]
                        ptxt = ns[0] + "".join(f" -{rs[k]}- {ns[k + 1]}" for k in range(len(rs)))
                    p(f"- {a} ↔ {b}：直接={'；'.join(direct) or '无'}；最短路径={ptxt}")

        p("\n### 4. 每个词的主干、枝子、语义关系数、标注")
        for w in sorted({w for g in GROUPS for w in g}):
            rr = q(
                "MATCH (n:Truth_Point) WHERE n.name = $word "
                "OPTIONAL MATCH (n)-[:BELONGS_TO_TRUNK]->(t:Trunk) "
                "OPTIONAL MATCH (n)-[:OF_BRANCH_DIRECTLY]->(b:Branch) "
                "RETURN n.intrinsic_significance AS lv, collect(DISTINCT t.name) AS t, collect(DISTINCT b.name) AS b, "
                "COUNT { (n)-[x]-(:Truth_Point) WHERE NOT type(x) IN $cls } AS deg, "
                "n.devine_argument IS NOT NULL AS dv, n.mutuality IS NOT NULL AS mu, n.high_peak_content IS NOT NULL AS hp",
                word=w, cls=CLASS_RELS)
            r = rr[0] if rr else None
            if r:
                p(f"- {w}：{r['lv']}；主干={'、'.join(r['t'])}；枝子={'、'.join(r['b'])}；语义关系 {r['deg']} 条；"
                  f"辩证={'有' if r['dv'] else '无'}；互相性={'有' if r['mu'] else '无'}；高峰={'有' if r['hp'] else '无'}")
            else:
                p(f"- {w}：不是图谱词条")

        p("\n### 5. 辩证资料（devine_argument）：形态与样例")
        rows = q("MATCH (n:Truth_Point) WHERE n.devine_argument IS NOT NULL RETURN n.name AS n, n.devine_argument AS d")
        distinct: dict[str, dict] = {}
        for r in rows:
            d = r["d"]
            obj = d
            if isinstance(d, str):
                try:
                    obj = json.loads(d)
                except Exception:
                    obj = {"_plain": d}
            if isinstance(obj, dict) and isinstance(obj.get("content_1"), list) and obj["content_1"]:
                obj = obj["content_1"][0]
            key = json.dumps(obj, ensure_ascii=False, sort_keys=True)
            distinct.setdefault(key, {"obj": obj, "terms": []})["terms"].append(r["n"])
        p(f"- 有辩证资料的词：{len(rows)}；不同的篇：{len(distinct)}")
        keys = set()
        for v in distinct.values():
            if isinstance(v["obj"], dict):
                keys |= set(v["obj"].keys())
        p(f"- 字段：{sorted(keys)}")
        for i, v in enumerate(list(distinct.values())[:4], 1):
            o = v["obj"]
            p(f"\n样例 {i}（挂在：{'、'.join(v['terms'])}）")
            if isinstance(o, dict):
                for k in ("title", "description"):
                    if o.get(k):
                        p(f"- {k}：{str(o[k])[:300]}")
                if o.get("outline"):
                    p(f"- outline 字数：{len(str(o['outline']))}；开头：{str(o['outline'])[:150]}")
        lens = [len(str(v["obj"].get("description") or "")) for v in distinct.values() if isinstance(v["obj"], dict)]
        if lens:
            lens.sort()
            p(f"\n- description 字数：最短 {lens[0]}，中位 {lens[len(lens)//2]}，最长 {lens[-1]}；空的 {sum(1 for x in lens if x == 0)} 篇")

        p("\n### 6. 互相性（mutuality）样例")
        for r in q("MATCH (n:Truth_Point) WHERE n.mutuality IS NOT NULL RETURN n.name AS n, n.mutuality AS m LIMIT 2"):
            p(f"- {r['n']}：{str(r['m'])[:300]}")
    drv.close()


def es_part(s) -> None:
    from elasticsearch import Elasticsearch

    cfg = json.loads((_BACKEND / "config" / "retrieval.json").read_text(encoding="utf-8"))
    imap = json.loads((_BACKEND / "config" / "index_map.json").read_text(encoding="utf-8"))["indices"]
    kw = {"hosts": [s.es_url], "verify_certs": s.es_verify}
    if s.es_user or s.es_secret:
        kw["basic_auth"] = (s.es_user, s.es_secret)
    es = Elasticsearch(**kw)
    p("\n## 二、原文共现（同一段里同时出现这些词的段数）")
    head = "| 词 | " + " | ".join(TEXT_INDICES) + " | 合计 |"
    p(head)
    p("|" + "---|" * (len(TEXT_INDICES) + 2))
    for words in COOCCUR:
        row, tot = [], 0
        for lg in TEXT_INDICES:
            tf = cfg["indices"].get(lg, {}).get("text_field", "text")
            body = {"query": {"bool": {"must": [{"match_phrase": {tf: w}} for w in words]}}}
            try:
                c = es.count(index=imap[lg]["index"], body=body)["count"]
            except Exception as e:
                c = f"错:{type(e).__name__}"
            row.append(str(c))
            tot += c if isinstance(c, int) else 0
        p(f"| {'＋'.join(words)} | " + " | ".join(row) + f" | {tot} |")
    p("\n### 「擘饼＋离婚」「主的桌子＋离婚」样例段（各取 3 段出处）")
    for words in (["擘饼", "离婚"], ["主的桌子", "离婚"], ["擘饼", "再婚"]):
        p(f"\n**{'＋'.join(words)}**")
        for lg in ("text_cwwl", "text_cwwn", "text_life", "text_others"):
            tf = cfg["indices"][lg].get("text_field", "text")
            body = {"size": 3, "_source": ["source_zh", "book_title", "message_title", tf],
                    "query": {"bool": {"must": [{"match_phrase": {tf: w}} for w in words]}}}
            try:
                hits = es.search(index=imap[lg]["index"], body=body)["hits"]["hits"]
            except Exception as e:
                p(f"- {lg}：错 {type(e).__name__}")
                continue
            for h in hits:
                src = h["_source"]
                t = str(src.get(tf) or "")
                pos = min([t.find(w) for w in words if t.find(w) >= 0] or [0])
                p(f"- {lg}｜{src.get('source_zh') or src.get('book_title')}｜…{t[max(0, pos-40):pos+80]}…")


def main() -> None:
    s = get_settings()
    p(f"# 一般问答 MCP 化：数据摸底（{time.strftime('%Y-%m-%d %H:%M')}）\n")
    parts = [("图谱", neo_part)] if "--graph-only" in sys.argv else [("图谱", neo_part), ("检索库", es_part)]
    for name, fn in parts:
        try:
            fn(s)
        except Exception as e:
            p(f"\n**{name}部分出错：{type(e).__name__}: {str(e)[:200]}**")
    od = _BACKEND / "tools" / "outputs"
    od.mkdir(exist_ok=True)
    f = od / f"probe_mcp_general_{time.strftime('%Y%m%d_%H%M')}.md"
    f.write_text("\n".join(out), encoding="utf-8")
    print(f"\n已写入：{f}")


if __name__ == "__main__":
    main()
