"""Read-only factual tools and bounded Ollama tool-selection agent."""
import argparse
import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from coach.dates import date_ranges
from coach.model import model
from coach.planner import build_tool_plan
from coach.reader import Reader, display, positive
from coach.registry import build_registry
from coach.state import new_turn
from coach.workflow import build_nodes

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--data-dir',type=Path,default=ROOT/'training-data')
    p.add_argument('--tool',choices=['activities','statistics','status','profile'])
    p.add_argument('--start');p.add_argument('--end');p.add_argument('--limit',type=int,default=5)
    args=p.parse_args();reader=Reader(args.data_dir)
    if args.tool:
        print(json.dumps(reader.query(args.tool,args.start,args.end,args.limit),ensure_ascii=False,indent=2));return
    print('只读教练 V2.0，不保存聊天、不修改训练资料。/exit 退出。模型解释需核对事实卡片。')
    try:
        from coach.graph import build_graph
    except ImportError:
        print('缺少 LangGraph 依赖，请安装 requirements-agent.txt 中的依赖后重试。')
        return
    history=[]
    registry=build_registry(reader.query)
    def on_facts(facts):
        print('程序核验事实（数字以此为准）\n'+json.dumps(facts,ensure_ascii=False,indent=2))
    nodes=build_nodes(model, registry, on_facts)
    graph=build_graph(nodes)
    while True:
        question=input('你 > ').strip()
        if question=='/exit':return
        if not question:continue
        today=date.today()
        state=new_turn(question, history, today.isoformat())
        result=graph.invoke(state)
        if result['status']=='ok':
            print('模型解释（未经事实验证） > '+result['answer'])
            history=(history+[question])[-2:]
        else:
            print('本次查询未完成，请重试或使用 --tool 命令。'+str(result.get('error') or ''))

if __name__=='__main__':
    try: main()
    except (KeyboardInterrupt,EOFError): print('已退出。')
