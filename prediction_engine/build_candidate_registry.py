#!/usr/bin/env python3
"""Build Canonical Candidate & Defection Registry + 2027 Standardized Candidate Slates."""

from __future__ import annotations

import json
import math
import re
from collections import defaultdict
from pathlib import Path

from rapidfuzz import fuzz

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
ELECTIONS_JSON = Path("/Users/avaneesh/Goa/frontend_data/elections_by_ac.json")
MONGO_EXPORT = DATA_DIR / "mongo_elections_export.json"
MLAS_JSON = DATA_DIR / "current_mlas_2026.json"
MYNETA_JSON = DATA_DIR / "myneta_candidates.json"

CORE_PARTIES = ["BJP", "INC", "MGP", "AAP", "GFP", "RGP", "SHS", "NCP", "AITC", "IND", "OTH"]
SLATE_6_PARTIES = ["BJP", "INC", "IND", "AAP", "SHS", "RGP"]

TITLE_NOISE = {"SHRI", "SMT", "DR", "ADV", "ALIAS", "MR", "MRS", "MISS", "PROF", "COL", "CAPT", "EX"}

# Known political families / dynasties in Goa for successor detection
DYNASTY_SURNAMES = {
    "PARRIKAR", "RANE", "NAIK", "MONSERRATE", "ALEMAO", "DHAVALIKAR",
    "LOBO", "KAMAT", "PARSEKAR", "GODINHO", "SARDESAI", "DESSAI", "SEQUEIRA",
}

AC_TO_NAME = {
    1: "Mandrem", 2: "Pernem", 3: "Bicholim", 4: "Tivim", 5: "Mapusa",
    6: "Siolim", 7: "Saligao", 8: "Calangute", 9: "Porvorim", 10: "Aldona",
    11: "Panaji", 12: "Taleigao", 13: "St. Cruz", 14: "St. Andre", 15: "Cumbarjua",
    16: "Maem", 17: "Sanquelim", 18: "Poriem", 19: "Valpoi", 20: "Priol",
    21: "Ponda", 22: "Siroda", 23: "Marcaim", 24: "Mormugao", 25: "Vasco-Da-Gama",
    26: "Dabolim", 27: "Cortalim", 28: "Nuvem", 29: "Curtorim", 30: "Fatorda",
    31: "Margao", 32: "Benaulim", 33: "Navelim", 34: "Cuncolim", 35: "Velim",
    36: "Quepem", 37: "Curchorem", 38: "Sanvordem", 39: "Sanguem", 40: "Canacona",
}

# Verified historical AC name equivalence for pre-2008 (2002, 2007) -> post-2008 AC no
def norm_ac_name(name: str) -> str:
    key = re.sub(r"[^a-z0-9]", "", (name or "").lower())
    aliases = {
        "santacruz": "stcruz",
        "murmugao": "mormugao",
        "taligao": "taleigao",
        "loutolim": "loutulim",
    }
    return aliases.get(key, key)


AC_NAME_TO_NO = {norm_ac_name(v): k for k, v in AC_TO_NAME.items()}


def norm_party(raw: str | None) -> str:
    p = (raw or "").strip().upper()
    if p in {"BJP", "INC", "MGP", "AAP", "GFP", "RGP", "SHS", "NCP", "AITC", "IND"}:
        return p
    if p == "MAG":
        return "MGP"
    if "SHIV" in p:
        return "SHS"
    if p in {"INDEPENDENT", "INDEPENDENTS"}:
        return "IND"
    return "OTH"


def tokenize_name(name: str) -> list[str]:
    s = re.sub(r"\([^)]*\)", " ", (name or "").upper())
    s = re.sub(r"[^A-Z ]", " ", s)
    toks = [t for t in s.split() if len(t) >= 2 and t not in TITLE_NOISE]
    return toks


def name_similarity(a: str, b: str) -> float:
    ta = tokenize_name(a)
    tb = tokenize_name(b)
    if not ta or not tb:
        return 0.0
    sa = " ".join(sorted(ta))
    sb = " ".join(sorted(tb))
    if sa == sb:
        return 100.0
    common = set(ta) & set(tb)
    if len(common) < 2 and not (len(ta) == 1 and len(tb) == 1 and common):
        return 0.0
    # Guard against father/son patronymic collisions (e.g. UTPAL MANOHAR PARRIKAR vs PRABHU PARRIKAR MANOHAR)
    # Require >= 2 matching tokens AND high token_sort_ratio, OR exact first+last name match
    sort_sc = float(fuzz.token_sort_ratio(sa, sb))
    if sort_sc >= 82.0:
        return sort_sc
    if ta[0] == tb[0] and ta[-1] == tb[-1]:
        return float(fuzz.token_set_ratio(" ".join(ta), " ".join(tb)))
    return sort_sc


def build_registry():
    elec_by_ac = json.loads(ELECTIONS_JSON.read_text(encoding="utf-8"))
    mongo = json.loads(MONGO_EXPORT.read_text(encoding="utf-8"))
    mlas_2026 = json.loads(MLAS_JSON.read_text(encoding="utf-8"))
    myneta = json.loads(MYNETA_JSON.read_text(encoding="utf-8"))

    # Index MyNeta records by (year, ac_no, cand_name)
    myneta_by_yr_ac: dict[tuple[int, int], list[dict]] = defaultdict(list)
    for yr_s, rows in myneta.items():
        for r in rows:
            myneta_by_yr_ac[(int(yr_s), int(r["ac_no"]))].append(r)

    # Index ZP & LS winners/runners-up for multi-tier local base matching
    zp_entities: list[dict] = []
    for z in mongo["zp_results"]:
        for c in z.get("candidates") or []:
            zp_entities.append(
                {
                    "year": z.get("year"),
                    "taluka": z.get("taluka"),
                    "zp_name": z.get("zp_name"),
                    "name": c.get("name"),
                    "party": norm_party(c.get("party")),
                    "rank": c.get("rank"),
                    "vote_pct": c.get("vote_pct") or 0.0,
                }
            )

    # Collect all Assembly appearances chronologically (2002..2022)
    appearances = []
    for ac_s, races in elec_by_ac.items():
        for r in races:
            yr = int(r.get("year") or 0)
            sub = r.get("election_subtype") or "general"
            delim = r.get("delimitation") or ("pre_2008" if yr < 2008 else "post_2008")
            # Map pre-2008 by name to post-2008 AC if continuous
            if delim == "pre_2008":
                mapped_ac = AC_NAME_TO_NO.get(norm_ac_name(r.get("ac_name")))
            else:
                mapped_ac = int(r.get("ac_no") or ac_s)
            if not mapped_ac:
                continue
            valid_votes = r.get("valid_votes") or sum(int(c.get("votes") or 0) for c in (r.get("candidates") or []))
            for c in r.get("candidates") or []:
                votes = int(c.get("votes") or 0)
                vpct = c.get("vote_pct")
                if vpct is None and valid_votes:
                    vpct = round(votes / valid_votes * 100.0, 2)
                appearances.append(
                    {
                        "year": yr,
                        "subtype": sub,
                        "delimitation": delim,
                        "ac_no": mapped_ac,
                        "ac_name": AC_TO_NAME[mapped_ac],
                        "raw_name": c.get("name") or "",
                        "party": norm_party(c.get("party")),
                        "votes": votes,
                        "vote_pct": float(vpct or 0.0),
                        "rank": int(c.get("rank") or 99),
                        "won": (c.get("status") == "WON") or (int(c.get("rank") or 99) == 1),
                    }
                )

    appearances.sort(key=lambda x: (x["year"], 0 if x["subtype"] == "general" else 1, x["ac_no"], x["rank"]))

    # Entity resolution within AC (and cross-AC fallback for strong leaders)
    entities: list[dict] = []  # canonical person records
    for app in appearances:
        # Try matching within same AC first, then statewide for major contenders
        best_ent = None
        best_score = 0.0
        for ent in entities:
            if app["ac_no"] not in ent["acs_contested"] and app["vote_pct"] < 15.0 and ent["best_pct"] < 15.0:
                continue
            sc = name_similarity(app["raw_name"], ent["canonical_name"])
            if app["ac_no"] in ent["acs_contested"]:
                sc += 4.0  # small same-AC prior bonus
            if sc > best_score and sc >= 86.0:
                best_score = sc
                best_ent = ent

        if best_ent is None:
            ent_id = f"CAND_{len(entities) + 1:04d}"
            best_ent = {
                "candidate_id": ent_id,
                "canonical_name": app["raw_name"].title(),
                "acs_contested": set(),
                "best_pct": 0.0,
                "history": [],
            }
            entities.append(best_ent)

        best_ent["acs_contested"].add(app["ac_no"])
        best_ent["best_pct"] = max(best_ent["best_pct"], app["vote_pct"])
        if len(app["raw_name"]) > len(best_ent["canonical_name"]) and app["year"] >= 2012:
            best_ent["canonical_name"] = app["raw_name"].title()

        # Link MyNeta affidavit if available
        mn_match = None
        best_mn_sc = 0.0
        for mn in myneta_by_yr_ac.get((app["year"], app["ac_no"]), []):
            sc = name_similarity(app["raw_name"], mn["candidate_name"])
            if sc > best_mn_sc and sc >= 82.0:
                best_mn_sc = sc
                mn_match = mn

        app["candidate_id"] = best_ent["candidate_id"]
        app["myneta"] = (
            {
                "criminal_cases": mn_match["criminal_cases"],
                "education": mn_match["education"],
                "assets_inr": mn_match["total_assets_inr"],
                "liabilities_inr": mn_match["liabilities_inr"],
            }
            if mn_match
            else None
        )
        best_ent["history"].append(app)

    # Enrich each entity with multi-tier ZP experience & personal-vote metrics
    ent_by_id = {}
    for ent in entities:
        hist = ent["history"]
        ent["acs_contested"] = sorted(ent["acs_contested"])
        parties_seq = []
        for h in hist:
            if not parties_seq or parties_seq[-1] != h["party"]:
                parties_seq.append(h["party"])
        ent["parties_history"] = parties_seq
        ent["switched_party_count"] = max(0, len(parties_seq) - 1)
        ent["total_races"] = len(hist)
        ent["total_wins"] = sum(1 for h in hist if h["won"])

        # Check ZP linkage
        zp_hits = [
            z for z in zp_entities
            if name_similarity(ent["canonical_name"], z["name"]) >= 88.0
        ]
        ent["zp_races"] = len(zp_hits)
        ent["zp_wins"] = sum(1 for z in zp_hits if z["rank"] == 1)
        ent_by_id[ent["candidate_id"]] = ent

    # Apply post-Feb-2022 official party changes & vacancies from Goa Vidhan Sabha (2026-12-12)
    # and build the 2027 candidate slate per AC
    slate_2027: dict[int, dict] = {}
    for ac_no in range(1, 41):
        r22 = next(r for r in elec_by_ac[str(ac_no)] if r["year"] == 2022 and r["election_subtype"] == "general")
        cur = mlas_2026[str(ac_no)]

        # Find all 2022 candidates in this AC mapped to entity IDs
        cands_2022 = [
            h for ent in entities for h in ent["history"]
            if h["year"] == 2022 and h["subtype"] == "general" and h["ac_no"] == ac_no
        ]
        cands_2022.sort(key=lambda x: -x["vote_pct"])

        # Track 2022 winner's entity and current party (accounts for Sept 2022 INC->BJP defections!)
        winner_2022_ent = cands_2022[0] if cands_2022 else None
        party_slots: dict[str, dict] = {}

        # 1. Assign current sitting MLA to their CURRENT 2026 party slot
        if cur["status"] == "ACTIVE":
            cur_p = cur["current_party"]
            switched_since_2022 = (
                winner_2022_ent is not None and winner_2022_ent["party"] != cur_p
            )
            party_slots[cur_p] = {
                "candidate_id": winner_2022_ent["candidate_id"] if winner_2022_ent else None,
                "name": cur["current_mla"],
                "party": cur_p,
                "is_incumbent_mla": True,
                "switched_since_2022": switched_since_2022,
                "prev_party_2022": winner_2022_ent["party"] if winner_2022_ent else None,
                "share_2022": winner_2022_ent["vote_pct"] if winner_2022_ent else 0.0,
                "total_wins": ent_by_id[winner_2022_ent["candidate_id"]]["total_wins"] if winner_2022_ent else 1,
                "role": "Incumbent MLA" + (" (2022 Defector)" if switched_since_2022 else ""),
            }
        else:
            # Vacant due to MLA passing away (12 Taleigao, 21 Ponda) -> open seat / family succession dynamic
            party_slots[cur["former_party"]] = {
                "candidate_id": None,
                "name": f"{cur['former_party']} Nominee (Open Seat — Late {cur['former_2022_mla']})",
                "party": cur["former_party"],
                "is_incumbent_mla": False,
                "open_incumbent_seat": True,
                "share_2022": winner_2022_ent["vote_pct"] if winner_2022_ent else 0.0,
                "former_incumbent_share_2022": winner_2022_ent["vote_pct"] if winner_2022_ent else 0.0,
                "total_wins": 0,
                "role": "Open Seat (Deceased Incumbent Party)",
            }

        # 2. Fill remaining parties from 2022 top contenders (e.g., Utpal Parrikar IND in Panaji!)
        for c in cands_2022:
            p = c["party"]
            # Skip if this entity is the incumbent who moved away from their 2022 party
            if winner_2022_ent and c["candidate_id"] == winner_2022_ent["candidate_id"] and cur["status"] == "ACTIVE":
                continue
            if p not in party_slots and c["vote_pct"] >= 1.0:
                ent = ent_by_id[c["candidate_id"]]
                party_slots[p] = {
                    "candidate_id": c["candidate_id"],
                    "name": ent["canonical_name"],
                    "party": p,
                    "is_incumbent_mla": False,
                    "switched_since_2022": False,
                    "share_2022": c["vote_pct"],
                    "total_wins": ent["total_wins"],
                    "role": "2022 Runner-up" if c["rank"] == 2 else f"2022 Contender (Rank {c['rank']})",
                }

        # 3. Ensure all 6 standardized candidate slots exist per AC (BJP, INC, IND, AAP, SHS, RGP)
        for p in SLATE_6_PARTIES:
            if p not in party_slots:
                party_slots[p] = {
                    "candidate_id": None,
                    "name": f"{p} Candidate ({AC_TO_NAME[ac_no]})",
                    "party": p,
                    "is_incumbent_mla": False,
                    "switched_since_2022": False,
                    "share_2022": 0.0,
                    "total_wins": 0,
                    "role": "Standard Slate Candidate",
                }

        # Tag notable Panaji & key dynasty / local-connection dynamics verified from history
        # (For AC 11 Panaji: Utpal Parrikar is Manohar Parrikar's son, polled 27.9% as IND in 2022)
        if ac_no == 11 and "IND" in party_slots:
            party_slots["IND"]["dynasty_legacy"] = True
            party_slots["IND"]["legacy_family"] = "Parrikar"
            party_slots["IND"]["role"] = "2022 IND Runner-up (Parrikar Legacy / Local Civic Base)"

        slate_2027[ac_no] = {
            "ac_no": ac_no,
            "ac_name": AC_TO_NAME[ac_no],
            "current_mla": cur.get("current_mla"),
            "current_party": cur.get("current_party"),
            "status": cur.get("status"),
            "vacancy_note": cur.get("vacancy_note"),
            "slots": party_slots,
        }

    # Serialize output
    registry_out = {
        "total_entities": len(entities),
        "multi_race_entities": sum(1 for e in entities if e["total_races"] > 1),
        "party_switchers_historical": sum(1 for e in entities if e["switched_party_count"] > 0),
        "entities": ent_by_id,
    }
    (DATA_DIR / "candidate_registry.json").write_text(json.dumps(registry_out, indent=2), encoding="utf-8")
    (DATA_DIR / "candidate_slate_2027.json").write_text(json.dumps(slate_2027, indent=2), encoding="utf-8")
    print(
        f"Saved candidate_registry.json ({len(entities)} entities, "
        f"{registry_out['multi_race_entities']} repeat contenders, "
        f"{registry_out['party_switchers_historical']} historical party-switchers)"
    )
    print("Saved candidate_slate_2027.json (40 ACs with 6+ standardized party slots)")


if __name__ == "__main__":
    build_registry()