"""Build data/nhanes_2017_2020_adults.csv from the public CDC NHANES 2017-March 2020 pre-pandemic files.

Stand-in for the lab-action-datasets repo script of the same name (not available here; see ADR-006).
Public-domain US government data. One row per examined adult (RIDSTATR == 2, age >= 18).

Usage:  python scripts/build_nhanes_2017_2020.py [--download]
"""
from __future__ import annotations

import argparse
import json
import re
import html
import sys
import urllib.request
from pathlib import Path

import pandas as pd
import pyreadstat

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "nhanes_raw"
OUT = ROOT / "data" / "nhanes_2017_2020_adults.csv"
CODEBOOK = ROOT / "data" / "nhanes_codebook.json"
BASE = "https://wwwn.cdc.gov/Nchs/Data/Nhanes/Public/2017/DataFiles/"

FILES = {
    "P_DEMO": ["SEQN", "RIDSTATR", "RIAGENDR", "RIDAGEYR", "RIDRETH3", "RIDEXMON", "WTINTPRP", "WTMECPRP",
               "SDMVPSU", "SDMVSTRA"],
    "P_GHB": ["LBXGH"],
    "P_TCHOL": ["LBXTC", "LBDTCSI"],
    "P_HDL": ["LBDHDD", "LBDHDDSI"],
    "P_TRIGLY": ["WTSAFPRP", "LBXTR", "LBDTRSI", "LBDLDL", "LBDLDLSI", "LBDLDLM", "LBDLDMSI", "LBDLDLN", "LBDLDNSI"],
    "P_GLU": ["LBXGLU", "LBDGLUSI"],
    "P_BIOPRO": ["LBXSCR", "LBDSCRSI", "LBXSATSI"],
    "P_CBC": ["LBXWBCSI", "LBXHGB", "LBXPLTSI"],
    "P_HSCRP": ["LBXHSCRP", "LBDHRPLC"],
    "P_BPQ": ["BPQ020", "BPQ040A", "BPQ050A", "BPQ080", "BPQ090D", "BPQ100D"],
    "P_DIQ": ["DIQ010", "DIQ160", "DIQ050", "DIQ070"],
    "P_MCQ": ["MCQ366A", "MCQ366B", "MCQ366C", "MCQ366D"],
}
RX_FILE = "P_RXQ_RX"
RX_MISSING_DRUG = {"", "55555", "77777", "99999"}


def download() -> None:
    RAW.mkdir(parents=True, exist_ok=True)
    for name in [*FILES, RX_FILE]:
        for ext in ("xpt", "htm"):
            p = RAW / f"{name}.{ext}"
            if p.exists() and p.stat().st_size > 0:
                continue
            req = urllib.request.Request(BASE + f"{name}.{ext}", headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=120) as r:
                p.write_bytes(r.read())
            print("downloaded", p.name)


def read(name: str) -> tuple[pd.DataFrame, dict[str, str]]:
    df, meta = pyreadstat.read_xport(str(RAW / f"{name}.xpt"))
    df.columns = [c.upper() for c in df.columns]
    labels = {c.upper(): l for c, l in zip(meta.column_names, meta.column_labels)}
    # SAS XPT stores 0 as ~5.4e-79; snap those to exact zero.
    for c in df.select_dtypes("number").columns:
        df.loc[df[c].abs() < 1e-30, c] = 0.0
    return df, labels


def codebook_entries(name: str, variables: list[str]) -> dict[str, dict]:
    """Question text and value codes for each variable, parsed from the CDC codebook page."""
    text = (RAW / f"{name}.htm").read_text(encoding="latin-1")
    out = {}
    for var in variables:
        m = re.search(rf'id="{var}"', text, flags=re.I)
        if not m:
            out[var] = {}
            continue
        nxt = re.search(r'<div class="pagebreak">', text[m.end():])
        chunk = text[m.start(): m.end() + (nxt.start() if nxt else 6000)]
        flat = html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", chunk)))
        q = re.search(r"English Text:(.*?)(?:English Instructions:|Target:)", flat)
        label = re.search(r"SAS Label:(.*?)English Text:", flat)
        codes = {}
        for row in re.findall(r"<tr>(.*?)</tr>", chunk, flags=re.S):
            cells = [html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", c))).strip()
                     for c in re.findall(r"<td[^>]*>(.*?)</td>", row, flags=re.S)]
            if len(cells) >= 2 and cells[0]:
                codes[cells[0]] = cells[1]
        out[var] = {"label": label.group(1).strip() if label else None,
                    "question": q.group(1).strip() if q else None, "codes": codes}
    return out


def build() -> pd.DataFrame:
    demo, labels = read("P_DEMO")
    df = demo[FILES["P_DEMO"]].copy()
    all_labels = dict(labels)
    codebook = codebook_entries("P_DEMO", FILES["P_DEMO"])
    for name, cols in FILES.items():
        if name == "P_DEMO":
            continue
        part, lab = read(name)
        all_labels.update(lab)
        part = part[["SEQN", *cols]]
        df = df.merge(part, on="SEQN", how="left")
        codebook.update(codebook_entries(name, cols))

    rx, rx_labels = read(RX_FILE)
    all_labels.update(rx_labels)
    codebook.update(codebook_entries(RX_FILE, ["RXDUSE", "RXDDRUG", "RXDDRGID", "RXDDAYS", "RXDRSC1"]))
    rx["RXDDRUG"] = rx["RXDDRUG"].fillna("").astype(str).str.strip()
    use = rx.groupby("SEQN")["RXDUSE"].first().rename("RXDUSE")
    lists = {}
    for seqn, g in rx[~rx["RXDDRUG"].isin(RX_MISSING_DRUG)].groupby("SEQN"):
        items = []
        for _, r in g.iterrows():
            codes = [str(r[c]).strip() for c in ("RXDRSC1", "RXDRSC2", "RXDRSC3")
                     if isinstance(r[c], str) and r[c].strip() and r[c].strip() not in ("55555", "77777", "99999")]
            descs = [str(r[c]).strip() for c in ("RXDRSD1", "RXDRSD2", "RXDRSD3") if isinstance(r[c], str) and r[c].strip()]
            items.append({"drug": r["RXDDRUG"].lower(), "drug_id": str(r["RXDDRGID"] or "").strip(),
                          "days": None if pd.isna(r["RXDDAYS"]) else int(r["RXDDAYS"]),
                          "icd10": codes, "icd10_desc": descs})
        lists[seqn] = json.dumps(items, sort_keys=True)
    df = df.merge(use, left_on="SEQN", right_index=True, how="left")
    df["RX_LIST"] = df["SEQN"].map(lists)
    all_labels["RX_LIST"] = "Prescription medicines (JSON list built from P_RXQ_RX: drug, drug_id, days, icd10, icd10_desc)"

    df = df[(df["RIDSTATR"] == 2) & (df["RIDAGEYR"] >= 18)].copy()
    df["SEQN"] = df["SEQN"].astype(int)
    df = df.sort_values("SEQN").reset_index(drop=True)

    CODEBOOK.write_text(json.dumps(
        {c: {"label": all_labels.get(c), **codebook.get(c, {})} for c in df.columns}, indent=1, sort_keys=True))
    return df


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--download", action="store_true", help="fetch the XPT + codebook files from CDC first")
    args = ap.parse_args()
    if args.download or not (RAW / "P_DEMO.xpt").exists():
        download()
    df = build()
    df.to_csv(OUT, index=False)
    print(f"wrote {OUT} with {len(df)} adults and {len(df.columns)} columns")
    return 0


if __name__ == "__main__":
    sys.exit(main())
