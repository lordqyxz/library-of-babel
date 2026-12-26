"""Frozen synthetic cross-domain retrieval test. Default: fully offline BM25."""
import argparse
import hashlib
import json
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from lab.library import Library
from lab.ollama import Ollama
from lab.workspace import Workspace

# Hypothetical exercise data. These cases and expectations are fixed before running.
DOCUMENTS = (
    ("湿地监测手册", ("春季样线从南岸开始，每次记录温度和风向。", "退水期在浅滩保留芦苇残茬，为迁徙水鸟提供隐蔽觅食区。")),
    ("湿地施工备忘", ("工期安排在秋季，机械设备不得进入保护区。", "旱季清理南岸倒伏芦苇，用于恢复排水沟通畅。")),
    ("古籍保存记录", ("纸张检测采用不接触扫描，登记日期与装帧形式。", "保存室采用缓慢除湿，避免相对湿度骤降导致纸页卷曲。")),
    ("展柜运行记录", ("每周检查展柜密封圈和照度，灯具不直接贴近藏品。", "布展前短时通风，避免柜内新材料释放的气味积聚。")),
    ("夜空观测日志", ("傍晚先检查望远镜水平和电池，云层覆盖超过一半则暂停。", "望远镜先对准明亮恒星进行极轴校准，再开始长时间曝光。")),
    ("相机拍摄简表", ("拍摄前清洁镜片，镜头盖与遮光罩分开放置。", "夜景拍摄使用三脚架和延时快门，避免按键时机身晃动。")),
    ("混音台工作记录", ("主输出先留足余量，避免母线在混音时发生削波。", "人声里齿音太尖时，使用 de-esser 动态压低高频瞬态。")),
    ("录音室布线表", ("麦克风与话筒前级之间使用平衡线，线缆编号从左到右。", "电吉他靠近音箱录制时，先移动话筒位置再调整音量。")),
    ("Pump maintenance log", ("Inspect seals and record the housing temperature before shutdown.", "A worn impeller can reduce flow even when the motor speed remains steady.")),
    ("Pump inspection checklist", ("The motor current is logged under normal load before routine cleaning.", "A clogged inlet strainer can cause unstable pressure and should be rinsed.")),
    ("冷链交接记录", ("收货时核对箱数并检查封签，破损箱单独登记。", "运输途中温度记录出现缺口时，货物暂缓放行并核查记录仪。")),
    ("配送调度说明", ("每辆车出发前核对路线，遇道路封闭按预案绕行。", "货物到站后核对签收时间，延误超过两小时须登记原因。")),
    ("港口装卸周报", ("本周核对泊位、吊机维护和装卸人员轮班。", "| 航次 | 抵港情况 | 原因 |\n| 近海货轮 | 推迟靠泊 | 大风导致作业暂停 |\n| 客运轮渡 | 准时 | 正常通行 |")),
    ("水样送检登记", ("采集后在瓶身填写来源与采样日期。", "| 样本 | 运送前保存 |\n| 河水样本 | 冷藏 |\n| 雨水样本 | 避光常温 |")),
)
CASES = (
    ("湿地水位下降后，留下植物茎秆对候鸟有什么用？", 0, 2),
    ("哪里的芦苇会为了疏通沟渠而被清走？", 1, 2),
    ("怎样防止藏书的纸因环境变化而翘曲？", 2, 2),
    ("新展柜刚安装后，为何要先换气？", 3, 2),
    ("长曝观星之前需要怎样调整赤道仪方向？", 4, 2),
    ("如何减少夜景按快门时造成的抖动？", 5, 2),
    ("演唱声音里的嘶声过重应该用什么处理器？", 6, 2),
    ("录电吉他时先改变哪一个收音设置？", 7, 2),
    ("水泵转速稳定但出水量下降，可能是什么部件磨损？", 8, 2),
    ("泵的压力忽高忽低，应检查并清洗哪里？", 9, 2),
    ("冷藏运输有一段温度无记录时，能否直接放货？", 10, 2),
    ("送达晚了三个小时，调度人员应做什么？", 11, 2),
    ("哪种天气让货轮不能按时停靠？", 12, 2),
    ("哪一类水样送检前需要放进冰箱？", 13, 2),
    ("湿地候鸟在十一月的数量有多少？", None, None),
    ("录音棚租用一天需要支付多少钱？", None, None),
)
FIXTURE_SHA256 = hashlib.sha256(json.dumps([DOCUMENTS, CASES], ensure_ascii=False,
                                         separators=(",", ":")).encode()).hexdigest()
EXPECTED_FIXTURE_SHA256 = "4a963a9d1ca230d23df13f1e4ccbe4adc29e8d0a1414c024c1e04627e58b6746"


class Offline:
    port = 11435
    def models(self):
        return None, []


def run(engine=None, methods=("bm25",)):
    if FIXTURE_SHA256 != EXPECTED_FIXTURE_SHA256:
        raise ValueError("冻结材料或预期已改变，请作为新实验记录。")
    engine = engine or Offline()
    with tempfile.TemporaryDirectory(prefix="shiye-transfer-") as temp:
        workspace = Workspace(Path(temp), Library(engine), SimpleNamespace())
        items = [workspace.store.create(kind="file", title=title, tags=[],
                 pages=[(number, text) for number, text in enumerate(pages, 1)])
                 for title, pages in DOCUMENTS]
        keys = [item["id"] for item in items]
        versions = {item["id"]: item["revision"] for item in items}
        results = {}
        for method in methods:
            rows = []
            for question, doc, page in CASES:
                result = workspace.post("/api/query", {"knowledge": True, "keys": keys, "versions": versions,
                    "query": question, "method": method, "limit": 3, "generator": ""})
                hits = [result["sources"][str(h["index"])] for h in result["scores"][result["method"]]]
                expected = items[doc]["id"] if doc is not None else None
                row = {"question": question, "expected": DOCUMENTS[doc][0] if doc is not None else None,
                       "expectedPage": page, "actualMethod": result["method"],
                       "hits": [{"title": h["name"], "page": h["page"]} for h in hits],
                       "abstained": result["mode"] == "insufficient",
                       "warnings": result["warnings"]}
                if expected is not None:
                    row.update(top1=bool(hits and hits[0]["id"] == expected),
                               top3=any(h["id"] == expected for h in hits),
                               pageTop1=bool(hits and hits[0]["id"] == expected and hits[0]["page"] == page),
                               pageTop3=any(h["id"] == expected and h["page"] == page for h in hits))
                rows.append(row)
            positives = [r for r in rows if r["expected"] is not None]
            negatives = [r for r in rows if r["expected"] is None]
            available = all(r["actualMethod"] == method for r in rows)
            results[method] = {"methodAvailable": available, "answerable": len(positives), "unanswerable": len(negatives),
                **{key: sum(r[key] for r in positives) if available else None for key in ("top1", "top3", "pageTop1", "pageTop3")},
                "shownOnCorrectPage": sum(r["pageTop1"] and not r["abstained"] for r in positives) if available else None,
                "falseRefusals": sum(r["abstained"] for r in positives) if available else None,
                "falsePositives": sum(not r["abstained"] for r in negatives) if available else None, "cases": rows}
        return results


def main():
    parser = argparse.ArgumentParser(description="固定跨领域合成材料的隔离检索测试")
    parser.add_argument("--local", action="store_true", help="显式使用 11435/11434 的本机 BGE-M3")
    args = parser.parse_args()
    engine, methods, model_info = Offline(), ("bm25",), "未请求本机模型"
    if args.local:
        for port in (11435, 11434):
            client = Ollama(port)
            model, _ = client.models()
            if model:
                engine, methods, model_info = client, ("bm25", "vector", "hybrid"), f"{model} @ 127.0.0.1:{port}"
                break
        else:
            model_info = "两个本机端口均未检测到 BGE-M3；只运行 BM25"
    print(json.dumps({"model": model_info, "fixtureSha256": FIXTURE_SHA256, "documents": len(DOCUMENTS), "cases": len(CASES),
                      "results": run(engine, methods)}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
