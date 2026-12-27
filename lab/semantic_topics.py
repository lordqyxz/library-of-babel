"""Explicit, ephemeral two-stage semantic review for a single topic."""
from collections import OrderedDict
from copy import deepcopy
import re
from secrets import token_urlsafe
from threading import Lock
from time import monotonic

from .active_review import _later, _snapshot
from .chat import ChatError, backends


TTL = 1800
MAX_TOKENS = 64


class SemanticTopics:
    def __init__(self, workspace):
        self.workspace = workspace
        self.lock = Lock()
        self.tokens = OrderedDict()

    def _backend(self, data):
        name = data.get('generator')
        if not isinstance(name, str) or not name.strip() or len(name) > 200:
            raise ValueError('请选择可用的生成模型。')
        _, models = self.workspace.library.client.models()
        available = backends(self.workspace.library.client.port, models, self.workspace.library.providers)
        backend = available.get(name)
        if not backend:
            raise ValueError('所选生成模型不可用，请刷新模型列表。')
        if backend.cloud and data.get('cloudConfirmed') is not True:
            raise ValueError('使用云端模型前请明确确认发送所选材料。')
        return name, backend

    @staticmethod
    def _identity(backend):
        return (backend.model, backend.cloud, backend._provider, backend._base)

    @staticmethod
    def _model_error(error):
        # Only expose fixed categories, never arbitrary exception text or requests.
        import re
        if isinstance(error, ChatError):
            match = re.fullmatch(r'生成模型请求失败（HTTP (\d{3})），请检查模型和服务配置。', str(error))
            if match:
                raise ValueError(f'生成模型请求失败（HTTP {match.group(1)}），请检查模型服务配置。') from None
            raise ValueError('生成模型调用失败，请检查模型服务配置。') from None
        if isinstance(error, ValueError):
            safe = str(error)
            if (re.fullmatch(r'模型服务请求失败（HTTP [1-5]\d\d），请检查服务配置。', safe)
                    or safe in {'模型服务响应超时，请稍后重试。', '无法连接模型服务，请检查服务配置。',
                                '模型服务请求失败，请检查服务配置。',
                                '模型服务调用失败，请检查服务配置后重试。'}):
                raise ValueError(safe) from None
            raise ValueError('模型返回格式或引用无效，请核对后重试。') from None
        raise ValueError('生成模型调用失败，请检查模型服务配置。') from None

    def _view(self, key, revision):
        with self.workspace.topics.guard(key, revision):
            view = self.workspace.topics.view(key, with_baselines=False)
        return view

    def _items(self, view, specs, maximum):
        if (not isinstance(specs, list) or not 1 <= len(specs) <= maximum
                or any(not isinstance(s, dict) or set(s) != {'id', 'revision'}
                       or not isinstance(s['id'], str) or type(s['revision']) is not int
                       or s['revision'] < 1 for s in specs)
                or len({s['id'] for s in specs}) != len(specs)):
            raise ValueError('请选择有效且不重复的资料及版本。')
        allowed = {row['item']['id'] for row in view['materials']}
        if any(s['id'] not in allowed for s in specs):
            raise ValueError('资料不属于当前专题，请刷新后重试。')
        items = [self.workspace.store.get(s['id']) for s in specs]
        if any(item['archived'] or item['revision'] != spec['revision']
               or (item['published'] and item['published'][:10] > view['topic']['asOf'])
               for item, spec in zip(items, specs)):
            raise ValueError('资料已更新、归档或日期无效，请刷新后重试。')
        return items

    @staticmethod
    def _evidence(rows, items, maximum, minimum=1):
        if not isinstance(rows, list) or not minimum <= len(rows) <= maximum:
            raise ValueError('模型返回的证据无效，请重试。')
        by_id = {item['id']: item for item in items}
        result = []
        for row in rows:
            if not isinstance(row, dict) or row.get('id') not in by_id:
                raise ValueError('模型返回的证据不在所选范围内。')
            item = by_id[row['id']]
            snap = _snapshot(item, row.get('page'), row.get('excerpt'))
            if not snap or type(row.get('revision')) is not int or row['revision'] != item['revision']:
                raise ValueError('模型返回的证据版本或原文无效。')
            result.append(snap)
        return result

    def _memory(self, view, spec):
        if (not isinstance(spec, dict) or set(spec) != {'id', 'revision'}
                or not isinstance(spec['id'], str) or type(spec['revision']) is not int
                or spec['revision'] < 1):
            raise ValueError('请选择有效的判断版本。')
        memories = self.workspace.memories.list(view['topic']['id'], view['materials'],
                                               view['topic']['asOf'], compute_pending=False)
        memory = next((m for m in memories if m['id'] == spec['id']), None)
        if not memory or memory['revision'] != spec['revision'] or not memory['history']:
            raise ValueError('判断已更新，请刷新后重试。')
        entry = memory['history'][0]
        evidence = entry['evidence']
        if not 1 <= len(evidence) <= 3:
            raise ValueError('当前判断须有 1 至 3 份有效依据。')
        items = self._items(view, [{'id': e['id'], 'revision': e['revision']} for e in evidence], 3)
        return {'statement': entry['statement'], 'evidence': self._evidence(evidence, items, 3),
                'memoryId': memory['id'], 'memoryRevision': memory['revision']}

    def _validate_prior(self, view, prior):
        if 'memoryId' in prior:
            current = self._memory(view, {'id': prior['memoryId'], 'revision': prior['memoryRevision']})
            if current != prior:
                raise ValueError('判断或依据已更新，请重新选择。')
        else:
            specs = list({e['id']: {'id': e['id'], 'revision': e['revision']}
                          for e in prior['evidence']}.values())
            items = self._items(view, specs, 3)
            if self._evidence(prior['evidence'], items, 3) != prior['evidence']:
                raise ValueError('依据已更新，请重新选择。')

    def _put(self, value):
        with self.lock:
            now = monotonic()
            self._prune(now)
            token = token_urlsafe(32)
            self.tokens[token] = (now, deepcopy(value))
            while len(self.tokens) > MAX_TOKENS:
                self.tokens.popitem(last=False)
            return token

    def _prune(self, now):
        for token, (created, _) in list(self.tokens.items()):
            if now - created >= TTL:
                del self.tokens[token]

    def _get(self, token):
        if not isinstance(token, str) or len(token) > 100:
            raise ValueError('复核已失效，请重新选择旧依据。')
        with self.lock:
            self._prune(monotonic())
            row = self.tokens.get(token)
            if row is None:
                raise ValueError('复核已失效，请重新选择旧依据。')
            return deepcopy(row[1])

    def run(self, data):
        study = data.get('study', False)
        if type(study) is not bool:
            raise ValueError('请选择有效的复核模式。')
        if study:
            from . import paper_review as engine
        else:
            from . import semantic_review as engine
        name, backend = self._backend(data)
        key, revision, mode = data.get('id'), data.get('revision'), data.get('mode')
        view = self._view(key, revision)
        if mode == 'baseline':
            if ('source' in data) == ('memory' in data):
                raise ValueError('请选择一份旧资料或一条已有判断。')
            if 'memory' in data:
                prior = self._memory(view, data['memory'])
            else:
                item, = self._items(view, [data['source']], 1)
                try:
                    claim = engine.propose(backend, item)
                except Exception as error:
                    self._model_error(error)
                if claim is None:
                    self._items(self._view(key, revision), [data['source']], 1)
                    return {'baseline': None}
                if (not isinstance(claim, dict) or not isinstance(claim.get('statement'), str)
                        or not claim['statement'].strip() or len(claim['statement']) > 4000):
                    raise ValueError('模型返回的判断无效，请重试。')
                prior = {'statement': claim['statement'], 'evidence': self._evidence(claim.get('evidence'), [item], 1)}
                if study:
                    for field in ('statement', 'observation', 'falsifier'):
                        value = claim.get(field)
                        if (not isinstance(value, str) or not value.strip() or len(value) > 1200
                                or not re.search(r'[\u3400-\u9fff]', value)
                                or re.search(r'[\x00-\x08\x0b-\x0c\x0e-\x1f\x7f\ud800-\udfff]', value)):
                            raise ValueError('模型返回的全文预测格式无效。')
                        prior[field] = value
            self._validate_prior(self._view(key, revision), prior)
            token = self._put({'id': key, 'revision': revision, 'generator': name, 'identity': self._identity(backend),
                               'study': study, 'prior': prior})
            return {'baseline': {'token': token, **deepcopy(prior)}}
        if mode != 'review':
            raise ValueError('请选择有效的复核阶段。')
        saved = self._get(data.get('token'))
        if ((saved['id'], saved['revision'], saved['generator'], saved['identity'], saved['study'])
                != (key, revision, name, self._identity(backend), study)):
            raise ValueError('复核范围或模型已变化，请重新选择旧依据。')
        prior = saved['prior']
        self._validate_prior(view, prior)
        items = self._items(view, data.get('materials'), 6)
        if any(item['id'] in {e['id'] for e in prior['evidence']}
               or not all(_later(item, e) for e in prior['evidence']) for item in items):
            raise ValueError('新资料须严格晚于所有旧依据，且日期可靠。')
        try:
            context = {field: deepcopy(prior[field]) for field in ('statement', 'evidence', 'observation', 'falsifier')
                       if field in prior}
            result = engine.revise(backend, context, items)
        except Exception as error:
            self._model_error(error)
        if self._get(data.get('token')) != saved:
            raise ValueError('复核已失效，请重新选择旧依据。')
        view = self._view(key, revision)
        self._validate_prior(view, prior)
        current = self._items(view, data['materials'], 6)
        if (not isinstance(result, dict) or result.get('impact') not in ('limit', 'refute', 'support', 'insufficient')
                or not isinstance(result.get('statement'), str) or not result['statement'].strip()
                or len(result['statement']) > 4000 or not isinstance(result.get('reason'), str)
                or len(result['reason']) > 2000):
            raise ValueError('模型返回的复核格式无效，请重试。')
        impact = result['impact']
        if study and 'addition' in result:
            raise ValueError('全文预测复核结果格式无效。')
        if impact == 'insufficient' and result['statement'] != prior['statement']:
            raise ValueError('依据不足时不能改写原判断。')
        evidence = self._evidence(result.get('evidence'), current, 2, 0 if impact == 'insufficient' else 1)
        addition = result.get('addition', '')
        if (not isinstance(addition, str) or len(addition) > 600
                or re.search(r'[\x00-\x08\x0b-\x0c\x0e-\x1f\x7f\ud800-\udfff]', addition)):
            raise ValueError('模型返回的补充认识无效。')
        addition = addition.strip()
        if addition and (impact != 'insufficient' or not evidence or not re.search(r'[\u3400-\u9fff]', addition)):
            raise ValueError('补充认识须有可核查的新资料。')
        suggestion = {'impact': impact, 'statement': result['statement'],
                      'reason': result['reason'], 'evidence': evidence}
        if addition:
            suggestion['addition'] = addition
        return {'suggestion': suggestion}
