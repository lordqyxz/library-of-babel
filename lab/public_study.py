"""Versioned public research without a knowledge-library or QA context."""

import json
import re
from datetime import datetime, timezone
from threading import RLock

from . import kernel, study_comparison
from .domain_study import MODEL, Reader

_progress_lock = RLock()
_PHASES = frozenset(("search", "synthesis", "review"))


def _snapshot(service):
    value = getattr(service, "_public_study_progress", None)
    return dict(value) if isinstance(value, dict) else None


def _id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{32}", value):
        raise ValueError("研究编号无效。")
    return value


def history(service, study_id):
    study_id = _id(study_id)
    with _progress_lock:
        result = service.history("public", study_id)
        active = _snapshot(service)
        if active and active["studyId"] == study_id:
            result["progress"] = active
        return result


def recent(service):
    with _progress_lock:
        with service.ws.store._db() as db:
            rows = db.execute(
                "SELECT s.turn_id, s.body FROM kb_syntheses s "
                "WHERE s.thread_id='public' AND s.version=(SELECT MAX(t.version) "
                "FROM kb_syntheses t WHERE t.thread_id=s.thread_id AND t.turn_id=s.turn_id) "
                "ORDER BY s.rowid DESC LIMIT 30"
            ).fetchall()
        active = _snapshot(service)
    studies = []
    for study_id, body in rows:
        study = json.loads(body)
        studies.append(
            dict(
                studyId=study_id,
                question=study["question"],
                version=study["version"],
                created=study["created"],
            )
        )
    result = {"recent": studies}
    if active:
        result["active"] = active
    return result


def run(service, data):
    if not isinstance(data, dict) or set(data) - {"compareVersion"} != {
        "studyId",
        "question",
        "expectedVersion",
        "generator",
        "cloudConfirmed",
    }:
        raise ValueError("公开研究参数无效。")
    study_id = _id(data["studyId"])
    question, version = data["question"], data["expectedVersion"]
    if not isinstance(question, str) or not question.strip() or len(question) > 400:
        raise ValueError("请输入 1 至 400 字的问题。")
    question = question.strip()
    if type(version) is not int or version < 0:
        raise ValueError("研究版本无效。")
    if data["cloudConfirmed"] is not True or data["generator"] != MODEL:
        raise ValueError("请先选择拾页的 OpenAI Terra 并同意联网研究。")
    old = history(service, study_id)["history"]
    if len(old) != version:
        raise ValueError("研究版本已变化，请刷新。")
    if old and old[0]["question"] != question:
        raise ValueError("研究问题已固定，请新建研究。")
    previous = study_comparison.requested_previous(old, data)
    backend = service.backend(data)
    engine = kernel.current_kernel()
    reader = Reader({})
    active = True

    def progress(phase):
        if phase in _PHASES:
            with _progress_lock:
                if active:
                    service._public_study_progress = {"studyId": study_id, "phase": phase}

    reader.progress = progress
    progress("search")
    try:
        study = reader.study(question, backend, engine, **({"previous": previous} if previous else {}))
        if "compareVersion" in data:
            study["comparedVersion"] = previous["version"]
        study.update(
            question=question,
            version=version + 1,
            created=datetime.now(timezone.utc).isoformat(),
            model=MODEL,
            kernel=engine,
        )
        with _progress_lock:
            with service.ws.store._db(write=True) as db:
                if (
                    db.execute(
                        "SELECT COUNT(*) FROM kb_syntheses WHERE thread_id=? AND turn_id=?",
                        ("public", study_id),
                    ).fetchone()[0]
                    != version
                ):
                    raise ValueError("研究版本已变化，请刷新。")
                db.execute(
                    "INSERT INTO kb_syntheses VALUES (?,?,?,?)",
                    ("public", study_id, version + 1, json.dumps(study, ensure_ascii=False)),
                )
            active = False
            service._public_study_progress = None
        return {
            "history": old + [study_comparison.present(study, previous)],
            "_summary": f"第 {version + 1} 版，保留 {study['metrics']['kept']} 条有据判断。",
        }
    finally:
        with _progress_lock:
            active = False
            service._public_study_progress = None
