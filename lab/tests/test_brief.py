"""事件聚类与 Markdown 日报使用虚构的离线测试记录。"""

import unittest
from copy import deepcopy

from lab.brief import build_events, render_daily

DAY = "2025-05-01"


def article(key: str, title: str, **fields) -> dict:
    return {
        "id": key,
        "title": title,
        "summary": "",
        "url": f"https://example.org/{key}",
        "source": f"来源{key}",
        "lang": "zh",
        "published": f"{DAY}T12:00:00+08:00",
        "feed": "测试",
        **fields,
    }


class EventTests(unittest.TestCase):
    def test_beijing_day_and_history(self) -> None:
        rows = [
            article("future", "尚未发布的消息", published="2025-05-01T16:00:00Z"),
            article("previous", "初步披露", published="2025-04-30T15:59:59Z", summary="约 10 亿美元"),
            article("older", "最早披露", published="2025-03-01T00:00:00Z"),
            article("now", "修订披露", published="2025-04-30T16:00:00Z", summary="约 20 亿美元"),
        ]
        for row in rows:
            row["thread"] = "disclosure"
        original = deepcopy(rows)
        events = build_events(rows, DAY)
        self.assertEqual(rows, original)
        self.assertEqual(len(events), 1)
        event = events[0]
        self.assertEqual(event["articles"], [rows[-1]])
        self.assertEqual(event["previous"], rows[1])
        self.assertEqual(event["status"], "进展")
        self.assertIn("20 亿美元", event["change"])
        self.assertIn("10 亿美元", event["change"])
        self.assertNotIn("future", str(events))
        self.assertNotIn("尚未发布", render_daily(events, DAY))

    def test_explicit_threads_override_identical_titles(self) -> None:
        rows = [
            article("a", "同名会议", thread="first", topic="具身智能"),
            article("b", "同名会议", thread="second", topic="芯片"),
            article("c", "另一种表述", thread="first"),
        ]
        events = build_events(rows, DAY)
        self.assertEqual(len(events), 2)
        groups = {event["topic"]: {row["id"] for row in event["articles"]} for event in events}
        self.assertEqual(groups, {"芯片": {"b"}, "具身智能": {"a", "c"}})

    def test_cross_language_alias_and_official_source(self) -> None:
        chinese = article("cn", "脸书母公司上调资本开支", published=f"{DAY}T16:00:00+08:00")
        english = article(
            "en", "Meta raises capital expenditures", lang="en",
            url="https://investor.atmeta.com/news",
        )
        unrelated = article("other", "Meta 发布社交应用")
        result = build_events([unrelated, chinese, english], DAY)
        self.assertEqual(len(result), 2)
        event = result[0]
        self.assertEqual(event["id"], "en")
        self.assertEqual(event["lang"], "en")
        self.assertEqual(event["topic"], "财经")
        self.assertEqual(event["articles"], [english, chinese])
        self.assertIsNone(event["previous"])
        self.assertEqual(event["status"], "新收录")
        report = render_daily(result, DAY)
        self.assertIn(chinese["url"], report)
        self.assertIn(english["url"], report)

    def test_different_products_and_years(self) -> None:
        events = build_events([
            article("a", "英伟达发布 H100 芯片"),
            article("b", "NVIDIA unveils H100 GPU", lang="en"),
            article("c", "英伟达发布 H200 芯片"),
            article("d", "Meta 2024 年资本支出"),
            article("e", "Meta 2025 年资本支出"),
        ], DAY)
        self.assertEqual(len(events), 4)
        merged = next(event for event in events if len(event["articles"]) == 2)
        self.assertEqual({row["id"] for row in merged["articles"]}, {"a", "b"})

    def test_launch_is_distinct_from_price_and_quarters_remain_separate(self) -> None:
        rows = [
            article("a", "英伟达发布新一代芯片"),
            article("b", "NVIDIA unveils new chips", lang="en"),
            article("c", "英伟达调整芯片价格"),
            article("d", "Meta reports first quarter earnings", lang="en"),
            article("e", "Meta 发布第二季度财报"),
        ]
        groups = build_events(rows, DAY)
        self.assertEqual(len(groups), 4)
        merged = next(event for event in groups if len(event["articles"]) == 2)
        self.assertEqual({row["id"] for row in merged["articles"]}, {"a", "b"})

    def test_untagged_primary_must_respect_the_group_thread(self) -> None:
        rows = [
            article("a", "Meta 资本支出", thread="new"),
            article("b", "Meta announces capital spending", lang="en",
                    url="https://investor.atmeta.com/first"),
            article("c", "Meta announces capital spending", thread="earlier",
                    published="2025-04-28T10:00:00+08:00"),
        ]
        event, = build_events(rows, DAY)
        self.assertEqual(event["id"], "b")
        self.assertIsNone(event["previous"])

    def test_repeated_story_is_not_a_change(self) -> None:
        rows = [
            article("a", "本地测试：新产品亮相", summary="共有 3 款。"),
            article("b", "本地测试 新产品亮相", summary="共有 3 款！"),
            article("old", "本地测试 新产品亮相", summary="共有 3 款。",
                    published="2025-04-30T09:10:00+08:00"),
        ]
        events = build_events(rows, DAY)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["status"], "重复报道")
        self.assertEqual(events[0]["previous"]["id"], "old")
        self.assertIn("历史对照", render_daily(events, DAY))

    def test_all_classifications(self) -> None:
        titles = ["新一代大模型", "晶圆工艺", "人形机器人", "央行宣布降息", "新建跨境通道"]
        events = build_events([article(str(i), t) for i, t in enumerate(titles)], DAY)
        self.assertEqual({e["topic"] for e in events}, {"人工智能", "芯片", "具身智能", "财经", "国际"})


class DigestTests(unittest.TestCase):
    @staticmethod
    def digest(zh: int, en: int) -> str:
        rows = [
            article(f"{lang}{i}", f"测试事项 {lang}{i}", lang=lang)
            for lang, count in (("en", en), ("zh", zh))
            for i in range(count)
        ]
        return render_daily(build_events(rows, DAY), DAY)

    def test_empty(self) -> None:
        self.assertEqual(build_events([], DAY), [])
        self.assertIn("暂无", render_daily([], DAY))
        self.assertNotIn("## 国际", render_daily([], DAY))

    def test_language_balance_and_hard_limit(self) -> None:
        report = self.digest(10, 11)
        self.assertEqual(report.count("测试事项 zh"), 6)
        self.assertEqual(report.count("测试事项 en"), 6)
        self.assertNotIn("不足以凑齐", report)
        self.assertEqual(report.split("\n\n")[1].count("。"), 3)

    def test_shortage_is_disclosed(self) -> None:
        report = self.digest(13, 2)
        self.assertEqual(report.count("测试事项 zh"), 10)
        self.assertEqual(report.count("测试事项 en"), 2)
        self.assertIn("不足以凑齐", report)
        self.assertIn("选入 **3**", self.digest(2, 1))

    def test_missing_and_unsafe_links_and_markdown(self) -> None:
        rows = [
            article("a", "无链接的报道", url=""),
            article("b", "[虚构](unsafe)", summary="<b>原文</b>", url="javascript:alert(0)"),
            article("c", "来源链接有括号", url="https://example.org/(a)"),
        ]
        report = render_daily(build_events(rows, DAY), DAY)
        self.assertIn("无可用链接", report)
        self.assertNotIn("javascript:", report)
        self.assertNotIn("[虚构](unsafe)", report)
        self.assertNotIn("<b>", report)
        self.assertIn("https://example.org/%28a%29", report)
