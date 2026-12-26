"""本机长期专题设置、候选处置与可追溯的材料匹配。"""

import json
import re
import sqlite3
from contextlib import closing, contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path

from .feeds import SOURCES, _PROMO
from .ledger import BEIJING
from .newsroom import today

_SOURCE_IDS = {s["id"] for s in SOURCES}
_DEFAULT_FEEDS = [s["id"] for s in SOURCES if s["id"] not in {"bbc", "chinanews"}]
_DEFAULTS = {
    "physical": ("物理 AI", "世界模型（world models）和仿真（simulation）能否改善真实环境中的决策？",
                 ["物理 AI", "物理人工智能", "物理智能", "physical AI", "robot learning", "机器人学习", "机器人策略", "sim-to-real", "simulation-to-real", "仿真迁移", "物理仿真", "simulation", "simulator", "robot simulation", "世界模型", "world model"]),
    "embodied": ("具身智能", "VLA、灵巧操作（manipulation）与运动控制（locomotion）有哪些真机证据？",
                 ["具身智能", "embodied AI", "人形机器人", "humanoid", "机械臂", "robot manipulation", "robotic grasping", "机器人抓取", "VLA", "vision-language-action", "灵巧操作", "dexterous manipulation", "操控", "触觉", "运动控制", "locomotion"]),
}
_GENERIC = {"ai", "人工智能", "智能", "机器人", "robot", "robots", "科技", "技术", "模型", "robotics"}
_NOISE = re.compile(r"领券|优惠券|折后|到手价|国补价|报名开启|直播预告|广告|sponsored|advertisement|股价|股市|股票|市值|财报|营收|投资建议|earnings|stock market|share price|节日祝福|节日视频|开箱|购物推荐", re.I)
_RESEARCH = re.compile(r"论文|arxiv|研究|实验|评测|实测|基准|数据集|开源|训练|规划|控制|仿真|"
                       r"\b(?:paper|research|experiment|benchmark|dataset|training|simulation|control|evaluation)\b", re.I)
_SHOWCASE = re.compile(r"演出|表演|跳舞|舞蹈|跳\s*k[ -]?pop|节日|预告|概念视频|宣传片|开幕|"
                       r"消息称|据传|传闻|知情人士|或将|有望|\b(?:showcase|trailer|teaser|dance|dancing|rumou?r|reportedly|allegedly)\b", re.I)


def _now() -> str:
    return datetime.now(BEIJING).isoformat(timespec="seconds")


def _validate_id(key: object) -> str:
    if not isinstance(key, str) or key not in _DEFAULTS:
        raise ValueError("专题不存在。")
    return key


def _valid_text(value: object, label: str, limit: int) -> str:
    if (not isinstance(value, str) or not value.strip() or len(value.strip()) > limit
            or any(not c.isprintable() for c in value)):
        raise ValueError(f"{label}应为 1 至 {limit} 个可打印字符。")
    return value.strip()


def _matches(text: str, words: list[str]) -> list[str]:
    text = _normalize(text)
    found = []
    for word in words:
        term = _keyword(word)
        if not term or word.casefold() in _GENERIC:
            continue
        # English keywords match word boundaries, not fragments of longer words.
        pattern = re.escape(term)
        if term[0].isascii() and term[0].isalnum():
            pattern = r"(?<![a-z0-9])" + pattern
        if term[-1].isascii() and term[-1].isalnum():
            pattern += r"(?![a-z0-9])"
        if re.search(pattern, text):
            found.append(word)
    return found


def _normalize(text: str) -> str:
    text = re.sub(r"\s+", " ", re.sub(r"[-‐‑‒–—_/]+", " ", text.casefold()))
    def singular(match):
        word = match.group(0)
        if len(word) > 4 and word.endswith("ies"):
            return word[:-3] + "y"
        if len(word) > 4 and word.endswith(("sses", "xes", "ches", "shes")):
            return word[:-2]
        if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
            return word[:-1]
        return word
    return re.sub(r"[a-z][a-z0-9]*", singular, text)


def _keyword(word: str) -> str:
    term = _normalize(word).strip()
    if len(re.findall(r"[a-z0-9\u3400-\u9fff]", term)) < 2:
        return ""
    return term


def _reasons(matches: list[str]) -> list[str]:
    return [f"命中关键词：{word}" for word in matches]


def _time(value: str):
    try:
        parsed = datetime.fromisoformat(value)
        return parsed.replace(tzinfo=BEIJING) if parsed.tzinfo is None else parsed.astimezone(BEIJING)
    except (ValueError, TypeError):
        return None


_FEATURE_ALIASES = {
    "抓取积木": ("抓取积木", "积木抓取", "block grasping", "grasping blocks", "grasp blocks"),
    "物体抓取": ("物体抓取", "抓取物体", "object grasping", "grasping objects"),
    "灵巧操作": ("灵巧操作", "dexterous manipulation", "dexterous grasping"),
    "视觉语言动作模型（VLA）": ("VLA", "vision language action", "视觉语言动作模型"),
    "世界模型": ("world model", "世界模型"),
    "仿真到现实": ("sim to real", "simulation to real", "仿真迁移", "仿真到现实"),
    "机器人策略学习": ("机器人策略", "robot policy", "robot learning", "机器人学习"),
    "触觉感知": ("触觉感知", "tactile sensing", "tactile perception"),
    "运动控制": ("运动控制", "motion control", "locomotion control"),
    "双足行走": ("双足行走", "bipedal locomotion", "bipedal walking"),
    "机械臂抓取": ("机械臂抓取", "robotic grasping", "robot arm grasping"),
    "夹爪校准": ("夹爪校准", "校准夹爪", "gripper calibration", "calibrating grippers"),
    "强化学习": ("强化学习", "reinforcement learning"),
    "模仿学习": ("模仿学习", "imitation learning"),
    "任务规划": ("任务规划", "task planning"),
    "导航避障": ("导航避障", "obstacle avoidance", "避障导航"),
}
def _feature_pattern(aliases: tuple[str, ...]) -> re.Pattern:
    patterns = []
    for alias in aliases:
        term = _normalize(alias).strip()
        pattern = re.escape(term)
        if term[0].isascii() and term[0].isalnum():
            pattern = r"(?<![a-z0-9])" + pattern
        if term[-1].isascii() and term[-1].isalnum():
            pattern += r"(?![a-z0-9])"
        patterns.append(pattern)
    return re.compile("|".join(patterns))


_FEATURE_PATTERNS = {name: _feature_pattern(aliases) for name, aliases in _FEATURE_ALIASES.items()}


def _material_words(item: dict) -> set[str]:
    # 固定数量的完整术语扫描每一页，包括长文末尾；不构造任意字符 n-gram。
    text = _normalize(item["title"] + " " + " ".join(p["text"] for p in item["pages"]))
    return {name for name, pattern in _FEATURE_PATTERNS.items() if pattern.search(text)}


class Topics:
    def __init__(self, path: Path, store, news) -> None:
        self.path, self.store, self.news = path, store, news
        with closing(sqlite3.connect(path, timeout=10)) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS topics (id TEXT PRIMARY KEY, name TEXT NOT NULL,
                    question TEXT NOT NULL, keywords TEXT NOT NULL, feeds TEXT NOT NULL,
                    revision INTEGER NOT NULL, updated TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS topic_dismissed (topic TEXT NOT NULL, article TEXT NOT NULL,
                    PRIMARY KEY(topic, article));
                CREATE TABLE IF NOT EXISTS topic_materials (topic TEXT NOT NULL, item TEXT NOT NULL,
                    PRIMARY KEY(topic, item));
                CREATE TABLE IF NOT EXISTS topic_refreshes (topic TEXT PRIMARY KEY, time TEXT NOT NULL,
                    errors TEXT NOT NULL);
            """)
            for key, (name, question, keywords) in _DEFAULTS.items():
                db.execute("INSERT OR IGNORE INTO topics VALUES (?,?,?,?,?,1,?)",
                           (key, name, question, json.dumps(keywords, ensure_ascii=False),
                            json.dumps(_DEFAULT_FEEDS), _now()))

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    def settings(self, key: str) -> dict:
        key = _validate_id(key)
        with closing(self._connect()) as db:
            row = dict(db.execute("SELECT * FROM topics WHERE id=?", (key,)).fetchone())
            refresh = db.execute("SELECT time,errors FROM topic_refreshes WHERE topic=?", (key,)).fetchone()
        row["keywords"], row["feeds"] = json.loads(row["keywords"]), json.loads(row["feeds"])
        row["lastRefresh"] = refresh["time"] if refresh else ""
        row["refreshErrors"] = json.loads(refresh["errors"]) if refresh else []
        return row

    def check(self, key, revision) -> dict:
        topic = self.settings(key)
        if type(revision) is not int or revision != topic["revision"]:
            raise ValueError("专题设置已更新，请刷新后重试。")
        return topic

    @contextmanager
    def guard(self, key, revision):
        key = _validate_id(key)
        if type(revision) is not int:
            raise ValueError("专题设置已更新，请刷新后重试。")
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT revision FROM topics WHERE id=?", (key,)).fetchone()
            if row["revision"] != revision:
                raise ValueError("专题设置已更新，请刷新后重试。")
            yield db

    def update(self, data: dict) -> None:
        key = _validate_id(data.get("id"))
        question = _valid_text(data.get("question"), "研究问题", 400)
        words, feeds = data.get("keywords"), data.get("feeds")
        if not isinstance(words, list) or not 1 <= len(words) <= 30:
            raise ValueError("请提供 1 至 30 个关键词。")
        words = [_valid_text(word, "关键词", 64) for word in words]
        normalized = [_keyword(w) for w in words]
        if (not all(normalized) or len(set(normalized)) != len(words)
                or not any(w.casefold() not in _GENERIC for w in words)):
            raise ValueError("关键词不能重复或仅含分隔符，单个字符无效，且须包含具体研究词。")
        if (not isinstance(feeds, list) or not feeds or len(feeds) > len(_SOURCE_IDS)
                or any(not isinstance(f, str) or f not in _SOURCE_IDS for f in feeds)
                or len(set(feeds)) != len(feeds)):
            raise ValueError("请选择有效且不重复的订阅源。")
        revision = data.get("revision")
        if type(revision) is not int:
            raise ValueError("专题设置已更新，请刷新后重试。")
        with closing(self._connect()) as db, db:
            changed = db.execute("UPDATE topics SET question=?,keywords=?,feeds=?,revision=revision+1,updated=? WHERE id=? AND revision=?",
                                 (question, json.dumps(words, ensure_ascii=False), json.dumps(feeds), _now(), key, revision)).rowcount
            if not changed:
                raise ValueError("专题设置已更新，请刷新后重试。")

    def dismiss(self, key: str, article: str, remove: bool = False) -> None:
        with closing(self._connect()) as db, db:
            if remove:
                db.execute("DELETE FROM topic_dismissed WHERE topic=? AND article=?", (key, article))
            else:
                db.execute("INSERT OR IGNORE INTO topic_dismissed VALUES (?,?)", (key, article))

    def associate(self, key: str, item: str) -> None:
        with closing(self._connect()) as db, db:
            db.execute("INSERT OR IGNORE INTO topic_materials VALUES (?,?)", (key, item))

    def view(self, key: str, *, include_known: bool = False, with_baselines: bool = True) -> dict:
        topic = self.settings(key)
        with closing(self._connect()) as db:
            dismissed = {r[0] for r in db.execute("SELECT article FROM topic_dismissed WHERE topic=?", (key,))}
            linked = {r[0] for r in db.execute("SELECT item FROM topic_materials WHERE topic=?", (key,))}
        active, archived = self.store.list_items(), self.store.list_items(archived=True)
        known_origins = {item["origin"] for item in active + archived if item["origin"]}
        known_urls = {item["url"] for item in active + archived if item["url"]}
        end = date.fromisoformat(today())
        start = end - timedelta(days=29)
        candidates, hidden = [], []
        for article in self.news.ledger.articles():
            try:
                day = date.fromisoformat(article["published"][:10])
            except (TypeError, ValueError):
                continue
            if (not start <= day <= end or article["feed"] not in topic["feeds"]
                    or article["topic"] == "财经" or _PROMO.search(article["title"])
                    or _NOISE.search(article["title"]) or not article["url"]
                    or (not include_known and ("news:" + article["id"] in known_origins or article["url"] in known_urls))):
                continue
            hits = _matches(article["title"] + " " + article["summary"], topic["keywords"])
            if not hits:
                continue
            candidate = {k: article[k] for k in ("id", "title", "url", "source", "published", "summary")}
            candidate["reasons"] = _reasons(hits)
            candidate["reasons"].append("关键词匹配仅供参考，请核对原文。")
            research = list(dict.fromkeys(m.group(0).casefold() for m in _RESEARCH.finditer(article["title"] + " " + article["summary"])))
            if research:
                candidate["reasons"].append("研究信号：" + "、".join(research[:3]))
            title_hits = len(_matches(article["title"], topic["keywords"]))
            title_research = bool(_RESEARCH.search(article["title"]))
            score = (min(len(research), 4) * 2 + min(title_hits, 2) * 3
                     + 3 * title_research + max(0, 3 - (end - day).days // 10) - (2 if not title_hits else 0))
            if _SHOWCASE.search(article["title"]):
                score -= 20
                candidate["reasons"].append("标题含展示、预告或传闻，需核实研究内容")
            (hidden if article["id"] in dismissed else candidates).append((score, article["published"], candidate))
        candidates = [row[2] for row in sorted(candidates, key=lambda row: (row[0], row[1]), reverse=True)]
        hidden = [row[2] for row in sorted(hidden, key=lambda row: (row[0], row[1]), reverse=True)]
        materials = []
        details = {}
        for item in active:
            full = self.store.get(item["id"])
            hits = _matches(" ".join([full["title"], *full["tags"], full["space"],
                                     *(page["text"] for page in full["pages"])]), topic["keywords"])
            if hits or item["id"] in linked:
                reasons = _reasons(hits)
                if item["id"] in linked:
                    reasons.insert(0, "已明确收录到此专题")
                details[item["id"]] = full
                materials.append({"item": item, "reasons": reasons, "baselines": []})
        words = {key: _material_words(item) for key, item in details.items()} if with_baselines else {}
        links = {frozenset(pair) for pair in self.store.links()} if with_baselines else set()
        for material in materials:
            if not with_baselines:
                break
            item = details[material["item"]["id"]]
            matches = []
            for other in details.values():
                if item["id"] == other["id"]:
                    continue
                if other["published"] and other["published"][:10] > today():
                    continue
                if item["published"] and other["published"]:
                    newer, older, basis = _time(item["published"]), _time(other["published"]), "发布日期"
                else:
                    newer, older, basis = _time(item["created"]), _time(other["created"]), "记录时间（发布日期不完整）"
                if not newer or not older or older >= newer:
                    continue
                common = words[item["id"]] & words[other["id"]]
                linked_pair = frozenset((item["id"], other["id"])) in links
                if not common and not linked_pair:
                    continue
                terms = sorted(common)[:4]
                reason = ("已由用户关联" if linked_pair else "共同术语：" + "、".join(terms)) + f"；按{basis}判断先后，仅为建议，请核对原文"
                matches.append((int(linked_pair), len(common), older.timestamp(), other["id"], other["title"], reason))
            material["baselines"] = [{"id": row[3], "title": row[4], "reason": row[5]}
                                     for row in sorted(matches, reverse=True)[:3]]
        topic.update(pending=len(candidates), saved=len(materials))
        return {"topic": topic, "candidates": candidates, "dismissed": hidden, "materials": materials}

    def all(self) -> dict:
        return {"topics": [self.view(key, with_baselines=False)["topic"] for key in _DEFAULTS],
                "feeds": [{"id": s["id"], "name": s["name"]} for s in SOURCES]}
