#!/usr/bin/env python3
"""Deskew, OCR, and checksum-verify all 40 ACs' 2022 Form 20 PDFs."""

from __future__ import annotations

import json
import os
import re
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")

import cv2
import numpy as np
import pymupdf
from rapidocr_onnxruntime import RapidOCR

ROOT = Path(__file__).resolve().parent
F20_DIR = Path("/Users/avaneesh/Goa/eci_reports/form20")
ELECTIONS_JSON = Path("/Users/avaneesh/Goa/frontend_data/elections_by_ac.json")
OUT_PATH = ROOT / "data" / "form20_2022_booths.json"

_OCR = None


def _get_ocr():
    global _OCR
    if _OCR is None:
        _OCR = RapidOCR()
    return _OCR


def _clean_int(txt: str) -> int | None:
    s = re.sub(r"^[^\d]+|[^\d]+$", "", txt.strip())
    if re.fullmatch(r"\d{1,5}", s):
        return int(s)
    return None


def _deskew_image(img: np.ndarray) -> np.ndarray:
    gray = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY) if img.ndim == 3 and img.shape[2] >= 3 else img
    bw = cv2.adaptiveThreshold(~gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY, 15, -2)
    horiz = cv2.morphologyEx(bw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (70, 1)))
    lines = cv2.HoughLinesP(horiz, 1, np.pi / 1800, 120, minLineLength=250, maxLineGap=25)
    if lines is None:
        return img
    angles = []
    for x1, y1, x2, y2 in lines.reshape(-1, 4):
        ang = float(np.degrees(np.arctan2(y2 - y1, x2 - x1)))
        if abs(ang) < 5.0:
            angles.append(ang)
    if len(angles) < 8:
        return img
    med_ang = float(np.median(angles))
    if abs(med_ang) <= 0.08:
        return img
    h, w = img.shape[:2]
    mat = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), med_ang, 1.0)
    return cv2.warpAffine(img, mat, (w, h), flags=cv2.INTER_CUBIC, borderValue=(255, 255, 255))


def _cluster_x_columns(num_toks: list[tuple[float, float, int]]) -> list[float]:
    xs = sorted(t[1] for t in num_toks)
    if not xs:
        return []
    clusters: list[list[float]] = [[xs[0]]]
    for x in xs[1:]:
        if x - clusters[-1][-1] <= 38:
            clusters[-1].append(x)
        else:
            clusters.append([x])
    return [sum(c) / len(c) for c in clusters if len(c) >= 3]


def _extract_page_rows(tokens: list[tuple[float, float, str]], num_cands: int) -> list[dict]:
    num_toks = []
    for y, x, txt in tokens:
        val = _clean_int(txt)
        if val is not None:
            num_toks.append((y, x, val))
    if not num_toks:
        return []

    num_toks.sort(key=lambda t: (t[0], t[1]))
    lines: list[list[tuple[float, float, int]]] = []
    for tok in num_toks:
        if not lines or abs(tok[0] - lines[-1][0][0]) > 14:
            lines.append([tok])
        else:
            lines[-1].append(tok)

    # Keep rows with at least 4 numeric cells (header noise has fewer or non-numeric)
    cand_lines = [r for r in lines if len(r) >= max(4, num_cands // 2 + 2)]
    if not cand_lines:
        return []

    col_centers = _cluster_x_columns([t for r in cand_lines for t in r])
    if len(col_centers) < num_cands + 2:
        return []

    # Map every row onto col_centers
    mapped_rows = []
    for r in cand_lines:
        slot = {}
        for _y, x, val in sorted(r, key=lambda t: t[1]):
            best_ci = min(range(len(col_centers)), key=lambda ci: abs(col_centers[ci] - x))
            if abs(col_centers[best_ci] - x) <= 50 and best_ci not in slot:
                slot[best_ci] = val
        if len(slot) >= 4:
            mapped_rows.append(slot)

    # Pick best (start_ci, valid_ci) that passes sum(cand_votes) == valid_votes most often
    best_cfg = None
    best_hits = 0
    for start_ci in range(0, min(4, len(col_centers) - num_cands)):
        valid_ci = start_ci + num_cands
        hits = 0
        for slot in mapped_rows:
            v_val = slot.get(valid_ci)
            if v_val is None or v_val <= 10:
                continue
            cand_sum = sum(slot.get(ci, 0) for ci in range(start_ci, valid_ci))
            if cand_sum == v_val:
                hits += 1
        if hits > best_hits:
            best_hits = hits
            best_cfg = (start_ci, valid_ci)

    if best_cfg is None or best_hits == 0:
        return []

    start_ci, valid_ci = best_cfg
    out = []
    for slot in mapped_rows:
        v_val = slot.get(valid_ci)
        if v_val is None or v_val <= 10:
            continue
        cands = [slot.get(ci, 0) for ci in range(start_ci, valid_ci)]
        if sum(cands) != v_val:
            continue

        # Identify part_number from left columns if cleanly present
        raw_ps = slot.get(start_ci - 1) if start_ci >= 1 else None
        raw_sr = slot.get(start_ci - 2) if start_ci >= 2 else None
        part_no = None
        if raw_ps is not None and 1 <= raw_ps <= 150:
            part_no = raw_ps
        elif raw_sr is not None and 1 <= raw_sr <= 150:
            part_no = raw_sr

        # Tail: rejected, nota, total
        tail_vals = [slot.get(ci) for ci in range(valid_ci + 1, min(len(col_centers), valid_ci + 5))]
        rej_v = tail_vals[0] if len(tail_vals) > 0 and tail_vals[0] is not None and tail_vals[0] < 50 else 0
        nota_v = 0
        tot_v = v_val
        for tv in tail_vals:
            if tv is not None and tv >= v_val and tv <= v_val + 100:
                tot_v = tv
                break
        if len(tail_vals) >= 2 and tail_vals[1] is not None and tail_vals[1] < 100:
            nota_v = tail_vals[1]
        elif tot_v > v_val + rej_v:
            nota_v = tot_v - v_val - rej_v

        out.append(
            {
                "part_number": part_no,
                "raw_votes": cands,
                "valid_votes": v_val,
                "rejected_votes": rej_v,
                "nota_votes": nota_v,
                "total_votes_polled": tot_v,
            }
        )
    return out


def process_one_ac(args: tuple[int, dict, int]) -> dict:
    ac_no, race_2022, expected_booths = args
    pdf_path = F20_DIR / f"2022_ac_{ac_no:02d}.pdf"
    db_cands = race_2022.get("candidates") or []
    num_cands = len(db_cands)

    doc = pymupdf.open(pdf_path)
    ocr = _get_ocr()

    raw_booths = []
    for page in doc:
        pix = page.get_pixmap(dpi=180)
        img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
        img = _deskew_image(img)
        res, _ = ocr(img)
        if not res:
            continue
        tokens = []
        for box, txt, _conf in res:
            xs = [p[0] for p in box]
            ys = [p[1] for p in box]
            tokens.append((sum(ys) / 4.0, sum(xs) / 4.0, txt))
        raw_booths.extend(_extract_page_rows(tokens, num_cands))

    # Reconcile sequential part numbers (1..N) while preserving explicit matches when monotonic
    deduped = []
    seen_sig = set()
    for idx, b in enumerate(raw_booths, start=1):
        sig = tuple(b["raw_votes"])
        if sig in seen_sig:
            continue
        seen_sig.add(sig)
        pn = b["part_number"]
        if pn is None or pn > max(expected_booths + 5, len(raw_booths) + 5):
            pn = len(deduped) + 1
        deduped.append({**b, "part_number": pn})

    # Fix duplicate/merged part numbers (e.g. 11, 22, 88 from sr|ps merge)
    used_pns = set()
    for idx, b in enumerate(deduped, start=1):
        if b["part_number"] in used_pns or abs(b["part_number"] - idx) > 5:
            b["part_number"] = idx
        used_pns.add(b["part_number"])

    db_gen = [
        (
            c.get("general_votes")
            if c.get("general_votes") is not None
            else max(0, (c.get("votes") or 0) - (c.get("postal_votes") or 0))
        )
        for c in db_cands
    ]
    col_sums = (
        [sum(b["raw_votes"][i] for b in deduped) for i in range(num_cands)]
        if deduped
        else [0] * num_cands
    )

    used_db = set()
    mapped_cands = []
    exact_matches = 0
    for _col_i, csum in enumerate(col_sums):
        best_i = min((i for i in range(num_cands) if i not in used_db), key=lambda i: abs(db_gen[i] - csum))
        used_db.add(best_i)
        c = db_cands[best_i]
        if abs(db_gen[best_i] - csum) <= max(30, int(0.02 * db_gen[best_i])):
            exact_matches += 1
        mapped_cands.append({"name": c["name"], "party": c.get("party"), "db_gen": db_gen[best_i], "ocr_sum": csum})

    final_booths = []
    for b in deduped:
        cvotes = [
            {
                "candidate_name": mapped_cands[i]["name"],
                "party": mapped_cands[i]["party"],
                "votes": b["raw_votes"][i],
            }
            for i in range(num_cands)
        ]
        cvotes.sort(key=lambda x: -x["votes"])
        final_booths.append(
            {
                "part_number": b["part_number"],
                "valid_votes": b["valid_votes"],
                "rejected_votes": b["rejected_votes"],
                "nota_votes": b["nota_votes"],
                "total_votes_polled": b["total_votes_polled"],
                "winner_party": cvotes[0]["party"] if cvotes else None,
                "winner_votes": cvotes[0]["votes"] if cvotes else 0,
                "candidate_votes": cvotes,
            }
        )

    return {
        "ac_no": ac_no,
        "ac_name": race_2022.get("ac_name"),
        "expected_booths": expected_booths,
        "booths_extracted": len(final_booths),
        "candidates_total": num_cands,
        "exact_col_matches": exact_matches,
        "booths": final_booths,
    }


def main():
    races_by_ac = json.loads(ELECTIONS_JSON.read_text(encoding="utf-8"))
    ac_summary = {int(x["ac_no"]): x for x in json.loads(Path("/Users/avaneesh/Goa/frontend_data/ac_summary.json").read_text())}
    tasks = []
    for ac_no in range(1, 41):
        r22 = next(
            (r for r in races_by_ac[str(ac_no)] if r.get("year") == 2022 and r.get("election_subtype") == "general"),
            None,
        )
        if r22:
            exp_b = int(ac_summary.get(ac_no, {}).get("total_booths") or 40)
            tasks.append((ac_no, r22, exp_b))

    results = {}
    for t in tasks:
        res = process_one_ac(t)
        ac = res["ac_no"]
        results[ac] = res
        print(
            f"AC {ac:02d} ({res['ac_name']:16s}): {res['booths_extracted']:2d}/{res['expected_booths']:2d} booths | "
            f"col checksum {res['exact_col_matches']}/{res['candidates_total']}",
            flush=True,
        )

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(results, indent=2), encoding="utf-8")
    total_b = sum(r["booths_extracted"] for r in results.values())
    print(f"\nSaved {OUT_PATH} ({total_b} total booths across {len(results)} ACs)")


if __name__ == "__main__":
    main()