"""Provider lifecycle without accessing operating system credentials."""
import json
import os
from unittest import TestCase
from unittest.mock import patch

from lab.chat import RuntimeProviders, backends
from lab.library import Library
from lab.model_options import list_models, switch_model
from lab.ollama import Ollama


class FakeStore:
    def __init__(self):
        self.items = {}
        self.broken = set()

    def read(self, provider):
        if provider in self.broken:
            raise ValueError("invalid-synthetic-store-error")
        return self.items.get(provider)

    def write(self, provider, model, key):
        self.items[provider] = model, key

    def delete(self, provider):
        self.items.pop(provider, None)
        self.broken.discard(provider)


class SavedProviders(TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        self.store = FakeStore()
        self.providers = RuntimeProviders(self.store)
        self.settings = dict(provider="openai", model="gpt-6.1-terra",
                             key="not-a-working-credential", remember=True)

    def test_explicit_persistence_and_temporary_override(self):
        name = self.providers.configure(self.settings)
        status = self.providers.storage_status()
        self.assertEqual(status, dict(available=True, saved=["openai"], unreadable=[], temporary=[]))
        self.assertFalse(self.settings["key"] in json.dumps([name, status]))
        fresh = RuntimeProviders(self.store)
        self.assertEqual(fresh.snapshot()["openai"].model, self.settings["model"])
        fresh.configure(dict(self.settings, remember=False, model="gpt-6-luna", key="another-invalid-token"))
        self.assertEqual(fresh.storage_status()["temporary"], ["openai"])
        self.assertEqual(RuntimeProviders(self.store).snapshot()["openai"].model, self.settings["model"])
        fresh.configure({"provider": "openai", "clear": True})
        self.assertEqual(fresh.snapshot()["openai"].model, self.settings["model"])
        fresh.configure({"provider": "openai", "clear": True, "forget": True})
        fresh.configure({"provider": "openai", "clear": True, "forget": True})
        self.assertFalse(fresh.snapshot())
        self.assertFalse(RuntimeProviders(self.store).snapshot())

    def test_bad_records_do_not_disable_valid_provider_or_fallback(self):
        self.store.broken.add("deepseek")
        self.store.items["openai"] = ("broken model", "dummy-key")
        fresh = RuntimeProviders(self.store)
        self.assertEqual(fresh.storage_status()["unreadable"], ["deepseek", "openai"])
        fresh.configure(self.settings)
        self.assertEqual(fresh.storage_status()["unreadable"], ["deepseek"])
        fresh.configure({"provider": "deepseek", "clear": True, "forget": True})
        with patch.dict(os.environ, {"DEEPSEEK_MODEL": "demo", "DEEPSEEK_API_KEY": "test-env-fallback"}):
            self.assertIn("DeepSeek · demo", backends(11435, [], fresh))
            self.assertIn("OpenAI · gpt-6.1-terra", backends(11435, [], fresh))

    def test_failed_write_or_delete_does_not_change_state(self):
        self.providers.configure(self.settings)
        previous = self.providers.snapshot()["openai"]
        for op, request in (("write", dict(self.settings, model="gpt-6-luna")),
                            ("delete", dict(provider="openai", clear=True, forget=True))):
            with patch.object(self.store, op, side_effect=OSError("synthetic-storage-exception")):
                with self.assertRaises(ValueError) as exc:
                    self.providers.configure(request)
                self.assertNotIn("synthetic-storage-exception", str(exc.exception))
                self.assertIs(self.providers.snapshot()["openai"], previous)

    def test_no_implicit_persistence_and_strict_flags(self):
        providers = RuntimeProviders()
        with self.assertRaises(ValueError):
            providers.configure(self.settings)
        providers.configure(dict(self.settings, remember=False))
        self.assertEqual(providers.storage_status()["temporary"], ["openai"])
        for invalid in (dict(self.settings, remember="true"), dict(self.settings, remember=1),
                        dict(provider="openai", clear=True, forget=1), dict(self.settings, clear=True),
                        dict(self.settings, model="gpt-6-" + self.settings["key"])):
            with self.assertRaises(ValueError):
                self.providers.configure(invalid)
        self.assertFalse(self.store.items)

    def test_model_names_reject_current_shadowed_and_environment_keys(self):
        self.providers.configure(self.settings)
        active = "invalid-temporary-token"
        self.providers.configure(dict(self.settings, remember=False, key=active))
        other = "invalid-other-token"
        self.providers.configure(dict(provider="deepseek", key=other, model="demo"))
        environment = dict(LOCAL_API_KEY=" invalid-local-token ", OPENAI_API_KEY="invalid-openai-token",
                           DEEPSEEK_API_KEY="invalid-deepseek-token")
        os.environ.update(environment)
        previous = self.providers.snapshot()["openai"]
        for secret in (self.settings["key"], active, other, *(v.strip() for v in environment.values())):
            model = "gpt-5-" + secret + "-demo"
            with self.assertRaises(ValueError) as caught:
                self.providers.configure(dict(self.settings, model=model, key="invalid-replacement-token"))
            self.assertFalse(secret in str(caught.exception))
            with self.assertRaises(ValueError):
                self.providers.switch("openai", previous, model)
            self.assertFalse(any(secret in name for name in backends(11435, [model], self.providers)))
        self.assertIs(self.providers.snapshot()["openai"], previous)
        self.assertTrue(self.store.items["openai"][0] == self.settings["model"])

    def test_restore_rejects_other_saved_key_in_model_regardless_of_read_order(self):
        for first, second in (("openai", "deepseek"), ("deepseek", "openai")):
            self.store.items[first] = ("gpt-5-invalid-other-token", "invalid-own-token")
            self.store.items[second] = ("demo", "invalid-other-token")
            runtime = RuntimeProviders(self.store)
            self.assertEqual(list(runtime.snapshot()), [second])
            self.assertEqual(runtime.storage_status()["unreadable"], [first])
        os.environ.update(LOCAL_API_KEY=" invalid-env-token ", OPENAI_MODEL="demo-invalid-env-token",
                          OPENAI_API_KEY="invalid-api-token", LOCAL_MODEL="demo-invalid-api-token")
        self.store.items["openai"] = ("demo-invalid-env-token", "invalid-own-token")
        self.assertTrue(not backends(11435, []))
        self.assertNotIn("openai", RuntimeProviders(self.store).storage_status()["saved"])

    def test_cannot_discover_or_switch_to_model_containing_shadowed_credential(self):
        lib = Library(Ollama(11435), credential_store=self.store)
        lib.providers.configure(self.settings)
        name = lib.providers.configure(dict(self.settings, remember=False, key="invalid-temporary-token"))["name"]
        invalid = "gpt-5-" + self.settings["key"]
        with patch.object(lib.client, "models", return_value=(None, [])), patch("lab.model_options.HTTPSConnection") as http:
            response = http.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = json.dumps({"data": [{"id": invalid}, {"id": "gpt-5"}]}).encode()
            result = list_models(lib, {"generator": name})
            self.assertTrue(result["models"] == ["gpt-5"])
            with self.assertRaises(ValueError):
                switch_model(lib, {"generator": name, "model": invalid})

    def test_switch_follows_saved_provider_but_never_resurrects_a_deleted_key(self):
        lib = Library(Ollama(11435), credential_store=self.store)
        name = lib.providers.configure(self.settings)["name"]
        with patch.object(lib.client, "models", return_value=(None, [])):
            switch_model(lib, {"generator": name, "model": "gpt-6-luna"})
            self.assertEqual(RuntimeProviders(self.store).snapshot()["openai"].model, "gpt-6-luna")
            self.store.delete("openai")
            with self.assertRaises(ValueError):
                switch_model(lib, {"generator": "OpenAI · gpt-6-luna", "model": "gpt-6.1-terra"})
        self.assertFalse(self.store.items)
