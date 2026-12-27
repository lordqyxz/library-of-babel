"""Expand chronological source coverage without choosing outcomes or pairing findings."""

import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlencode

from .collect import articles, cached, news

EXTRA = (
    ('all:"robotic grasping" AND all:"warehouse"', 'all:"picking" AND all:"unseen objects" AND all:robot'),
    (
        'all:"language" AND all:"object search" AND all:robot',
        'all:"open-vocabulary" AND all:"object goal navigation"',
    ),
    (
        'all:"policy transfer" AND all:"robots" AND submittedDate:[201801010000 TO 202412312359]',
        'all:"between robots" AND all:transfer AND submittedDate:[201801010000 TO 202412312359]',
        'all:"cross-domain" AND all:robot AND all:imitation AND submittedDate:[201801010000 TO 202412312359]',
        'all:"different embodiments" AND all:robot AND submittedDate:[201801010000 TO 202412312359]',
        'all:"multi-robot" AND all:manipulation AND all:learning AND submittedDate:[201801010000 TO 202412312359]',
    ),
)
TERMS = (
    ("warehouse robots", "robot grasp", "picking robots", "grippers"),
    ("robot navigation", "object search robot", "robot find objects", "language robot navigation"),
    ("robot skills", "robot learning", "teaching robots", "robots manipulation"),
)
YEAR = (2024, 2025, 2023, 2026, 2022, 2021, 2020, 2019, 2018)
ARCHIVE = tuple(
    tuple(f"{year}|{q}" for year in YEAR for q in qs[: (4 if year in (2024, 2025, 2023, 2026) else 2)])
    for qs in TERMS
)


def dated(query):
    year, term = query.split("|")
    params = {
        "keyword": term,
        "publication_date_start": year + "-01-01",
        "field_publication_date_end": year + "-12-31",
    }
    parser = news._Results()
    parser.feed(news._html(news._SITE + "/search?" + urlencode(params)))
    parser.close()
    return list(parser.rows.values())


def expand(root):
    def run(kind, queries, func):
        for q in queries:
            result = cached(root, kind, q, func)
            print(kind, q, len(result), flush=True)
            if kind == "news":
                time.sleep(0.5)

    with ThreadPoolExecutor(2) as pool:
        a = pool.submit(run, "news", [q for group in zip(*ARCHIVE) for q in group], dated)
        b = pool.submit(run, "papers", [q for qs in EXTRA[::-1] for q in qs], articles)
        a.result()
        b.result()


if __name__ == "__main__":
    import sys

    from .protocol import folder, freeze

    root = folder(sys.argv[1])
    freeze(root)
    expand(root)
