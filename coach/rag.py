from typing import Protocol

from .planner import validate_query, validate_top_k

_DOCUMENT_KEYS = {'source_id', 'title', 'text'}

class Retriever(Protocol):
    def search(self, query: str, top_k: int) -> list[dict]: ...

class RetrieverUnavailable(ValueError):
    ...

class UnavailableRetriever:
    def search(self, query: str, top_k: int) -> list[dict]:
        raise RetrieverUnavailable('RunWise RAG 尚未接入')

def _rag_fact(query, top_k, status, documents):
    return {
        'tool': 'rag_search',
        'status': status,
        'source': 'RunWise RAG',
        'query': query,
        'top_k': top_k,
        'documents': documents,
    }

def _unavailable(query, top_k, reason, message):
    fact = _rag_fact(query, top_k, 'unavailable', [])
    fact['reason'] = reason
    fact['message'] = message
    return fact

def _validate_documents(results, top_k):
    if not isinstance(results, list):
        raise ValueError('检索结果不是列表')
    if len(results) > top_k:
        raise ValueError('检索结果超过 top_k')
    seen = set()
    documents = []
    for item in results:
        if not isinstance(item, dict) or set(item) != _DOCUMENT_KEYS:
            raise ValueError('检索文档字段不合法')
        for key in _DOCUMENT_KEYS:
            if not isinstance(item[key], str):
                raise ValueError('检索文档字段类型不合法')
        source_id = item['source_id'].strip()
        title = item['title'].strip()
        text = item['text'].strip()
        if not source_id or not title or not text:
            raise ValueError('检索文档字段为空')
        if len(source_id) > 200 or len(title) > 200 or len(text) > 2000:
            raise ValueError('检索文档超出长度限制')
        if source_id in seen:
            raise ValueError('检索文档 source_id 重复')
        seen.add(source_id)
        documents.append({'source_id': item['source_id'], 'title': item['title'], 'text': item['text']})
    return documents

def rag_search(query: str, top_k: int = 3, *, retriever: Retriever) -> dict:
    query = validate_query(query)
    top_k = validate_top_k(top_k)
    try:
        results = retriever.search(query, top_k)
    except RetrieverUnavailable:
        return _unavailable(query, top_k, 'not_configured', 'RunWise RAG 尚未接入')
    except OSError:
        return _unavailable(query, top_k, 'retriever_error', '知识检索服务暂时不可用。')
    try:
        documents = _validate_documents(results, top_k)
    except ValueError:
        return _unavailable(query, top_k, 'invalid_response', '知识检索返回了无效结果。')
    if not documents:
        return _rag_fact(query, top_k, 'no_results', [])
    return _rag_fact(query, top_k, 'ok', documents)
