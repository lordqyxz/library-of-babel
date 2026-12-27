"""Inspect anonymous answers or arbitrary parts of their actual receipt text, without opening the key."""

import argparse
import re

from .blind import get_packet
from .protocol import folder, read


def show(item, code="", location="", words="", width=185):
    if item.get("missing"):
        print("缺稿")
        return
    if not code:
        print("旧答\n" + item["old"] + "\n更新\n" + item["new"])
        print("已读", " ".join(item["sources"]))
        return
    ids = item["sources"].keys() if code == "*" else code.split(",")
    for k in ids:
        if k not in item["sources"]:
            print(k, "无阅读回执")
            continue
        row = item["sources"][k]
        print(k, row["title"][:83], row["length"], " ".join(row["passages"])[:95])
        if not location and not words:
            continue
        for key, group in row["passages"].items():
            if location and location != "*" and key not in location.split(","):
                continue
            for receipt in group:
                text = " ".join(receipt["text"].split())
                if not words:
                    print(key, text)
                    continue
                end = 0
                for m in re.finditer(words, text, re.I):
                    if m.start() < end:
                        continue
                    end = m.end() + width
                    print(key, text[max(0, m.start() - width) : end])


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("run")
    cli.add_argument("key", nargs="?")
    cli.add_argument("id", nargs="?", default="")
    cli.add_argument("--where", default="")
    cli.add_argument("--words", default="")
    cli.add_argument("--width", type=int, default=185)
    args = cli.parse_args()
    root = folder(args.run)
    if not args.key:
        print(" ".join(read(root / "blind-lock.json")["order"]))
    else:
        show(get_packet(root, args.key), args.id, args.where, args.words, args.width)


if __name__ == "__main__":
    main()
