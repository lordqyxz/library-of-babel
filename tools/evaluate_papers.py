"""Check a sealed full-paper cohort using version-pinned PDFs. No model or user database."""
import argparse
import hashlib
from pathlib import Path
import re
import sys
import time
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lab.importer import MAX_PDF_BYTES, read_pages
from lab.knowledge import _pages
from tools.evaluate_semantic import digest, read, sha

MODULES = ("paper_passages", "paper_review", "semantic_review", "semantic_topics", "semantic_transport",
           "active_review", "review", "ranking", "knowledge", "workspace", "importer")
TOPICS = ("physical", "embodied")


def fingerprint():
    return {name: sha((ROOT / "lab" / (name + ".py")).read_text(encoding="utf8")) for name in MODULES}


def group(data, key, phase):
    codes = [c for c in data["plan"]["order"][key][phase] if c not in data["excluded"]]
    return sorted(codes[:data["plan"]["pick"][phase]], key=lambda x: (data["sources"][x]["published"], x))


def manifest(path):
    data = read(path)
    assert digest({k: v for k, v in data.items() if k != "sha256"}) == data["sha256"]
    chosen = []
    for key in TOPICS:
        for phase in ("old", "later"):
            codes = group(data, key, phase)
            assert len(codes) == data["plan"]["pick"][phase]
            for code in codes:
                assert re.fullmatch(r"\d{4}\.\d{5}", code)
                source = data["sources"][code]
                assert source["url"] == "https://arxiv.org/abs/" + code + "v1"
                assert (source["published"][:10] <= data["plan"]["cutoff"]) == (phase == "old")
            chosen.extend(codes)
    assert len(set(chosen)) == len(chosen) and set(chosen) == set(data["sources"])
    return data


def load(data, cache, download=False):
    """The offline research corpus accepts up to 40 MiB per pinned PDF, including figures."""
    pages = {}
    for code, spec in data["sources"].items():
        path = cache / (code + ".pdf")
        if not path.exists() and download:
            url = "https://arxiv.org/pdf/" + code + "v1"
            try:
                with urlopen(Request(url, headers={"User-Agent": "Shiye/1.0 (public research archive)"}),
                             timeout=50) as response:
                    assert response.geturl() == url
                    raw = response.read(MAX_PDF_BYTES + 1)
            finally:
                time.sleep(3.1)
        else:
            if not path.is_file():
                raise FileNotFoundError(f"Missing {path}. Use --download to fetch pinned PDFs.")
            assert path.stat().st_size <= MAX_PDF_BYTES
            raw = path.read_bytes()
        assert len(raw) <= MAX_PDF_BYTES and hashlib.sha256(raw).hexdigest() == spec["pdfSha256"], code
        body = _pages("file", read_pages(path.name, raw))
        assert len(body) == spec["pageCount"] and sum(len(p["text"]) for p in body) == spec["chars"]
        assert digest(body) == spec["pagesSha256"], code
        if not path.exists():
            cache.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as output:
                output.write(raw)
        pages[code] = body
    return pages


def excerpt(pages, citation):
    code = citation["paper"]
    page = next(p["text"] for p in pages[code] if p["page"] == citation["page"])
    start, size = citation["start"], citation["length"]
    assert type(start) is int and type(size) is int and start >= 0 and 0 < size <= 1000
    text = page[start:start + size]
    assert len(text) == size and sha(text) == citation["sha256"]
    return text


def audit(data, pages, result):
    assert data["sha256"] == result["corpusSha256"]
    assert digest(result["baselines"]) == result["baselineSha256"]
    assert set(result["baselines"]) == {c for k in TOPICS for c in group(data, k, "old")}
    assert set(result["reviews"]) == {i for i, r in result["baselines"].items() if r["status"] == "ok"}
    changes = [k for k, v in fingerprint().items() if result["engine"][k] != v]
    if changes:
        print("Historical run, changed code:", changes)
    for key in TOPICS:
        for code in group(data, key, "old"):
            baseline = result["baselines"][code]
            if baseline["status"] != "ok":
                assert baseline["status"] in ("invalid", "abstain", "unavailable") and len(baseline) == 1
                continue
            assert all(baseline[k].strip() for k in ("statement", "observation", "falsifier"))
            assert baseline["statement"] != baseline["observation"]
            old, = baseline["evidence"]
            assert old["paper"] == code and excerpt(pages, old)
            review = result["reviews"][code]
            if review["status"] != "ok":
                assert review["status"] in ("invalid", "unavailable") and len(review) == 1
                continue
            assert review["impact"] in ("limit", "refute", "support", "insufficient")
            assert review["statement"].strip() and review["reason"].strip()
            assert (review["statement"] != baseline["statement"]) == (review["impact"] in ("limit", "refute"))
            refs = review["evidence"]
            assert refs or review["impact"] == "insufficient"
            assert len(refs) <= 2 and len(refs) == len({e["paper"] for e in refs})
            for ref in refs:
                assert ref["paper"] in group(data, key, "later") and excerpt(pages, ref)
    print("Verified PDF text, frozen predictions, review structure and all page coordinates.")
    print("Whether the later experiment actually tests the prediction requires human review.")


def main():
    if not __debug__:
        raise RuntimeError("Use Python without -O for verification.")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=ROOT / "docs" / "fixtures" / "papers-g.json")
    parser.add_argument("--audit", type=Path, default=ROOT / "docs" / "fixtures" / "papers-g-results.json")
    parser.add_argument("--cache", type=Path, default=ROOT / "tmp" / "papers-g")
    parser.add_argument("--download", action="store_true", help="Fetch missing v1 PDFs from arXiv")
    args = parser.parse_args()
    data = manifest(args.manifest)
    audit(data, load(data, args.cache, args.download), read(args.audit))


if __name__ == "__main__":
    main()
