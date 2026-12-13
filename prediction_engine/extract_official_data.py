#!/usr/bin/env python3
"""Extract verified official datasets into normalized JSON/GeoJSON for the 2027 Goa Prediction Engine.

Sources parsed:
1. Goa Vidhan Sabha official MLA roster (`gvs_mlas.html`) -> `current_mlas_2026.json`
2. CEO Goa Polling Station Voter Count (`ceo_ps_count.html`, Draft Roll 2027) -> `polling_stations_2027_draft.json`
3. DataMeet India_AC shapefile (`India_AC.shp/.dbf`) -> `goa_ac_boundaries.geojson` + adjacency graph
4. MyNeta / ADR Goa 2012, 2017, 2022 candidate affidavits -> `myneta_candidates.json`
"""

from __future__ import annotations

import html as html_lib
import json
import re
import struct
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RAW_DIR = ROOT / "raw"
OUT_DIR = ROOT / "data"
SCRATCH_DIR = Path("/Users/avaneesh/.gemini/antigravity/brain/fb9243b6-cc55-4f18-9133-0138771f6718/scratch")

PARTY_FULL_TO_CODE = {
    "BHARATIYA JANATA PARTY": "BJP",
    "INDIAN NATIONAL CONGRESS": "INC",
    "MAHARASHTRAWADI GOMANTAK PARTY": "MGP",
    "MAHARASHTRAWADI GOMANTAK": "MGP",
    "AAM AADMI PARTY": "AAP",
    "GOA FORWARD PARTY": "GFP",
    "REVOLUTIONARY GOANS PARTY": "RGP",
    "SHIV SENA": "SHS",
    "NATIONALIST CONGRESS PARTY": "NCP",
    "ALL INDIA TRINAMOOL CONGRESS": "AITC",
    "INDEPENDENT": "IND",
}

AC_NAME_TO_NO = {
    "MANDREM": 1, "PERNEM": 2, "BICHOLIM": 3, "TIVIM": 4, "MAPUSA": 5,
    "SIOLIM": 6, "SALIGAO": 7, "CALANGUTE": 8, "PORVORIM": 9, "ALDONA": 10,
    "PANAJI": 11, "TALEIGAO": 12, "ST CRUZ": 13, "ST. CRUZ": 13, "SANTA CRUZ": 13,
    "ST ANDRE": 14, "ST. ANDRE": 14, "CUMBARJUA": 15, "MAEM": 16, "SANQUELIM": 17,
    "PORIEM": 18, "VALPOI": 19, "PRIOL": 20, "PONDA": 21, "SIRODA": 22, "SHIRODA": 22,
    "MARCAIM": 23, "MORMUGAO": 24, "VASCO DA GAMA": 25, "VASCO-DA-GAMA": 25,
    "DABOLIM": 26, "CORTALIM": 27, "CARTOLIM": 27, "NUVEM": 28, "CURTORIM": 29,
    "FATORDA": 30, "MARGAO": 31, "BENAULIM": 32, "NAVELIM": 33, "CUNCOLIM": 34,
    "VELIM": 35, "QUEPEM": 36, "CURCHOREM": 37, "SANVORDEM": 38, "SANGUEM": 39,
    "CANACONA": 40,
}


def norm_ac_key(name: str) -> str:
    s = re.sub(r"\(SC\)|\(ST\)", "", name or "", flags=re.I)
    s = re.sub(r"[^A-Z0-9 ]", " ", s.upper())
    return re.sub(r"\s+", " ", s).strip()


def norm_party(raw: str) -> str:
    up = re.sub(r"\s+", " ", (raw or "").strip().upper())
    if up in PARTY_FULL_TO_CODE:
        return PARTY_FULL_TO_CODE[up]
    if up in {"BJP", "INC", "MGP", "AAP", "GFP", "RGP", "SHS", "NCP", "AITC", "IND"}:
        return up
    if "REVOLUTIONARY GOANS" in up:
        return "RGP"
    if "SHIV SENA" in up or "SHIVSENA" in up:
        return "SHS"
    if "TRINAMOOL" in up:
        return "AITC"
    if "GOA FORWARD" in up:
        return "GFP"
    if "MAHARASHTRAWADI" in up or up == "MAG":
        return "MGP"
    if "AAM AADMI" in up:
        return "AAP"
    if "CONGRESS" in up and "NATIONALIST" not in up:
        return "INC"
    if "NATIONALIST CONGRESS" in up:
        return "NCP"
    return "OTH"


def extract_current_mlas() -> dict[int, dict]:
    gvs = (SCRATCH_DIR / "gvs_mlas.html").read_text("utf-8", "ignore")
    idx = gvs.find('id="A"')
    sub = gvs[idx:] if idx != -1 else gvs

    records: dict[int, dict] = {}
    blocks = re.findall(r'<div class="mla-info-box">(.*?)(?=<div class="mla-info-box">|<footer|$)', sub, re.S)
    for b in blocks:
        name_m = re.search(r"<h4>(.*?)</h4>", b, re.S)
        ac_m = re.search(r'<div class="sub-info-bx">\s*<p>(.*?)</p>\s*<span>(.*?)</span>', b, re.S)
        if not (name_m and ac_m):
            continue
        name = html_lib.unescape(re.sub(r"\s+", " ", name_m.group(1)).strip())
        ac_raw = html_lib.unescape(re.sub(r"\s+", " ", ac_m.group(1)).strip())
        party_raw = html_lib.unescape(re.sub(r"\s+", " ", ac_m.group(2)).strip())
        ac_no = AC_NAME_TO_NO.get(norm_ac_key(ac_raw))
        if not ac_no:
            continue

        note_m = re.search(r"The MLA[^<]+passed away[^<]+", b, re.S)
        if note_m:
            records[ac_no] = {
                "ac_no": ac_no,
                "ac_name": ac_raw,
                "current_mla": None,
                "former_2022_mla": name,
                "current_party": "VACANT",
                "former_party": norm_party(party_raw),
                "status": "VACANT_EXPIRED",
                "vacancy_note": re.sub(r"\s+", " ", note_m.group(0)).strip(),
                "source": "goavidhansabha.gov.in/mlas.php (updated 2026-12-12)",
            }
        else:
            records[ac_no] = {
                "ac_no": ac_no,
                "ac_name": ac_raw,
                "current_mla": name,
                "current_party": norm_party(party_raw),
                "current_party_full": party_raw,
                "status": "ACTIVE",
                "source": "goavidhansabha.gov.in/mlas.php (updated 2026-12-12)",
            }

    return dict(sorted(records.items()))


def extract_polling_stations() -> list[dict]:
    h = (SCRATCH_DIR / "ceo_ps_count.html").read_text("utf-8", "ignore")
    rows = re.findall(r"<tr[^>]*>(.*?)</tr>", h, re.S)
    stations = []
    for r in rows:
        tds = [
            html_lib.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", td)).strip())
            for td in re.findall(r"<td[^>]*>(.*?)</td>", r, re.S)
        ]
        if len(tds) < 9:
            continue
        pub_date, ac_label, part_str, ps_name, _ac_part, male, female, third, total = tds[:9]
        if pub_date != "Draft Roll 2027":
            continue
        m_ac = re.match(r"(\d+)\s*-\s*(.+)", ac_label)
        if not m_ac or not part_str.isdigit():
            continue
        m_val = int(re.sub(r"[^\d]", "", male) or 0)
        f_val = int(re.sub(r"[^\d]", "", female) or 0)
        t_val = int(re.sub(r"[^\d]", "", third) or 0)
        tot_val = int(re.sub(r"[^\d]", "", total) or 0)
        if tot_val != m_val + f_val + t_val and m_val + f_val + t_val > 0:
            tot_val = m_val + f_val + t_val
        stations.append(
            {
                "ac_no": int(m_ac.group(1)),
                "ac_name": m_ac.group(2).strip(),
                "part_number": int(part_str),
                "booth_id": f"{int(m_ac.group(1))}-{int(part_str)}",
                "ps_name": ps_name,
                "draft_2027_male": m_val,
                "draft_2027_female": f_val,
                "draft_2027_third": t_val,
                "draft_2027_total": tot_val,
            }
        )
    stations.sort(key=lambda x: (x["ac_no"], x["part_number"]))
    return stations


def _signed_area(ring: list[list[float]]) -> float:
    area = 0.0
    for i in range(len(ring) - 1):
        x1, y1 = ring[i]
        x2, y2 = ring[i + 1]
        area += (x1 * y2) - (x2 * y1)
    return area / 2.0


def extract_goa_geojson() -> dict:
    shp_dir = RAW_DIR / "datameet"
    dbf = (shp_dir / "India_AC.dbf").read_bytes()
    shp = (shp_dir / "India_AC.shp").read_bytes()
    shx = (shp_dir / "India_AC.shx").read_bytes()

    num_rec, hdr_len, rec_len = struct.unpack("<IHH", dbf[4:12])
    pos = 32
    fields = []
    while pos < hdr_len - 1 and dbf[pos] != 0x0D:
        name = dbf[pos:pos + 11].split(b"\x00")[0].decode("ascii", "ignore")
        flen = dbf[pos + 16]
        fields.append((name, flen))
        pos += 32

    features_by_ac: dict[int, list] = defaultdict(list)
    props_by_ac: dict[int, dict] = {}

    offset = hdr_len
    for i in range(num_rec):
        rec = dbf[offset:offset + rec_len]
        offset += rec_len
        if rec[0:1] == b"*":
            continue
        row = {}
        p = 1
        for name, flen in fields:
            row[name] = rec[p:p + flen].decode("latin1", "ignore").strip()
            p += flen
        if str(row.get("ST_NAME", "")).upper() != "GOA" and str(row.get("ST_CODE", "")) != "30":
            continue

        ac_no = int(float(row.get("AC_NO") or 0))
        if ac_no <= 0:
            continue

        shx_off = 100 + i * 8
        rec_word_off, _rec_word_len = struct.unpack(">II", shx[shx_off:shx_off + 8])
        byte_off = rec_word_off * 2 + 8  # skip 8-byte record header
        shape_type = struct.unpack("<i", shp[byte_off:byte_off + 4])[0]
        if shape_type not in (5, 15, 25):  # Polygon types
            continue

        num_parts, num_points = struct.unpack("<ii", shp[byte_off + 36:byte_off + 44])
        parts = list(struct.unpack(f"<{num_parts}i", shp[byte_off + 44:byte_off + 44 + 4 * num_parts]))
        pts_start = byte_off + 44 + 4 * num_parts
        pts = [
            list(struct.unpack("<dd", shp[pts_start + k * 16:pts_start + (k + 1) * 16]))
            for k in range(num_points)
        ]

        rings = []
        for idx, start in enumerate(parts):
            end = parts[idx + 1] if idx + 1 < len(parts) else num_points
            ring = [[round(x, 6), round(y, 6)] for x, y in pts[start:end]]
            if ring and ring[0] != ring[-1]:
                ring.append(ring[0])
            if len(ring) >= 4:
                rings.append(ring)

        # Group outer rings (clockwise in shapefile => negative signed area in lon/lat) with holes
        outers = []
        holes = []
        for ring in rings:
            if _signed_area(ring) <= 0:
                outers.append([ring])
            else:
                holes.append(ring)
        if not outers and holes:
            outers = [[h] for h in holes]
            holes = []
        for h in holes:
            outers[0].append(h)

        features_by_ac[ac_no].extend(outers)
        props_by_ac[ac_no] = {
            "ac_no": ac_no,
            "ac_name": re.sub(r"\s*\((SC|ST)\)", "", row.get("AC_NAME", "")).strip(),
            "reservation": "SC" if "(SC)" in row.get("AC_NAME", "") else "GEN",
            "district": row.get("DIST_NAME", "").title(),
            "pc_no": int(float(row.get("PC_NO") or 0)),
            "pc_name": row.get("PC_NAME", "").title(),
        }

    features = []
    centroids = {}
    bboxes = {}
    for ac_no in sorted(features_by_ac):
        polys = features_by_ac[ac_no]
        geom = (
            {"type": "Polygon", "coordinates": polys[0]}
            if len(polys) == 1
            else {"type": "MultiPolygon", "coordinates": polys}
        )
        all_pts = [pt for poly in polys for ring in poly for pt in ring]
        xs = [p[0] for p in all_pts]
        ys = [p[1] for p in all_pts]
        cx = round(sum(xs) / len(xs), 5)
        cy = round(sum(ys) / len(ys), 5)
        centroids[ac_no] = (cx, cy)
        bboxes[ac_no] = (min(xs), min(ys), max(xs), max(ys))
        props = dict(props_by_ac[ac_no])
        props["centroid"] = [cx, cy]
        features.append({"type": "Feature", "properties": props, "geometry": geom})

    # Compute AC adjacency (bounding boxes within ~0.015 deg + shared point proximity)
    adj: dict[int, list[int]] = {}
    pts_by_ac = {
        f["properties"]["ac_no"]: {
            (round(p[0], 3), round(p[1], 3))
            for poly in (
                [f["geometry"]["coordinates"]]
                if f["geometry"]["type"] == "Polygon"
                else f["geometry"]["coordinates"]
            )
            for ring in poly
            for p in ring
        }
        for f in features
    }
    for a in sorted(pts_by_ac):
        neighbors = []
        for b in sorted(pts_by_ac):
            if a == b:
                continue
            if pts_by_ac[a] & pts_by_ac[b]:
                neighbors.append(b)
        adj[a] = neighbors

    return {
        "geojson": {"type": "FeatureCollection", "features": features},
        "adjacency": adj,
    }


def parse_rupees(raw: str) -> int:
    m = re.search(r"Rs\s*([\d,]+)", raw or "")
    if not m:
        return 0
    digits = re.sub(r"[^\d]", "", m.group(1))
    return int(digits) if digits else 0


def extract_myneta() -> dict[int, list[dict]]:
    myneta_dir = RAW_DIR / "myneta"
    by_year: dict[int, list[dict]] = {}
    for yr, prefix in [(2012, "goa2012"), (2017, "goa2017"), (2022, "goa2022")]:
        seen = set()
        rows_out = []
        for pfile in sorted(myneta_dir.glob(f"{prefix}_p*.html"), key=lambda p: int(re.search(r"_p(\d+)", p.name).group(1))):
            h = pfile.read_text("utf-8", "ignore")
            for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", h, re.S):
                tds = [
                    html_lib.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", td)).strip())
                    for td in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)
                ]
                if len(tds) < 8 or not tds[0].isdigit():
                    continue
                cand_name, ac_raw, party_raw, crim_str, edu, assets_raw, liab_raw = tds[1:8]
                ac_no = AC_NAME_TO_NO.get(norm_ac_key(ac_raw))
                if not ac_no:
                    continue
                key = (ac_no, cand_name.upper(), party_raw.upper())
                if key in seen:
                    continue
                seen.add(key)
                rows_out.append(
                    {
                        "year": yr,
                        "ac_no": ac_no,
                        "ac_name": ac_raw,
                        "candidate_name": cand_name,
                        "party_raw": party_raw,
                        "party": norm_party(party_raw),
                        "criminal_cases": int(crim_str) if crim_str.isdigit() else 0,
                        "education": edu,
                        "total_assets_inr": parse_rupees(assets_raw),
                        "liabilities_inr": parse_rupees(liab_raw),
                    }
                )
        by_year[yr] = rows_out
    return by_year


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    mlas = extract_current_mlas()
    (OUT_DIR / "current_mlas_2026.json").write_text(json.dumps(mlas, indent=2), encoding="utf-8")
    print(f"Saved current_mlas_2026.json ({len(mlas)} ACs)")

    ps = extract_polling_stations()
    (OUT_DIR / "polling_stations_2027_draft.json").write_text(json.dumps(ps, indent=2), encoding="utf-8")
    print(f"Saved polling_stations_2027_draft.json ({len(ps)} polling stations)")

    geo = extract_goa_geojson()
    (OUT_DIR / "goa_ac_boundaries.geojson").write_text(json.dumps(geo["geojson"]), encoding="utf-8")
    (OUT_DIR / "goa_ac_adjacency.json").write_text(json.dumps(geo["adjacency"], indent=2), encoding="utf-8")
    print(f"Saved goa_ac_boundaries.geojson ({len(geo['geojson']['features'])} ACs) and adjacency graph")

    myneta = extract_myneta()
    (OUT_DIR / "myneta_candidates.json").write_text(json.dumps(myneta, indent=2), encoding="utf-8")
    print("Saved myneta_candidates.json:", {yr: len(rows) for yr, rows in myneta.items()})


if __name__ == "__main__":
    main()