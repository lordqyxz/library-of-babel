"""Commit the input corpus with no grades, generated interpretations or document pairings."""

import random
from hashlib import sha256

from .collect import exclusions, tags, window
from .protocol import digest, folder, freeze, now, read, write


def field(root):
    rows = []
    seen = exclusions(root)
    for file, kind in [
        ("papers-candidates", "papers"),
        ("news-candidates", "news"),
        ("press", "news"),
        ("more", "news"),
    ]:
        for group in read(root / (file + ".json")):
            for row in group["items"]:
                if tags(row) & seen:
                    raise ValueError("Previous or repeated material in field")
                seen.update(tags(row))
                id_hash = sha256(row["url"].encode()).hexdigest()[:24]
                path = root / "cache" / (kind + "-text") / (id_hash + ".json")
                data = read(path) if path.is_file() else {}
                if data and data["key"] != row["url"]:
                    raise ValueError
                text = data.get("value")
                if kind == "papers":
                    row["body"] = [row["text"]]
                    row["pages"] = text or []
                elif "body" not in row:
                    if not text:
                        continue
                    row["body"] = [s for s in text.split("\n\n") if s.strip()]
                if window(row) != group["period"] or not row["body"]:
                    raise ValueError
                if kind == "news":
                    row["text"] = row["text"] or row["body"][0]
                rows.append(dict(**row, period=window(row), kind=kind))
    random.Random(71229).shuffle(rows)
    for i, row in enumerate(rows, 1):
        row["id"] = "S" + str(i)
    return rows


def snapshot(root):
    contract = freeze(root)
    target = root / "field.json"
    stamp = root / "source-lock.json"
    if not stamp.exists():
        data = field(root)
        if not target.exists():
            write(target, data)
        if read(target) != data:
            raise ValueError("Corpus changed partway through freeze")
        write(
            stamp,
            dict(
                contract=contract,
                created=now(),
                data=digest(target),
                excluded=digest(root / "exclusions.json"),
            ),
        )
    lock = read(stamp)
    if (
        lock["contract"] != contract
        or lock["data"] != digest(target)
        or lock["excluded"] != digest(root / "exclusions.json")
    ):
        raise ValueError("Input drift")
    return read(target)


def stats(rows):
    for i in (0, 1):
        subset = [x for x in rows if x["period"] == i]
        print(
            "period",
            i,
            "rows",
            len(subset),
            "papers",
            sum(r["kind"] == "papers" for r in subset),
            "pdf",
            sum(bool(r.get("pages")) for r in subset),
            "news",
            sum(r["kind"] == "news" for r in subset),
        )


if __name__ == "__main__":
    import sys

    stats(snapshot(folder(sys.argv[1])))
