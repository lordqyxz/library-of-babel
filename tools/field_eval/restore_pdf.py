"""One last retrieval pass before sealing. Only exact arXiv versions with a matching PDF stamp."""

import logging
import re
import time
from hashlib import sha256
from io import BytesIO
from itertools import islice
from urllib.request import Request

from pypdf import PdfReader

from lab import open_arxiv

from .protocol import folder, freeze, now, read, write


def restore(root):
    if (root / "source-lock.json").exists():
        raise ValueError("Already sealed")
    logging.getLogger("pypdf").setLevel(logging.ERROR)
    start = 0
    for group in read(root / "papers-candidates.json"):
        for item in group["items"]:
            url = item["url"]
            name = sha256(url.encode()).hexdigest()[:24]
            target = root / "cache" / "papers-text" / (name + ".json")
            if target.exists():
                continue
            key = url.removeprefix(open_arxiv._ABS)
            if not re.fullmatch(r"\d{4}\.\d{4,5}v\d+", key):
                raise ValueError()
            req = Request(
                "https://arxiv.org/pdf/" + key,
                headers={"User-Agent": "LibraryOfBabel/1.0", "Accept": "application/pdf"},
            )
            time.sleep(max(0, start + 3 - time.monotonic()))
            start = time.monotonic()
            try:
                with open_arxiv._opener.open(req, timeout=25) as result:
                    data = result.read(open_arxiv._MAX_PDF + 1)
                if not data.startswith(b"%PDF-") or len(data) > open_arxiv._MAX_PDF:
                    raise ValueError("outside limits")
                pdf = PdfReader(BytesIO(data), strict=False)
                pages = [(p.extract_text() or "")[:20000] for p in islice(pdf.pages, 24)]
                if not re.search("arXiv:" + r"\s*" + re.escape(key) + r"\b", pages[0]):
                    raise ValueError("no id stamp")
                write(target, dict(time=now(), key=url, value=pages))
                print(key, "confirmed", len(pages), flush=True)
            except Exception as exc:
                print(key, "abstract only", type(exc).__name__, flush=True)
                if getattr(exc, "code", None) == 429:
                    break


if __name__ == "__main__":
    import sys

    root = folder(sys.argv[1])
    freeze(root)
    restore(root)
