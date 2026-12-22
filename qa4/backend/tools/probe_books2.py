# -*- coding: utf-8 -*-
import os, sys, asyncio
from pathlib import Path
B = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(B))
if not os.environ.get("QA4_ENV_FILE") and (B/".env").is_file(): os.environ["QA4_ENV_FILE"]=str(B/".env")
from main import create_app
from mcp_tools.general import GeneralTools, Materials
app=create_app(); deps=app.state.pipeline_deps
out=[]
async def main():
    for bt,q in [("李常受文集一九八一年第二册","召会在台湾的开始"),("历史与启示","主在中国的行动"),("罗马书生命读经","罗马书的中心思想"),("列王记生命读经","所罗门建殿"),("1997年感恩节特会","基督生机的救恩"),("真理课程","但以理书的预言")]:
        g=GeneralTools(deps,Materials()); r=await g.search_ministry(q,book_title=bt,count=5)
        out.append(f"## {bt} / {q}\n{r[:600]}\n")
asyncio.run(main())
(B/"tools"/"outputs"/"probe_books2.md").write_text("\n".join(out),encoding="utf-8"); print("done")
