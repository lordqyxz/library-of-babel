"""Explicit OpenAI model discovery and in-memory provider switching."""
import json
import os
import re
from http.client import HTTPSConnection

from .chat import _cloud_model, backends


MAX_RESPONSE = 2_000_000
_MODEL = re.compile(r'(?:gpt-[0-9][a-z0-9]*(?:[.-][a-z0-9]+)*|o[0-9][a-z0-9]*(?:[.-][a-z0-9]+)*)\Z')
_EXCLUDED = re.compile(r'(?:audio|realtime|image|vision|tts|transcrib|speech|embedding|moderation|whisper|search|deep-research)', re.I)


def _safe_model(value, key, other_keys=()):
    return (isinstance(value, str) and 1 <= len(value) <= 128 and bool(_MODEL.fullmatch(value))
            and not _EXCLUDED.search(value)
            and not any(secret and secret in value for secret in (key, *other_keys)))


def _secrets(providers):
    return {os.getenv(name, '') for name in ('OPENAI_API_KEY', 'DEEPSEEK_API_KEY', 'LOCAL_API_KEY')} | {
        backend._key for backend in providers.snapshot().values()
    }


def _selected(library, generator):
    if not isinstance(generator, str) or len(generator) > 200:
        raise ValueError('请选择已配置的 OpenAI 模型。')
    before = library.providers.snapshot().get('openai')
    _, local_models = library.client.models()
    selected = backends(library.client.port, local_models, library.providers).get(generator)
    after = library.providers.snapshot().get('openai')
    if before is not after or (after is not None and selected is not after):
        raise ValueError('模型配置已变化，请重新查询。')
    if (not selected or not selected.cloud or selected._provider != 'openai'
            or generator != 'OpenAI · ' + selected.model
            or not _safe_model(selected.model, selected._key, _secrets(library.providers))):
        raise ValueError('请选择已配置的 OpenAI 文本模型。')
    return selected, after


def list_models(library, data):
    if set(data) != {'generator'}:
        raise ValueError('请选择已配置的 OpenAI 模型。')
    generator = data['generator']
    selected, temporary = _selected(library, generator)
    secrets = _secrets(library.providers)
    if library.providers.snapshot().get('openai') is not temporary:
        raise ValueError('模型配置已变化，请重新查询。')
    connection = None
    try:
        connection = HTTPSConnection('api.openai.com', 443, timeout=15)
        connection.request('GET', '/v1/models', headers={'Authorization': 'Bearer ' + selected._key,
                                                          'Accept': 'application/json'})
        response = connection.getresponse()
        if response.status != 200:
            raise ValueError('无法获取 OpenAI 模型列表，请检查服务配置。')
        payload = response.read(MAX_RESPONSE + 1)
        if len(payload) > MAX_RESPONSE:
            raise ValueError('OpenAI 模型列表过长，请稍后重试。')
        value = json.loads(payload)
        if not isinstance(value, dict) or not isinstance(value.get('data'), list):
            raise ValueError('OpenAI 模型列表格式无效。')
        secrets.update(_secrets(library.providers))
        models = sorted({row['id'] for row in value['data']
                         if isinstance(row, dict) and _safe_model(row.get('id'), selected._key, secrets)})
    except ValueError:
        raise ValueError('无法获取 OpenAI 模型列表，请检查服务配置。') from None
    except Exception:
        raise ValueError('无法连接 OpenAI 模型服务，请检查服务配置。') from None
    finally:
        if connection:
            connection.close()
    # Discard a response made using a configuration that changed in flight.
    if (library.providers.snapshot().get('openai') is not temporary
            or _selected(library, generator)[0] != selected):
        raise ValueError('模型配置已变化，请重新查询。')
    return {'models': models, 'configured': selected.model, 'available': selected.model in models}


def switch_model(library, data):
    if set(data) != {'generator', 'model'}:
        raise ValueError('请选择已配置的 OpenAI 模型和新型号。')
    generator, model = data['generator'], data['model']
    selected, _ = _selected(library, generator)
    if not _safe_model(model, selected._key, _secrets(library.providers)):
        raise ValueError('请选择有效的 OpenAI 文本模型名称。')
    providers = library.providers
    with providers._lock:
        current = providers._models.get('openai')
        if current is not selected:
            raise ValueError('临时 OpenAI 配置不存在或已变化，请重新配置。')
        replacement = _cloud_model('openai', model, current._key)
        providers._models['openai'] = replacement
    return {'name': 'OpenAI · ' + model}
