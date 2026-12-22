# -*- coding: utf-8 -*-
"""只读：看各索引 book_title / message_title / source_zh 的实际存法。输出 tools/outputs/probe_books.md"""
import os, sys, json
from pathlib import Path
B = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(B))
if not os.environ.get("QA4_ENV_FILE") and (B/".env").is_file(): os.environ["QA4_ENV_FILE"]=str(B/".env")
from main import create_app
app = create_app(); deps = app.state.pipeline_deps
es = deps.retrieval.es
from retrieval.config import actual_index
out=[]
for lg in ["text_cwwl","text_cwwn","text_life","text_others","outline_feasts","map_note"]:
    idx=actual_index(lg)
    try:
        m=es.indices.get_mapping(index=idx)
        props=list(m.values())[0]["mappings"].get("properties",{})
        out.append(f"## {lg} ({idx})\nbook_title mapping: {json.dumps(props.get('book_title'),ensure_ascii=False)}\nmessage_title mapping: {json.dumps(props.get('message_title'),ensure_ascii=False)}")
    except Exception as e:
        out.append(f"## {lg} mapping err {e}")
    try:
        r=es.search(index=idx, body={"size":3,"query":{"match_all":{}},"_source":["book_title","message_title","source_zh","section_title"]})
        for h in r["hits"]["hits"]: out.append("- sample: "+json.dumps(h["_source"],ensure_ascii=False)[:300])
    except Exception as e: out.append(f"sample err {e}")
    for q in ["李常受文集一九八一年第二册","历史与启示","罗马书生命读经","神的经纶"]:
        try:
            r=es.search(index=idx, body={"size":2,"query":{"match_phrase":{"source_zh":q}},"_source":["book_title","message_title","source_zh"]})
            for h in r["hits"]["hits"]: out.append(f"- source_zh 含「{q}」: "+json.dumps(h["_source"],ensure_ascii=False)[:300])
        except Exception as e: pass
        for f in ["book_title","book_title.keyword"]:
            try:
                r=es.search(index=idx, body={"size":0,"query":{"term":{f:q}}})
                n=r["hits"]["total"]["value"]
                if n: out.append(f"- term {f}={q}: {n}")
            except Exception as e: out.append(f"- term {f} err {type(e).__name__}")
            try:
                r=es.search(index=idx, body={"size":0,"query":{"match_phrase":{f:q}}})
                n=r["hits"]["total"]["value"]
                if n: out.append(f"- match_phrase {f}={q}: {n}")
            except Exception: pass
(B/"tools"/"outputs"/"probe_books.md").write_text("\n".join(out),encoding="utf-8")
print("done")
