import json
import re
from search.get_search_index import get_info, parse_args
from es_config import es
from search.clear_data import clear_data, _get_total


def get_page(page, pageSize):
    return (int(page) - 1) * int(pageSize)


# ---------- 年代排序 ----------
# 先按相关性取前 SORT_WINDOW 条，再按年代重排后分页；窗口之外的结果不参与年代排序
SORT_WINDOW = 1000
_YEAR_ID = re.compile(r"^(?:cwwl|feasts)_((?:19|20)\d{2})(?=[-#_]|$)")


def _sort_rank(doc_id):
    """0=倪柝声文集（无年份，按辑、册），1=李常受文集/节期纲目（id 里带年份），2=其余没有年代的。"""
    if doc_id.startswith("cwwn"):
        return 0
    if _YEAR_ID.match(doc_id):
        return 1
    return 2


def _sort_nums(doc_id):
    body = doc_id.split("_", 1)[1] if "_" in doc_id else ""
    return [int(x) for x in re.findall(r"\d+", body)]


def sort_hits_by_year(hits, desc=False):
    """年代排序只对倪柝声文集、李常受文集、节期纲目有效，其余文集排在最后并保持相关性顺序。
    由早到晚：倪文集（辑、册）→ 李文集/节期（年、册、篇…）→ 其余；
    由晚到早：李文集/节期（倒序）→ 倪文集（倒序）→ 其余。"""
    groups = {0: [], 1: [], 2: []}
    for h in hits:
        groups[_sort_rank(h["_id"])].append(h)

    def key(h):
        return _sort_nums(h["_id"])

    g0 = sorted(groups[0], key=key, reverse=desc)
    g1 = sorted(groups[1], key=key, reverse=desc)
    return (g1 + g0 if desc else g0 + g1) + groups[2]


def _search_by_year(index, setting, field, page, pageSize, desc):
    query = setting["query"]
    probe = {"size": SORT_WINDOW, "from": 0, "_source": False, "query": query}
    res0 = es.search(index=index, body=probe, ignore_unavailable=True)
    total = _get_total(res0.get("hits", {}).get("total", 0))
    ordered = sort_hits_by_year(res0.get("hits", {}).get("hits", []), desc)
    start = get_page(page, pageSize)
    chunk = ordered[start : start + int(pageSize)]
    if not chunk:
        return {"total": total, "msg": []}
    ids = [h["_id"] for h in chunk]
    # 只取本页文档，沿用原查询条件做高亮
    page_query = {
        "bool": {
            "filter": [{"ids": {"values": ids}}],
            "should": query["bool"]["should"],
            "minimum_should_match": 0,
        }
    }
    page_body = {
        "size": len(ids),
        "query": page_query,
        "highlight": setting["highlight"],
    }
    res1 = es.search(index=index, body=page_body, ignore_unavailable=True)
    got = {(h["_index"], h["_id"]): h for h in res1.get("hits", {}).get("hits", [])}
    page_hits = [got[(h["_index"], h["_id"])] for h in chunk if (h["_index"], h["_id"]) in got]
    return clear_data({"hits": {"hits": page_hits, "total": total}}, field)


def search(input: str, args: str, sort: str = "r"):
    print("[search] ========== START ==========")
    print("[search] 收到参数: input=%r, args=%r" % (input, args))
    print("[search] args 原始值: %r" % (args,))

    try:
        parsed = parse_args(args)
        print("[search] args 解析后: cat1=%r, cat2=%r, cat3=%r, page=%s, pageSize=%s" % parsed)

        index, matchs, field, page, pageSize = get_info(args, input)
        print("[search] 查询索引列表: %s" % (index,))

        if not index:
            out = {"total": 0, "msg": []}
            print("[search] 索引为空，返回: %s" % (out,))
            print("[search] ========== END ==========")
            return out

        setting = {
            "size": pageSize,
            "from": get_page(page, pageSize),
            "query": {
                "bool": {
                    "should": matchs,
                    "minimum_should_match": 1,
                }
            },
            "highlight": {
                "number_of_fragments": 0,
                "fields": {"zh": {}, "text": {}, "en": {}, "title": {}},
            },
        }

        print("[search] 完整 ES 查询 JSON:")
        print(json.dumps(setting, ensure_ascii=False, indent=2))

        if sort in ("ya", "yd"):
            data = _search_by_year(index, setting, field, page, pageSize, sort == "yd")
            print("[search] 年代排序(%s): total=%s, msg 条数=%d" % (sort, data.get("total"), len(data.get("msg", []))))
            print("[search] ========== END ==========")
            return data

        # 忽略不可用（红）索引，只从可用索引返回结果
        res = es.search(index=index, body=setting, ignore_unavailable=True)
        print("[search] ES 原始返回: hits.total=%s, hits 条数=%d" % (
            res.get("hits", {}).get("total"),
            len(res.get("hits", {}).get("hits", [])),
        ))

        data = clear_data(res, field)
        # 保证 msg 为列表
        if data.get("msg") is None:
            data["msg"] = []
        print("[search] 最终返回给前端: total=%s, msg 条数=%d" % (
            data.get("total"),
            len(data.get("msg", [])),
        ))
        print("[search] ========== END ==========")
        return data

    except Exception as e:
        print("[search] 查询异常: %r" % (e,))
        out = {"total": 0, "msg": []}
        print("[search] 返回空结果: %s" % (out,))
        print("[search] ========== END ==========")
        return out
