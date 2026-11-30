"""명시적으로 선택한 loopback 모델의 텍스트/JSON 전송만 변환합니다."""

from types import SimpleNamespace
from urllib.parse import urlsplit

from httpx import Client
from openai import OpenAI


class LocalModelContractError(ValueError):
    """지원하지 않는 계약을 조용히 제거하거나 다른 endpoint로 재시도하지 않습니다."""


def create_local_chat_response(client, **request):
    url = urlsplit(str(client.base_url))
    if (url.scheme != 'http' or url.hostname not in {'127.0.0.1', '::1'}
            or url.username or url.password or url.query or url.fragment
            or url.path.rstrip('/') != '/v1'):
        raise LocalModelContractError('local_model_loopback_required')
    allowed = {'model', 'input', 'text', 'max_output_tokens', 'store'}
    if set(request) - allowed or request.get('store', False) is not False:
        raise LocalModelContractError('local_model_unsupported_request')
    messages = request['input']
    if isinstance(messages, str):
        messages = [{'role': 'user', 'content': messages}]
    if (not isinstance(messages, list) or not messages
            or any(not isinstance(item, dict) or set(item) != {'role', 'content'}
                   or item['role'] not in {'system', 'user', 'assistant'}
                   or not isinstance(item['content'], str) for item in messages)):
        raise LocalModelContractError('local_model_text_messages_required')
    body = {'model': request['model'], 'messages': messages,
            'max_tokens': request['max_output_tokens']}
    if 'store' in request:
        body['store'] = False
    if 'text' in request:
        text = request['text']
        spec = text.get('format') if isinstance(text, dict) else None
        if (not isinstance(text, dict) or set(text) != {'format'} or not isinstance(spec, dict)
                or spec.get('type') != 'json_schema' or spec.get('strict') is not True
                or set(spec) - {'type', 'name', 'description', 'schema', 'strict'}
                or not isinstance(spec.get('name'), str) or not isinstance(spec.get('schema'), dict)):
            raise LocalModelContractError('local_model_strict_schema_required')
        body['response_format'] = {'type': 'json_schema',
            'json_schema': {key: value for key, value in spec.items() if key != 'type'}}
    # 기존 계정 키/조직/헤더는 로컬 모델에 전달하지 않습니다. 이 경로는 무인증 로컬 전용입니다.
    with Client(trust_env=False, follow_redirects=False, timeout=60.0) as http:
        local = OpenAI(base_url=str(client.base_url), api_key='noie-local-only', organization='', project='',
            http_client=http, max_retries=0, timeout=60.0)
        result = local.chat.completions.create(**body)
    if len(result.choices) != 1:
        raise LocalModelContractError('local_model_single_choice_required')
    choice = result.choices[0]
    if (choice.finish_reason not in {'stop', 'length'} or choice.message.role != 'assistant' or choice.message.refusal
            or choice.message.tool_calls or not isinstance(choice.message.content, str)):
        raise LocalModelContractError('local_model_text_result_required')
    usage = result.usage
    return SimpleNamespace(output_text=choice.message.content,
        status='completed' if choice.finish_reason == 'stop' else 'incomplete', error=None,
        model=result.model, usage=None if usage is None else SimpleNamespace(
            input_tokens=usage.prompt_tokens, output_tokens=usage.completion_tokens,
            total_tokens=usage.total_tokens))
