"""Build config/hpo_annotations_subset.tsv from the public HPO annotation file (ADR P2-005).

    python scripts/build_hpo_subset.py --download     # fetches phenotype.hpoa and hp.obo into data/hpo_raw/

Keeps only phenotype annotations (aspect P, not negated) for a curated list of disease families relevant to the
hackathon scenarios. The rare matcher scores a patient's present-finding HPO set against this subset.
"""
from __future__ import annotations

import argparse
import re
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "hpo_raw"
OUT = ROOT / "config" / "hpo_annotations_subset.tsv"
BASE = "https://github.com/obophenotype/human-phenotype-ontology/releases/latest/download/"
FAMILIES = [
    "ehlers-danlos", "marfan", "loeys-dietz", "stickler", "osteogenesis imperfecta", "cutis laxa",
    "hemochromatosis", "wilson disease", "fabry", "gaucher", "glycogen storage disease ii", "pompe",
    "hypercholesterolemia, familial", "familial hypercholesterolemia", "breast-ovarian cancer", "lynch",
    "li-fraumeni", "von willebrand", "hypophosphatasia", "hereditary angioedema", "myopathy, statin",
]


def download() -> None:
    RAW.mkdir(parents=True, exist_ok=True)
    for name in ("phenotype.hpoa", "hp.obo"):
        urllib.request.urlretrieve(BASE + name, RAW / name)


def labels() -> dict[str, str]:
    out, cur = {}, None
    for line in (RAW / "hp.obo").read_text().splitlines():
        if line.startswith("id: HP:"):
            cur = line[4:].strip()
        elif line.startswith("name: ") and cur:
            out[cur] = line[6:].strip()
        elif line.startswith("[Term]"):
            cur = None
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--download", action="store_true")
    a = ap.parse_args()
    if a.download or not (RAW / "phenotype.hpoa").exists():
        download()
    names = labels()
    version = hpo_version = ""
    rows = []
    pat = re.compile("|".join(re.escape(f) for f in FAMILIES), re.I)
    for line in (RAW / "phenotype.hpoa").read_text().splitlines():
        if line.startswith("#version:"):
            version = line.split(":", 1)[1].strip()
        if line.startswith("#hpo-version:"):
            hpo_version = line.split(":", 1)[1].strip()
        if line.startswith("#") or line.startswith("database_id"):
            continue
        r = line.split("\t")
        if len(r) < 11 or r[10] != "P" or r[2] == "NOT" or not pat.search(r[1]):
            continue
        rows.append((r[0], r[1], r[3], names.get(r[3], "")))
    rows = sorted(set(rows))
    with open(OUT, "w") as f:
        f.write(f"# Subset of HPO phenotype.hpoa version {version} ({hpo_version}).\n")
        f.write("# Source: https://hpo.jax.org (Human Phenotype Ontology). Licence: https://hpo.jax.org/license "
                "(see ADR P2-005; requires human confirmation before shipping).\n")
        f.write("database_id\tdisease_name\thpo_id\thpo_label\n")
        for r in rows:
            f.write("\t".join(r) + "\n")
    print(f"wrote {OUT} ({len(rows)} annotations, {len({r[0] for r in rows})} diseases)")


if __name__ == "__main__":
    main()
