"""Local Ollama coach. Conversations are saved separately from confirmed plans."""
import argparse
import json
from datetime import datetime
from pathlib import Path
import urllib.request
import urllib.error

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'training-data'

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--model', default='gemma3:4b')
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    with urllib.request.urlopen('http://127.0.0.1:11434/api/tags', timeout=10) as response:
        models = [item['name'] for item in json.load(response)['models']]
    if args.model not in models:
        raise SystemExit(f'Model unavailable: {args.model}. Installed: {models}')
    if args.check:
        print(f'Ollama OK / {args.model}')
        return
    context = (ROOT / 'COACHING_METHOD.md').read_text(encoding='utf-8-sig')
    context += '\n每轮仅询问一至两个影响建档的问题。先确认目标、可跑日期、近期负荷与恢复。课表须用 WORKOUT/2，确认后才可发布。'
    profile = DATA / '跑步训练档案.md'
    if profile.exists():
        context += '\n个人档案\n' + profile.read_text(encoding='utf-8-sig')[:6000]
    snapshot = DATA / 'analysis.json'
    if snapshot.exists():
        source = json.loads(snapshot.read_text(encoding='utf-8-sig'))
        compact = {k: source.get(k) for k in ['period', 'coverage', 'weeks', 'races']}
        fields = ['activity_id', 'start_local', 'distance_m', 'duration_s', 'avg_hr_bpm', 'avg_pace_s_per_km', 'fit_status']
        compact['runs'] = [{k: run.get(k) for k in fields} for run in source.get('runs', [])][-15:]
        context += '\n本地训练摘要（未包含完整分圈、课程库与全部历史，勿声称已读取）\n' + json.dumps(compact, ensure_ascii=False, separators=(',', ':'))
    messages = [{'role': 'system', 'content': context + '\n使用简体中文。未知资料保持待确认。你只能提供建议，无法操作文件，不能宣称已保存档案或发布课表。每轮询问一至两个问题。'}]
    folder = DATA / 'ollama-chats'
    folder.mkdir(parents=True, exist_ok=True)
    log = folder / (datetime.now().strftime('%Y%m%d-%H%M%S-%f') + '.json')
    print('本地跑步教练已启动。输入 /exit 结束。对话自动保存，课表需另行确认与发布。')
    transcript = []
    while True:
        question = input('\n你 > ').strip()
        if question == '/exit':
            break
        if not question:
            continue
        if len(messages) > 5:
            messages = [messages[0]] + messages[-4:]
            print('较早对话已移出模型上下文，完整记录仍保留。')
        messages.append({'role': 'user', 'content': question})
        payload = json.dumps({'model': args.model, 'messages': messages, 'stream': True, 'options': {'num_ctx': 32768, 'temperature': 0.3}}).encode()
        request = urllib.request.Request('http://127.0.0.1:11434/api/chat', data=payload, headers={'Content-Type': 'application/json'})
        answer = ''
        try:
            print('\n教练 > ', end='', flush=True)
            with urllib.request.urlopen(request, timeout=600) as response:
                for line in response:
                    part = json.loads(line)
                    if part.get('error'):
                        raise RuntimeError(part['error'])
                    token = part.get('message', {}).get('content', '')
                    print(token, end='', flush=True)
                    answer += token
            print()
        except urllib.error.HTTPError as exc:
            print(f'\nOllama HTTP {exc.code}: {exc.read().decode(errors="replace")}')
            messages.pop()
            continue
        except (OSError, RuntimeError) as exc:
            print(f'\n连线失败，可重试。{exc}')
            messages.pop()
            continue
        messages.append({'role': 'assistant', 'content': answer})
        transcript.extend([{'role': 'user', 'content': question}, {'role': 'assistant', 'content': answer}])
        log.write_text(json.dumps(transcript, ensure_ascii=False, indent=2), encoding='utf-8')
        print(f'\n对话已保存至 {log}')

if __name__ == '__main__':
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print('\n已结束。')
