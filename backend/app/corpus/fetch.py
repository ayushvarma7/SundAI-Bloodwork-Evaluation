"""Download open-access PDFs for the evidence papers into the paper library.

Usage:  uv run python -m app.corpus.fetch      (then: uv run python -m app.corpus.build_index)

Source list: evidence/papers.csv (PubMed-verified, one row per paper, with rule_ids) plus any papers already in
corpus/manifest.json. PMIDs are mapped to PMCIDs with the NCBI ID converter; PDFs come from the PMC Open Access
dataset on AWS (s3://pmc-oa-opendata, public, no credentials). Papers without open-access full text fall back to
their PubMed abstract (Europe PMC REST), rendered as an "ABSTRACT ONLY" document so their rules still cite them. The manifest is rewritten with title / year / journal / rule_ids so the library shows real metadata.
"""
from __future__ import annotations

import csv
import json
import logging
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

from ..config import REPO_DIR, settings

log = logging.getLogger("fetch")
IDCONV = "https://www.ncbi.nlm.nih.gov/pmc/utils/idconv/v1.0/"
EUROPEPMC = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
MIN_ABSTRACT_WORDS = 40
BUCKET = "https://pmc-oa-opendata.s3.amazonaws.com"
EVIDENCE_CSV = REPO_DIR / "evidence" / "papers.csv"
MAX_BYTES = 40 * 1024 * 1024
UA = {"User-Agent": "bloodwork-evidence-fetch/1.0"}


def _get(url: str, timeout: int = 60) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return r.read(MAX_BYTES + 1)


def evidence_papers() -> list[dict]:
    if not EVIDENCE_CSV.exists():
        return []
    out = []
    for r in csv.DictReader(open(EVIDENCE_CSV, newline="")):
        if not r.get("pmid"):
            continue
        rules = [x for x in r["rule_ids"].split(";") if x and x == x.upper() and not x.startswith(("GRADER", "E2"))]
        out.append({"pmid": r["pmid"], "title": r["title"].rstrip("."), "year": int(r["year"]) if r["year"].isdigit() else None,
                    "journal": r["journal"], "rule_ids": rules, "doi": r.get("doi") or None})
    return out


def pmcids_for(pmids: list[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for i in range(0, len(pmids), 150):
        q = urllib.parse.urlencode({"ids": ",".join(pmids[i:i + 150]), "format": "json", "tool": "bloodwork-evidence"})
        for rec in json.loads(_get(f"{IDCONV}?{q}"))["records"]:
            if rec.get("pmcid"):
                out[str(rec.get("pmid") or rec.get("requested-id"))] = rec["pmcid"]
    return out


def bucket_key(pmcid: str, ext: str) -> str | None:
    """Newest-version main-article key with this extension (pdf, txt) for a PMCID in the open-data bucket."""
    xml = _get(f"{BUCKET}/?list-type=2&prefix={urllib.parse.quote(pmcid + '.')}&max-keys=1000")
    ns = {"s3": "http://s3.amazonaws.com/doc/2006-03-01/"}
    keys = [k.text for k in ET.fromstring(xml).findall(".//s3:Key", ns)]
    main = [k for k in keys if re.fullmatch(rf"{pmcid}\.(\d+)/{pmcid}\.\1\.{ext}", k)]
    return max(main, key=lambda k: int(k.split("/")[0].split(".")[1])) if main else None


def _pdf_escape(t: str) -> str:
    t = t.encode("latin-1", "replace").decode("latin-1")
    return t.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def text_to_pdf(text: str, header: str) -> bytes:
    """Minimal text-only PDF (Helvetica 10pt, wrapped) so the indexer can read full text that has no PDF."""
    import textwrap
    lines: list[str] = []
    for para in [header, ""] + text.splitlines():
        lines += textwrap.wrap(para, 95) or [""]
    pages = [lines[i:i + 60] for i in range(0, len(lines), 60)] or [[""]]
    objs: list[str] = ["<< /Type /Catalog /Pages 2 0 R >>", "",
                       "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for pg in pages:
        body = "BT /F1 10 Tf 12 TL 50 760 Td " + " ".join(f"({_pdf_escape(l)}) '" for l in pg) + " ET"
        objs.append(f"<< /Length {len(body.encode('latin-1'))} >>\nstream\n{body}\nendstream")
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {len(objs)} 0 R "
                    f"/Resources << /Font << /F1 3 0 R >> >> >>")
        kids.append(f"{len(objs)} 0 R")
    objs[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>"
    out, offsets = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{o:010d} 00000 n \n" for o in offsets).encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return out


def abstract_for(pmid: str) -> dict | None:
    """PubMed abstract + metadata from Europe PMC (free for every PubMed record, open access or not)."""
    q = urllib.parse.urlencode({"query": f"EXT_ID:{pmid} AND SRC:MED", "resultType": "core", "format": "json"})
    res = json.loads(_get(f"{EUROPEPMC}?{q}", timeout=30))["resultList"]["result"]
    if not res:
        return None
    text = re.sub(r"<[^>]+>", " ", res[0].get("abstractText") or "")
    text = re.sub(r"\s+", " ", text).strip()
    return {"abstract": text, "authors": res[0].get("authorString", ""),
            "citation": f"{res[0].get('journalTitle', '')} {res[0].get('pubYear', '')}".strip()}


def main() -> dict:
    settings.papers_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = settings.manifest_file
    old = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    entries: dict[str, dict] = {}
    abstracts: dict[str, dict] = {}                       # doc_id -> entry for abstract-only documents
    for p in old.get("papers", []):
        if p.get("pmcid"):
            entries[p["pmcid"]] = dict(p)
        elif p.get("rendering") == "abstract" and (settings.papers_dir / p["file"]).exists():
            abstracts[p["doc_id"]] = dict(p)

    papers = evidence_papers()
    ids = pmcids_for([p["pmid"] for p in papers]) if papers else {}
    for p in papers:
        pmc = ids.get(p["pmid"])
        if not pmc:
            continue
        e = entries.get(pmc, {})
        rules = sorted(set(e.get("rule_ids", [])) | set(p["rule_ids"]))
        entries[pmc] = {"file": f"{pmc}.pdf", "doc_id": pmc, "pmcid": pmc, "pmid": p["pmid"], "year": p["year"],
                        "journal": p["journal"], "title": p["title"], "rule_ids": rules}

    got, skipped = [], []
    for pmc, e in sorted(entries.items()):
        dest = settings.papers_dir / e["file"]
        if dest.exists() and dest.stat().st_size > 1000:
            got.append(pmc)
            continue
        try:
            key = bucket_key(pmc, "pdf")
            if key:
                data = _get(f"{BUCKET}/{key}", timeout=120)
                if not data.startswith(b"%PDF") or len(data) > MAX_BYTES:
                    skipped.append((pmc, "not a PDF or too large"))
                    continue
            else:
                tkey = bucket_key(pmc, "txt")
                if not tkey:
                    skipped.append((pmc, "not in the PMC open-access dataset"))
                    continue
                text = _get(f"{BUCKET}/{tkey}", timeout=120).decode("utf-8", "replace")
                link = f"https://pmc.ncbi.nlm.nih.gov/articles/{pmc}/"
                data = text_to_pdf(text, f"{e.get('title', pmc)}. Full text from the PMC Open Access dataset, "
                                         f"rendered as plain text without figures. Original article: {link}")
                e["rendering"] = "text"
            dest.write_bytes(data)
            got.append(pmc)
            log.info("downloaded %s (%d KB)", pmc, len(data) // 1024)
        except Exception as ex:  # network hiccup: skip, never crash startup
            skipped.append((pmc, str(ex)[:80]))

    # Abstract fallback: every evidence paper without open-access full text in the library
    covered = {entries[pmc].get("pmid") for pmc in got}
    for p in papers:
        if p["pmid"] in covered:
            continue
        doc_id = f"PMID{p['pmid']}"
        dest = settings.papers_dir / f"{doc_id}.pdf"
        e = {"file": dest.name, "doc_id": doc_id, "pmcid": None, "pmid": p["pmid"], "year": p["year"],
             "journal": p["journal"], "title": f"[Abstract] {p['title']}", "rule_ids": p["rule_ids"],
             "rendering": "abstract"}
        if not (dest.exists() and dest.stat().st_size > 500):
            try:
                a = abstract_for(p["pmid"])
            except Exception as ex:
                skipped.append((doc_id, f"abstract lookup failed: {str(ex)[:60]}"))
                continue
            if not a or len(a["abstract"].split()) < MIN_ABSTRACT_WORDS:
                skipped.append((doc_id, "no usable abstract"))
                continue
            header = (f"{p['title']}. {a['authors']} {a['citation']}. PMID {p['pmid']}. ABSTRACT ONLY: the full "
                      f"text is not open access. Source: https://pubmed.ncbi.nlm.nih.gov/{p['pmid']}/")
            dest.write_bytes(text_to_pdf(a["abstract"], header))
            log.info("abstract %s", doc_id)
        abstracts[doc_id] = {**abstracts.get(doc_id, {}), **e,
                             "rule_ids": sorted(set(abstracts.get(doc_id, {}).get("rule_ids", [])) | set(p["rule_ids"]))}

    keep = [entries[p] for p in sorted(got)] + [abstracts[d] for d in sorted(abstracts)]
    manifest_path.write_text(json.dumps({
        "_comment": "Generated by app.corpus.fetch from evidence/papers.csv (open-access PDFs from the PMC Open Access "
                    "dataset). Only 'file' is required; rule_ids link papers to rules/rule_table.csv.",
        "papers": keep}, indent=1) + "\n")
    print(f"library: {len(got)} open-access full texts + {len(abstracts)} abstract-only documents; skipped {len(skipped)}")
    for pmc, why in skipped:
        print(f"  skipped {pmc}: {why}")
    return {"downloaded": got, "skipped": skipped}


def library_is_empty() -> bool:
    return not any(settings.papers_dir.glob("*.pdf")) if settings.papers_dir.exists() else True


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    main()
