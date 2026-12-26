"""Offline tests of the isolated evidence replay utility."""
import copy
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from lab.library import Library
from lab.newsroom import Newsroom
from lab.ollama import Ollama
from lab.workspace import Workspace
from tools.replay_memory import AS_OF, SPECS, replay, validate


def snapshot():
    titles = ("具身智能灵巧操作研究", "DexTrust: dexterous manipulation", "COLD: dexterous trajectories",
              "AWKN-Mark: humanoid manipulation")
    summaries = ("8台相机采集400Hz灵巧操作数据。", "Robot dexterous manipulation pose estimates are noisy; robot learning uses simulation.",
                 "Robot dexterous trajectories in simulation face contact and alignment errors.",
                 "Humanoid simulation benchmarks are compared on real robots.")
    times = ("2026-12-22T14:31:00+08:00", "2026-12-24T19:12:00+08:00",
             "2026-12-24T23:33:00+08:00", "2026-12-25T00:24:00+08:00")
    rows = []
    for i, spec in enumerate(SPECS):
        rows.append({"id": f"{i+1:032x}", "title": titles[i], "summary": summaries[i], "url": spec[0],
                     "source": spec[1], "published": times[i], "lang": "zh" if i == 0 else "en",
                     "feed": "qbitai" if i == 0 else "arxiv_ro", "topic": "", "thread": ""})
    return {"asOf": AS_OF, "articles": rows, "errors": []}


class ReplayMemoryTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        (self.folder / "initialized").touch()
        self.engine = Mock(spec=Ollama, port=11434)
        self.workspace = Workspace(self.folder, Library(self.engine), Newsroom(self.folder, self.engine))
        self.enterContext(patch("lab.newsroom.fetch_feeds", side_effect=AssertionError("network forbidden")))
        self.enterContext(patch("lab.chat.ChatBackend.complete", side_effect=AssertionError("model forbidden")))

    def test_full_replay_and_restart(self):
        result = replay(self.workspace, snapshot())
        self.assertEqual(result["counts"], {"articles": 4, "knowledgeItems": 4, "memories": 2, "revisions": 5})
        self.assertEqual([s["impact"] for s in result["steps"]], ["initial", "limit", "initial", "limit", "insufficient"])
        self.assertTrue(all(result["verified"].values()))
        self.assertTrue(result["steps"][2]["reusedItem"])
        self.assertEqual(result["steps"][3]["statement"], result["steps"][4]["statement"])
        self.assertTrue(all("evidence" in step for step in result["steps"]))
        self.assertTrue(all(isinstance(step["hint"]["recommended"], bool) for step in result["steps"] if "hint" in step))
        with self.assertRaisesRegex(ValueError, "为空"):
            replay(self.workspace, snapshot())

    def test_reject_missing_mismatched_and_future_before_writes(self):
        for field, value in (("source", "其他来源"), ("title", "不同标题"),
                             ("published", "2026-12-25T19:12:00+08:00"), ("summary", "没有所需证据")):
            data = copy.deepcopy(snapshot())
            data["articles"][1][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                replay(self.workspace, data)
            self.assertEqual(self.workspace.news.ledger.articles(), [])
            self.assertEqual(self.workspace.store.list_items(), [])
        data = snapshot()
        data["articles"].pop()
        with self.assertRaises(ValueError):
            validate(data)
        data = snapshot()
        data["asOf"] = "2026-12-28"
        with self.assertRaises(ValueError):
            validate(data)


if __name__ == "__main__":
    unittest.main()
