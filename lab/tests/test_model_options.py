"""Offline model discovery tests use a fake HTTPS connection and synthetic credentials."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from lab.library import Library
from lab.newsroom import Newsroom
from lab.ollama import Ollama
from lab.workspace import Workspace


class ModelOptionsTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (folder / 'initialized').touch()
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        client = Mock(spec=Ollama, port=11434)
        client.models.return_value = (None, [])
        self.workspace = Workspace(folder, Library(client), Newsroom(folder, client))
        self.providers = self.workspace.library.providers
        self.key = 'sk-synthetic-test-secret'
        self.name = self.providers.configure({'provider': 'openai', 'model': 'gpt-4.1', 'key': self.key})['name']
        self.http = self.enterContext(patch('lab.model_options.HTTPSConnection'))
        self.connection = self.http.return_value
        self.response = self.connection.getresponse.return_value
        self.response.status = 200

    def call(self):
        return self.workspace.post('/api/knowledge/models', {'generator': self.name})

    def payload(self, rows):
        self.response.read.return_value = json.dumps({'data': rows}).encode()

    def test_only_safe_models_returned_and_connection_is_fixed(self):
        self.payload([{'id': 'gpt-4.1'}, {'id': 'gpt-5.1'}, {'id': 'o3-mini'}, {'id': 'gpt-5.1'},
                      {'id': 'gpt-4o-audio-preview'}, {'id': 'gpt-4-vision-preview'},
                      {'id': 'gpt-4o-realtime-preview'}, {'id': 'o3-deep-research'},
                      {'id': self.key}, {'id': 'gpt-4\nAuthorization: bad'}, {'id': 22}, None])
        result = self.call()
        self.assertEqual(result, {'models': ['gpt-4.1', 'gpt-5.1', 'o3-mini'],
                                  'configured': 'gpt-4.1', 'available': True})
        self.http.assert_called_once_with('api.openai.com', 443, timeout=15)
        args, kwargs = self.connection.request.call_args
        self.assertEqual(args, ('GET', '/v1/models'))
        self.assertEqual(kwargs['headers']['Authorization'], 'Bearer ' + self.key)
        self.assertNotIn(self.key, repr(result))
        self.connection.close.assert_called_once()

    def test_nonmatching_generator_never_opens_connection(self):
        for name in ('DeepSeek · gpt-4.1', 'OpenAI · other', '', self.key):
            with self.assertRaises(ValueError):
                self.workspace.post('/api/knowledge/models', {'generator': name})
        self.http.assert_not_called()

    def test_bad_status_redirect_invalid_json_and_oversized_data_are_redacted(self):
        for status, content in [(302, b''), (401, self.key.encode()), (200, b'invalid ' + self.key.encode()),
                                (200, b'x' * 2_000_001), (200, b'{"data":{}}')]:
            self.response.status = status
            self.response.read.return_value = content
            with self.subTest(status=status, size=len(content)), self.assertRaises(ValueError) as caught:
                self.call()
            self.assertNotIn(self.key, str(caught.exception))

    def test_changed_or_cleared_credentials_discard_response(self):
        def changing(_):
            self.providers.configure({'provider': 'openai', 'clear': True})
            self.providers.configure({'provider': 'openai', 'model': 'gpt-4.1', 'key': self.key})
            return b'{"data":[{"id":"gpt-4.1"}]}'
        self.response.read.side_effect = changing
        with self.assertRaisesRegex(ValueError, '变化'):
            self.call()

    def test_switch_reuses_temporary_key_and_rejects_bad_or_stale_inputs(self):
        old = self.providers.snapshot()['openai']
        for model in ('', self.key, 'gpt-4o-audio-preview', 'gpt-4\nother', 'https://example.test'):
            with self.subTest(model=model), self.assertRaises(ValueError):
                self.workspace.post('/api/knowledge/model/switch', {'generator': self.name, 'model': model})
            self.assertIs(self.providers.snapshot()['openai'], old)
        result = self.workspace.post('/api/knowledge/model/switch', {'generator': self.name, 'model': 'gpt-5.1'})
        self.assertEqual(result, {'name': 'OpenAI · gpt-5.1'})
        self.assertEqual(self.providers.snapshot()['openai']._key, self.key)
        with self.assertRaises(ValueError):
            self.workspace.post('/api/knowledge/model/switch', {'generator': self.name, 'model': 'o3'})
        self.assertEqual(self.providers.snapshot()['openai'].model, 'gpt-5.1')
        self.http.assert_not_called()

    def test_environment_credentials_cannot_be_switched(self):
        self.providers.configure({'provider': 'openai', 'clear': True})
        with patch.dict(os.environ, {'OPENAI_MODEL': 'gpt-4.1', 'OPENAI_API_KEY': self.key}):
            with self.assertRaisesRegex(ValueError, '临时'):
                self.workspace.post('/api/knowledge/model/switch', {'generator': self.name, 'model': 'gpt-5'})
        self.assertFalse(self.providers.snapshot())

    def test_other_provider_secret_cannot_appear_as_model_or_be_selected(self):
        secret = 'gpt-5-secretvalue'
        self.providers.configure({'provider': 'deepseek', 'model': 'example', 'key': secret})
        self.payload([{'id': secret}, {'id': 'gpt-5'}, {'id': 'gpt-4.1'}])
        self.assertEqual(self.call()['models'], ['gpt-4.1', 'gpt-5'])
        with self.assertRaises(ValueError):
            self.workspace.post('/api/knowledge/model/switch', {'generator': self.name, 'model': secret})

    def test_switch_does_not_overwrite_a_concurrent_same_name_configuration(self):
        import lab.model_options as options
        select = options._selected
        def replace(*args):
            result = select(*args)
            self.providers.configure({'provider': 'openai', 'model': 'gpt-4.1', 'key': self.key})
            return result
        with patch('lab.model_options._selected', side_effect=replace):
            with self.assertRaisesRegex(ValueError, '变化'):
                self.workspace.post('/api/knowledge/model/switch', {'generator': self.name, 'model': 'gpt-5'})
        self.assertEqual(self.providers.snapshot()['openai'].model, 'gpt-4.1')


if __name__ == '__main__':
    unittest.main()
