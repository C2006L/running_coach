import json
import urllib.request

def model(messages, structured=False):
    body={'model':'gemma3:4b','messages':messages,'stream':False,'options':{'num_ctx':8192,'num_predict':700,'temperature':0}}
    if structured: body['format']='json'
    req=urllib.request.Request('http://127.0.0.1:11434/api/chat', data=json.dumps(body).encode(),headers={'Content-Type':'application/json'})
    with urllib.request.urlopen(req,timeout=600) as response:
        output=json.load(response)
    if output.get('done') is not True or output.get('done_reason')=='length':
        raise ValueError('模型未完整结束，本次结果不可用')
    return output['message']['content']
