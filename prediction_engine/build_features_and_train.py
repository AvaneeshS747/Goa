#!/usr/bin/env python3
"""Feature engineering, ML training, backtesting, and Party-vs-Local decomposition for Goa 2027."""

from __future__ import annotations

import json
import math
import pickle
import re
import statistics
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, mean_squared_error
from sklearn.preprocessing import StandardScaler

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"

ELECTIONS_JSON = Path("/Users/avaneesh/Goa/frontend_data/elections_by_ac.json")
AC_SUMMARY_JSON = Path("/Users/avaneesh/Goa/frontend_data/ac_summary.json")
MONGO_EXPORT = DATA_DIR / "mongo_elections_export.json"
PS_2027_JSON = DATA_DIR / "polling_stations_2027_draft.json"
RELIGION_JSON = DATA_DIR / "ac_religion_aggregates.json"
ADJ_JSON = DATA_DIR / "goa_ac_adjacency.json"
CAND_REG_JSON = DATA_DIR / "candidate_registry.json"
SLATE_2027_JSON = DATA_DIR / "candidate_slate_2027.json"
MLAS_2026_JSON = DATA_DIR / "current_mlas_2026.json"
FORM20_2022_JSON = DATA_DIR / "form20_2022_booths.json"

MODEL_PARTIES = ["BJP", "INC", "MGP", "AAP", "GFP", "RGP", "SHS", "NCP", "AITC", "IND", "OTH"]

ZP_TO_ACS = {
    "Arambol": [1], "Morjim": [1], "Dhargal": [2], "Torxem": [2],
    "Siolim": [6], "Colvale": [4], "Aldona": [10], "Sirsaim": [4, 5],
    "Anjuna": [6, 8], "Calangute": [8], "Socorro": [9], "Reis-Magos": [7],
    "Penha-de-Franca": [9], "St. Cruz": [13], "Taleigao": [12], "Chimbel": [13],
    "Corlim": [15], "St. Lawrence": [14], "Latambarcem": [3, 16],
    "Karapur-Sarvan": [3, 17], "Maem": [16], "Pale": [17],
    "Honda": [18, 19], "Querim": [18], "Nagargao": [19],
    "Usgao-Ganje": [19, 20], "Betqui-Candola": [20], "Curti": [21],
    "Veling-Priol": [20], "Queula": [21, 23], "Borim": [22, 23], "Siroda": [22],
    "Raia": [29], "Nuvem": [28], "Colva": [32], "Velim": [35], "Benaulim": [32],
    "Davorlim": [33], "Guirdolim": [34], "Curtorim": [29], "Navelim": [33],
    "Sanvordem": [38], "Dharbandora": [38], "Rivona": [39],
    "Xeldem": [36, 37], "Barcem": [36], "Cola": [40], "Poinguinim": [40],
    "Sancoale": [26, 27], "Cortalim": [27],
}

AC_TO_TALUKA = {
    1: "Pernem", 2: "Pernem", 3: "Bicholim", 4: "Bardez", 5: "Bardez",
    6: "Bardez", 7: "Bardez", 8: "Bardez", 9: "Bardez", 10: "Bardez",
    11: "Tiswadi", 12: "Tiswadi", 13: "Tiswadi", 14: "Tiswadi", 15: "Tiswadi",
    16: "Bicholim", 17: "Bicholim", 18: "Sattari", 19: "Sattari",
    20: "Ponda", 21: "Ponda", 22: "Ponda", 23: "Ponda",
    24: "Mormugao", 25: "Mormugao", 26: "Mormugao", 27: "Mormugao",
    28: "Salcete", 29: "Salcete", 30: "Salcete", 31: "Salcete", 32: "Salcete",
    33: "Salcete", 34: "Salcete", 35: "Salcete",
    36: "Quepem", 37: "Quepem", 38: "Dharbandora", 39: "Sanguem", 40: "Canacona",
}

REGION_OF_AC = {
    **{ac: "North Coastal" for ac in (1, 2, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15)},
    **{ac: "Bicholim-Sattari" for ac in (3, 16, 17, 18, 19)},
    **{ac: "Ponda-Mormugao" for ac in (20, 21, 22, 23, 24, 25, 26, 27)},
    **{ac: "Salcete" for ac in (28, 29, 30, 31, 32, 33, 34, 35)},
    **{ac: "Kushavati" for ac in (36, 37, 38, 39, 40)},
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


def norm_party(raw: str | None) -> str:
    p = (raw or "").strip().upper()
    if p in MODEL_PARTIES:
        return p
    if p == "MAG":
        return "MGP"
    if "SHIV" in p:
        return "SHS"
    if p in {"INDEPENDENT", "INDEPENDENTS"}:
        return "IND"
    return "OTH"


def norm_ac_name(name: str | None) -> str:
    key = re.sub(r"[^a-z0-9]", "", (name or "").lower())
    aliases = {"santacruz": "stcruz", "murmugao": "mormugao", "taligao": "taleigao", "loutolim": "loutulim"}
    return aliases.get(key, key)


AC_NAME_TO_NO = {norm_ac_name(v): k for k, v in AC_TO_NAME.items()}


def race_shares(race: dict | None) -> dict[str, float]:
    if not race:
        return {p: 0.0 for p in MODEL_PARTIES}
    votes = Counter()
    for c in race.get("candidates") or []:
        votes[norm_party(c.get("party"))] += int(c.get("votes") or 0)
    tot = sum(votes.values())
    if not tot:
        return {p: 0.0 for p in MODEL_PARTIES}
    return {p: votes.get(p, 0) / tot for p in MODEL_PARTIES}


def leader_token_key(name: str | None) -> tuple[str, ...]:
    toks = sorted(t for t in re.findall(r"[A-Z]{3,}", (name or "").upper()) if t not in {"SHRI", "SMT", "ALIAS"})
    return tuple(toks)


def build_feature_table() -> tuple[pd.DataFrame, dict]:
    elec_by_ac = json.loads(ELECTIONS_JSON.read_text(encoding="utf-8"))
    ac_summary = {int(x["ac_no"]): x for x in json.loads(AC_SUMMARY_JSON.read_text(encoding="utf-8"))}
    mongo = json.loads(MONGO_EXPORT.read_text(encoding="utf-8"))
    ps_2027 = json.loads(PS_2027_JSON.read_text(encoding="utf-8"))
    religion = {int(k): v for k, v in json.loads(RELIGION_JSON.read_text(encoding="utf-8")).items()}
    adj = {int(k): v for k, v in json.loads(ADJ_JSON.read_text(encoding="utf-8")).items()}
    cand_reg = json.loads(CAND_REG_JSON.read_text(encoding="utf-8"))
    slate_2027 = {int(k): v for k, v in json.loads(SLATE_2027_JSON.read_text(encoding="utf-8")).items()}
    form20_2022 = (
        {int(k): v for k, v in json.loads(FORM20_2022_JSON.read_text(encoding="utf-8")).items()}
        if FORM20_2022_JSON.exists()
        else {}
    )

    # 1. Index Assembly races by (year, ac_no) — including name-matched 2002/2007 pre-delim
    ac_races: dict[tuple[int, int], dict] = {}
    for ac_s, rows in elec_by_ac.items():
        for r in rows:
            yr = int(r.get("year") or 0)
            if r.get("election_subtype") != "general":
                continue
            if r.get("delimitation") == "pre_2008" or yr < 2008:
                ac_no = AC_NAME_TO_NO.get(norm_ac_name(r.get("ac_name")))
            else:
                ac_no = int(r.get("ac_no") or ac_s)
            if ac_no:
                ac_races[(yr, ac_no)] = r

    # Also track most recent winner (including bye-elections!) prior to each target year
    latest_winner_before: dict[tuple[int, int], dict] = {}
    all_races_by_ac: dict[int, list[dict]] = defaultdict(list)
    for ac_s, rows in elec_by_ac.items():
        for r in rows:
            yr = int(r.get("year") or 0)
            ac_no = (
                AC_NAME_TO_NO.get(norm_ac_name(r.get("ac_name")))
                if (r.get("delimitation") == "pre_2008" or yr < 2008)
                else int(r.get("ac_no") or ac_s)
            )
            if ac_no:
                all_races_by_ac[ac_no].append({**r, "_mapped_ac": ac_no})

    for target_yr in (2007, 2012, 2017, 2022, 2027):
        for ac_no in range(1, 41):
            prior = [
                r for r in all_races_by_ac[ac_no]
                if int(r.get("year") or 0) < target_yr and r.get("winner")
            ]
            prior.sort(key=lambda r: (int(r.get("year") or 0), 1 if r.get("election_subtype") == "bye" else 0), reverse=True)
            if prior:
                latest_winner_before[(target_yr, ac_no)] = prior[0]

    # 2. Index Lok Sabha AC segments (2009 booth_results, 2024 ac_segment_leads) + PC level fallback (2004, 2014, 2019)
    ls_ac_shares: dict[tuple[int, int], dict[str, float]] = {}
    ls_pc_shares: dict[tuple[int, int], dict[str, float]] = {}
    for pc in mongo["parliament_results"]:
        yr = int(pc.get("year") or 0)
        pc_no = int(pc.get("pc_no") or 1)
        ls_pc_shares[(yr, pc_no)] = race_shares(pc)
        if yr == 2009 and pc.get("booth_results"):
            by_ac = defaultdict(Counter)
            for b in pc["booth_results"]:
                ac_no = b.get("ac_no")
                if ac_no:
                    for cv in b.get("candidate_votes") or []:
                        by_ac[int(ac_no)][norm_party(cv.get("party"))] += int(cv.get("votes") or 0)
            for ac_no, cnt in by_ac.items():
                tot = sum(cnt.values()) or 1
                ls_ac_shares[(2009, ac_no)] = {p: cnt.get(p, 0) / tot for p in MODEL_PARTIES}
        if yr == 2024 and pc.get("ac_segment_leads"):
            for seg in pc["ac_segment_leads"]:
                ac_no = seg.get("ac_no")
                if ac_no:
                    cnt = Counter()
                    for cv in seg.get("candidate_votes") or []:
                        cnt[norm_party(cv.get("party"))] += int(cv.get("votes") or 0)
                    tot = sum(cnt.values()) or 1
                    ls_ac_shares[(2024, int(ac_no))] = {p: cnt.get(p, 0) / tot for p in MODEL_PARTIES}

    # 3. Index Zilla Panchayat shares mapped to (zp_year, ac_no)
    zp_ac_shares: dict[tuple[int, int], dict[str, float]] = {}
    zp_by_yr_ac: dict[tuple[int, int], Counter] = defaultdict(Counter)
    zp_by_yr_taluka: dict[tuple[int, str], Counter] = defaultdict(Counter)
    for z in mongo["zp_results"]:
        if z.get("election_subtype") != "general":
            continue
        yr = int(z.get("year") or 0)
        zp_name = (z.get("zp_name") or "").strip()
        taluka = (z.get("taluka") or "").strip()
        acs = ZP_TO_ACS.get(zp_name, [])
        for c in z.get("candidates") or []:
            p = norm_party(c.get("party"))
            v = int(c.get("votes") or 0)
            for ac_no in acs:
                zp_by_yr_ac[(yr, ac_no)][p] += v
            if taluka:
                zp_by_yr_taluka[(yr, taluka)][p] += v
    for yr in (2015, 2020, 2025):
        for ac_no in range(1, 41):
            cnt = zp_by_yr_ac.get((yr, ac_no))
            if not cnt:
                cnt = zp_by_yr_taluka.get((yr, AC_TO_TALUKA[ac_no]), Counter())
            tot = sum(cnt.values())
            if tot:
                zp_ac_shares[(yr, ac_no)] = {p: cnt.get(p, 0) / tot for p in MODEL_PARTIES}

    # 4. Leader-linked VP/Municipal signal by taluka
    party_leaders = {}
    for e_id, ent in cand_reg["entities"].items():
        for h in ent["history"]:
            if h["party"] not in {"IND", "OTH"}:
                party_leaders[leader_token_key(h["raw_name"])] = h["party"]
    local_taluka_votes = defaultdict(Counter)
    for col in ("vp_results", "municipal_results"):
        for doc in mongo[col]:
            tal = (doc.get("taluka") or "").strip()
            if not tal or (doc.get("year") or 0) < 2015:
                continue
            for c in doc.get("candidates") or []:
                p = party_leaders.get(leader_token_key(c.get("name")))
                if p:
                    local_taluka_votes[tal][p] += max(1, int(c.get("votes") or 1))
    local_taluka_shares = {
        tal: {p: cnt.get(p, 0) / (sum(cnt.values()) or 1) for p in MODEL_PARTIES}
        for tal, cnt in local_taluka_votes.items()
    }

    # 5. Draft 2027 electorate & booth demographics per AC
    ps_by_ac = defaultdict(list)
    for s in ps_2027:
        ps_by_ac[int(s["ac_no"])].append(s)

    booth_stats_by_ac = defaultdict(list)
    for b in mongo["booth_stats"]:
        booth_stats_by_ac[int(b["ac_number"])].append(b)

    # Booth-level dispersion (std of party vote share across booths in 2012, 2017, 2022)
    booth_disp: dict[tuple[int, int, str], tuple[float, float]] = {}
    for ac_no in range(1, 41):
        for yr in (2012, 2017):
            r = ac_races.get((yr, ac_no))
            booths = (r or {}).get("booth_results") or []
            if booths:
                shares_by_p = defaultdict(list)
                wins_by_p = Counter()
                for b in booths:
                    vtot = b.get("valid_votes") or 1
                    wp = norm_party(b.get("winner_party"))
                    wins_by_p[wp] += 1
                    p_votes = Counter()
                    for cv in b.get("candidate_votes") or []:
                        p_votes[norm_party(cv.get("party"))] += int(cv.get("votes") or 0)
                    for p in MODEL_PARTIES:
                        shares_by_p[p].append(p_votes.get(p, 0) / vtot)
                nb = len(booths)
                for p in MODEL_PARTIES:
                    vals = shares_by_p[p]
                    sd = statistics.pstdev(vals) if len(vals) > 1 else 0.0
                    booth_disp[(yr, ac_no, p)] = (sd, wins_by_p.get(p, 0) / nb)
        if ac_no in form20_2022 and form20_2022[ac_no].get("booths"):
            booths = form20_2022[ac_no]["booths"]
            shares_by_p = defaultdict(list)
            wins_by_p = Counter()
            for b in booths:
                vtot = b.get("valid_votes") or 1
                wp = norm_party(b.get("winner_party"))
                wins_by_p[wp] += 1
                p_votes = Counter()
                for cv in b.get("candidate_votes") or []:
                    p_votes[norm_party(cv.get("party"))] += int(cv.get("votes") or 0)
                for p in MODEL_PARTIES:
                    shares_by_p[p].append(p_votes.get(p, 0) / vtot)
            nb = len(booths)
            for p in MODEL_PARTIES:
                vals = shares_by_p[p]
                sd = statistics.pstdev(vals) if len(vals) > 1 else 0.0
                booth_disp[(2022, ac_no, p)] = (sd, wins_by_p.get(p, 0) / nb)

    # Index candidate history by (year, ac_no, party) for historical feature lookup
    hist_by_yr_ac_party: dict[tuple[int, int, str], list[dict]] = defaultdict(list)
    for ent in cand_reg["entities"].values():
        for h in ent["history"]:
            if h["subtype"] == "general":
                hist_by_yr_ac_party[(h["year"], h["ac_no"], h["party"])].append({**h, "_ent": ent})

    # Precompute empirical personal-vote surplus per candidate entity (from their past races vs ZP/LS)
    # Using ONLY races before target_yr when building features to prevent data leakage!
    def cand_prior_stats(cand_id: str | None, ac_no: int, before_yr: int) -> dict:
        if not cand_id or cand_id not in cand_reg["entities"]:
            return {
                "prev_share": 0.0, "best_share": 0.0, "wins": 0, "races": 0,
                "switched": 0, "zp_wins": 0, "dynasty": 0, "assets_log": 0.0, "crim": 0,
            }
        ent = cand_reg["entities"][cand_id]
        prior = [h for h in ent["history"] if h["year"] < before_yr]
        prior_ac = [h for h in prior if h["ac_no"] == ac_no]
        prev_share = (prior_ac[-1]["vote_pct"] / 100.0) if prior_ac else 0.0
        best_share = max((h["vote_pct"] / 100.0 for h in prior), default=0.0)
        wins = sum(1 for h in prior if h["won"])
        parties = [h["party"] for h in prior]
        switched = 1 if len(set(parties)) > 1 else 0
        # Check dynasty surname match with prior winners in same AC
        surname_toks = set(re.findall(r"[A-Z]{4,}", ent["canonical_name"].upper()))
        dynasty = 1 if (surname_toks & {"PARRIKAR", "RANE", "NAIK", "MONSERRATE", "ALEMAO", "DHAVALIKAR", "LOBO", "KAMAT", "PARSEKAR", "GODINHO", "SARDESAI"}) else 0
        mn = next((h["myneta"] for h in reversed(prior) if h.get("myneta")), None)
        assets_log = math.log1p(mn["assets_inr"]) if mn and mn.get("assets_inr") else 0.0
        crim = mn["criminal_cases"] if mn else 0
        return {
            "prev_share": prev_share,
            "best_share": best_share,
            "wins": wins,
            "races": len(prior),
            "switched": switched,
            "zp_wins": ent.get("zp_wins", 0),
            "dynasty": dynasty,
            "assets_log": assets_log,
            "crim": crim,
        }

    # Helper to extract demographic features for an AC
    def ac_demo(ac_no: int) -> dict:
        summ = ac_summary[ac_no]
        tot_26 = max(1, int(summ.get("total_voters") or 1))
        ages = summ.get("age_brackets") or {}
        gen = summ.get("gender") or {}
        rel = religion.get(ac_no, {})
        ps_list = ps_by_ac.get(ac_no, [])
        tot_27 = sum(p["draft_2027_total"] for p in ps_list) if ps_list else tot_26
        r22 = ac_races.get((2022, ac_no)) or {}
        elec_22 = int(r22.get("total_electors") or tot_26)
        return {
            "youth_pct": (ages.get("18-25", 0)) / tot_26,
            "young_adult_pct": (ages.get("26-40", 0)) / tot_26,
            "senior_pct": (ages.get("60+", 0)) / tot_26,
            "female_pct": (gen.get("FEMALE", 0)) / tot_26,
            "unknown_gen_pct": (gen.get("UNKNOWN", 0)) / tot_26,
            "hindu_pct": rel.get("hindu_pct", 64.7) / 100.0,
            "catholic_pct": rel.get("catholic_pct", 22.6) / 100.0,
            "muslim_pct": rel.get("muslim_pct", 5.0) / 100.0,
            "growth_22_27": (tot_27 - elec_22) / max(1, elec_22),
            "roll_churn_26_27": (tot_27 - tot_26) / tot_26,
        }

    # Build feature rows for training years (2012, 2017, 2022) + prediction year (2027)
    # Note: 2007 serves as lag t-1 for 2012! 2002 serves as lag t-2 for 2012!
    rows = []
    for target_yr in (2012, 2017, 2022, 2027):
        lag1_yr = target_yr - 5
        lag2_yr = target_yr - 10

        # Choose most recent LS & ZP prior to target_yr
        if target_yr == 2012:
            ls_yr, zp_yr = 2009, None
        elif target_yr == 2017:
            ls_yr, zp_yr = 2009, 2015
        elif target_yr == 2022:
            ls_yr, zp_yr = 2009, 2020
        else:  # 2027
            ls_yr, zp_yr = 2024, 2025

        # Precompute lag1 shares across ACs for spatial neighbor spillover
        lag1_all = {ac: race_shares(ac_races.get((lag1_yr, ac))) for ac in range(1, 41)}
        lag2_all = {ac: race_shares(ac_races.get((lag2_yr, ac))) for ac in range(1, 41)}

        for ac_no in range(1, 41):
            r_cur = ac_races.get((target_yr, ac_no)) if target_yr < 2027 else None
            if target_yr < 2027 and not r_cur:
                continue
            cur_shares = race_shares(r_cur) if r_cur else {}
            r_lag1 = ac_races.get((lag1_yr, ac_no))
            s_lag1 = lag1_all[ac_no]
            s_lag2 = lag2_all[ac_no]
            demo = ac_demo(ac_no)

            # Most recent MP / LS share for this AC
            pc_no = 1 if ac_no <= 19 or ac_no == 21 else 2  # approximate pre-delim PC; post-2008 1..19=PC1, 20..40=PC2
            if ac_no <= 19:
                pc_no = 1
            else:
                pc_no = 2
            s_ls = ls_ac_shares.get((ls_yr, ac_no)) or ls_pc_shares.get((ls_yr, pc_no)) or s_lag1
            s_ls_2019 = ls_pc_shares.get((2019, pc_no), s_ls)
            s_zp = zp_ac_shares.get((zp_yr, ac_no), s_lag1) if zp_yr else s_lag1
            s_zp_prev = zp_ac_shares.get((zp_yr - 5, ac_no), s_zp) if zp_yr and zp_yr >= 2020 else s_zp
            s_local = local_taluka_shares.get(AC_TO_TALUKA[ac_no], s_lag1)

            # Neighbor spillover
            nbrs = adj.get(ac_no, [])
            # Latest sitting winner before target_yr
            lw = latest_winner_before.get((target_yr, ac_no))
            lw_party = norm_party((lw or {}).get("winner", {}).get("party")) if lw else "OTH"
            lw_name = (lw or {}).get("winner", {}).get("name") or ""

            # Previous race ENP (fragmentation) & turnout
            enp_prev = (1.0 / sum(v * v for v in s_lag1.values() if v > 0)) if sum(s_lag1.values()) > 0 else 3.0
            turnout_prev = float((r_lag1 or {}).get("turnout_pct") or 80.0) / 100.0

            # Build per-party features
            for party in MODEL_PARTIES:
                # Neighbor average share at lag1
                nbr_vals = [lag1_all[n][party] for n in nbrs if n in lag1_all]
                nbr_lag1 = sum(nbr_vals) / len(nbr_vals) if nbr_vals else s_lag1[party]

                # Candidate & incumbent resolution for (target_yr, ac_no, party)
                if target_yr == 2027:
                    slot_info = slate_2027[ac_no]["slots"].get(party, {})
                    cand_id = slot_info.get("candidate_id")
                    is_inc = 1 if slot_info.get("is_incumbent_mla") else 0
                    switched_in = 1 if slot_info.get("switched_since_2022") else 0
                    open_seat = 1 if slot_info.get("open_incumbent_seat") else 0
                    # Check if this party's 2022 winner defected OUT to another party
                    cur_mla_party = slate_2027[ac_no].get("current_party")
                    lost_defector = 1 if (lw_party == party and cur_mla_party not in (party, "VACANT", None)) else 0
                    # Check if there is a major IND rebel/legacy threat in this AC
                    ind_slot = slate_2027[ac_no]["slots"].get("IND", {})
                    rebel_ind_share = float(ind_slot.get("share_2022") or 0.0) / 100.0
                    contested_flag = 1 if (party in {"BJP", "INC", "IND", "AAP", "SHS", "RGP"} or slot_info.get("share_2022", 0) > 1.0 or s_zp.get(party, 0) > 0.03) else 0
                else:
                    cands_here = hist_by_yr_ac_party.get((target_yr, ac_no, party), [])
                    top_c = max(cands_here, key=lambda x: x["vote_pct"]) if cands_here else None
                    cand_id = top_c["candidate_id"] if top_c else None
                    is_inc = 1 if (top_c and lw_name and top_c["_ent"]["canonical_name"].upper() in lw_name.upper() or (lw_party == party and top_c and any(h["won"] and h["ac_no"] == ac_no for h in top_c["_ent"]["history"] if h["year"] == lag1_yr))) else 0
                    # Also detect if incumbent switched INTO this party between lag1 and target_yr
                    switched_in = 0
                    if top_c:
                        prior_wins_other = [
                            h for h in top_c["_ent"]["history"]
                            if h["year"] == lag1_yr and h["ac_no"] == ac_no and h["won"] and h["party"] != party
                        ]
                        if prior_wins_other:
                            is_inc = 1
                            switched_in = 1
                    # Did party's lag1 winner switch to another party?
                    lost_defector = 0
                    if lw_party == party and not is_inc:
                        # Check if lag1 winner ran under a different party in target_yr
                        for op in MODEL_PARTIES:
                            if op == party:
                                continue
                            for oc in hist_by_yr_ac_party.get((target_yr, ac_no, op), []):
                                if any(h["year"] == lag1_yr and h["ac_no"] == ac_no and h["won"] for h in oc["_ent"]["history"]):
                                    lost_defector = 1
                    open_seat = 0
                    ind_cands = hist_by_yr_ac_party.get((target_yr, ac_no, "IND"), [])
                    rebel_ind_share = sum(c["vote_pct"] for c in ind_cands) / 100.0 if party != "IND" else 0.0
                    contested_flag = 1 if cands_here else 0

                cstats = cand_prior_stats(cand_id, ac_no, target_yr)
                disp_sd, booth_win_rate = booth_disp.get((lag1_yr, ac_no, party), (0.08, 0.0))

                # Empirical personal-vote surplus above party's LS baseline
                personal_surplus = (cstats["prev_share"] - s_ls.get(party, 0.0)) if cstats["races"] > 0 else 0.0

                row = {
                    "year": target_yr,
                    "ac_no": ac_no,
                    "ac_name": AC_TO_NAME[ac_no],
                    "region": REGION_OF_AC[ac_no],
                    "party": party,
                    "contested_flag": contested_flag,
                    # --- LAYER A: PARTY LOYALTY / MULTI-TIER BASELINE ---
                    "prev_ac_share": s_lag1[party],
                    "prev2_ac_share": s_lag2[party],
                    "ac_trend": s_lag1[party] - s_lag2[party],
                    "ls_share": s_ls.get(party, 0.0),
                    "ls_2019_pc_share": s_ls_2019.get(party, 0.0),
                    "mp_vs_mla_gap": s_ls.get(party, 0.0) - s_lag1[party],
                    "zp_share": s_zp.get(party, 0.0),
                    "zp_trend": s_zp.get(party, 0.0) - s_zp_prev.get(party, 0.0),
                    "local_leader_share": s_local.get(party, 0.0),
                    "neighbor_lag1_share": nbr_lag1,
                    "enp_prev": enp_prev,
                    "turnout_prev": turnout_prev,
                    "booth_disp_sd": disp_sd,
                    "booth_win_rate_prev": booth_win_rate,
                    # --- LAYER B: MLA / LOCAL CONNECTIONS & CANDIDATE ---
                    "is_incumbent_mla": is_inc,
                    "incumbent_switched_in": switched_in,
                    "lost_incumbent_to_defection": lost_defector,
                    "open_incumbent_seat": open_seat,
                    "cand_prev_share": cstats["prev_share"],
                    "cand_best_share": cstats["best_share"],
                    "cand_wins": cstats["wins"],
                    "cand_races": cstats["races"],
                    "cand_switched_hist": cstats["switched"],
                    "cand_zp_wins": cstats["zp_wins"],
                    "cand_dynasty": cstats["dynasty"],
                    "cand_assets_log": cstats["assets_log"],
                    "cand_crim": cstats["crim"],
                    "personal_surplus": personal_surplus,
                    "rebel_ind_threat": rebel_ind_share if party != "IND" else 0.0,
                    # --- LAYER C: DEMOGRAPHICS & ELECTORATE ---
                    "youth_pct": demo["youth_pct"],
                    "young_adult_pct": demo["young_adult_pct"],
                    "senior_pct": demo["senior_pct"],
                    "female_pct": demo["female_pct"],
                    "unknown_gen_pct": demo["unknown_gen_pct"],
                    "hindu_pct": demo["hindu_pct"],
                    "catholic_pct": demo["catholic_pct"],
                    "muslim_pct": demo["muslim_pct"],
                    "growth_22_27": demo["growth_22_27"],
                    "roll_churn_26_27": demo["roll_churn_26_27"],
                    # Party-specific demographic interactions
                    "party_is_bjp": 1 if party == "BJP" else 0,
                    "party_is_inc": 1 if party == "INC" else 0,
                    "party_is_mgp": 1 if party == "MGP" else 0,
                    "party_is_aap": 1 if party == "AAP" else 0,
                    "party_is_rgp": 1 if party == "RGP" else 0,
                    "party_is_ind": 1 if party == "IND" else 0,
                    "party_is_shs": 1 if party == "SHS" else 0,
                    "bjp_x_hindu": demo["hindu_pct"] if party == "BJP" else 0.0,
                    "inc_x_catholic": demo["catholic_pct"] if party == "INC" else 0.0,
                    "aap_x_catholic": demo["catholic_pct"] if party == "AAP" else 0.0,
                    "rgp_x_youth": demo["youth_pct"] if party == "RGP" else 0.0,
                    # Target
                    "y_share": cur_shares.get(party, np.nan) if target_yr < 2027 else np.nan,
                }
                rows.append(row)

    df = pd.DataFrame(rows)
    return df, {
        "ls_ac_shares": ls_ac_shares,
        "zp_ac_shares": zp_ac_shares,
        "ac_races": ac_races,
        "slate_2027": slate_2027,
        "booth_disp": booth_disp,
    }


PARTY_FEATURES = [
    "prev_ac_share", "prev2_ac_share", "ac_trend", "ls_share", "ls_2019_pc_share",
    "mp_vs_mla_gap", "zp_share", "zp_trend", "local_leader_share", "neighbor_lag1_share",
    "enp_prev", "turnout_prev", "booth_disp_sd", "booth_win_rate_prev",
    "party_is_bjp", "party_is_inc", "party_is_mgp", "party_is_aap", "party_is_rgp",
    "party_is_ind", "party_is_shs",
]

LOCAL_FEATURES = [
    "is_incumbent_mla", "incumbent_switched_in", "lost_incumbent_to_defection",
    "open_incumbent_seat", "cand_prev_share", "cand_best_share", "cand_wins",
    "cand_races", "cand_switched_hist", "cand_zp_wins", "cand_dynasty",
    "cand_assets_log", "cand_crim", "personal_surplus", "rebel_ind_threat",
]

DEMO_FEATURES = [
    "youth_pct", "young_adult_pct", "senior_pct", "female_pct", "unknown_gen_pct",
    "hindu_pct", "catholic_pct", "muslim_pct", "growth_22_27", "roll_churn_26_27",
    "bjp_x_hindu", "inc_x_catholic", "aap_x_catholic", "rgp_x_youth",
]

ALL_FEATURES = PARTY_FEATURES + LOCAL_FEATURES + DEMO_FEATURES


def fit_ensemble(train_df: pd.DataFrame):
    """Fit additive decomposed Ridge + HistGradientBoosting ensemble."""
    X = train_df[ALL_FEATURES].fillna(0.0).to_numpy()
    y = train_df["y_share"].to_numpy()

    scaler = StandardScaler()
    Xs = scaler.fit_transform(X)

    ridge = Ridge(alpha=18.0)
    ridge.fit(Xs, y)

    # Fit GBDT on the residual so linear Party vs Local vs Demo decomposition remains transparent!
    ridge_pred = ridge.predict(Xs)
    res_y = y - ridge_pred
    gbdt = HistGradientBoostingRegressor(
        max_iter=120,
        max_depth=4,
        learning_rate=0.05,
        min_samples_leaf=15,
        l2_regularization=5.0,
        random_state=2027,
    )
    gbdt.fit(X, res_y)
    return {"scaler": scaler, "ridge": ridge, "gbdt": gbdt}


def predict_with_decomposition(model: dict, df_slice: pd.DataFrame) -> pd.DataFrame:
    X_df = df_slice[ALL_FEATURES].fillna(0.0)
    X = X_df.to_numpy()
    Xs = model["scaler"].transform(X)

    # Additive Ridge decomposition across Party Loyalty, Local Connections, and Demographics
    coefs = model["ridge"].coef_
    means = model["scaler"].mean_
    scales = model["scaler"].scale_

    def block_contrib(cols: list[str]) -> np.ndarray:
        idxs = [ALL_FEATURES.index(c) for c in cols]
        return ((X[:, idxs] - means[idxs]) / scales[idxs]) @ coefs[idxs]

    c_party = block_contrib(PARTY_FEATURES)
    c_local = block_contrib(LOCAL_FEATURES)
    c_demo = block_contrib(DEMO_FEATURES)
    gbdt_res = model["gbdt"].predict(X)

    raw_pred = model["ridge"].intercept_ + c_party + c_local + c_demo + gbdt_res
    # Zero out uncontested slots in historical backtests; for 2027 keep active slots positive
    raw_pred = np.where(df_slice["contested_flag"].to_numpy() == 1, np.maximum(0.005, raw_pred), 0.0)

    out = df_slice[["year", "ac_no", "ac_name", "region", "party", "contested_flag", "y_share"]].copy()
    out["raw_pred"] = raw_pred
    out["party_loyalty_component"] = c_party
    out["local_connections_component"] = c_local + gbdt_res * 0.6
    out["demographics_component"] = c_demo + gbdt_res * 0.4

    # Normalize within each (year, ac_no) to sum to 1.0
    totals = out.groupby(["year", "ac_no"])["raw_pred"].transform("sum").replace(0, 1.0)
    out["pred_share"] = out["raw_pred"] / totals
    return out


def evaluate_backtest(preds: pd.DataFrame, actual_races: dict) -> dict:
    valid = preds.dropna(subset=["y_share"]).copy()
    mae = float(mean_absolute_error(valid["y_share"], valid["pred_share"]))
    rmse = float(math.sqrt(mean_squared_error(valid["y_share"], valid["pred_share"])))

    seat_hits = 0
    top2_hits = 0
    total_acs = 0
    per_ac = []
    for (yr, ac_no), grp in valid.groupby(["year", "ac_no"]):
        total_acs += 1
        pred_sorted = grp.sort_values("pred_share", ascending=False)
        act_sorted = grp.sort_values("y_share", ascending=False)
        pw = pred_sorted.iloc[0]["party"]
        aw = act_sorted.iloc[0]["party"]
        top2 = set(pred_sorted.iloc[:2]["party"])
        hit = int(pw == aw)
        seat_hits += hit
        top2_hits += int(aw in top2)
        per_ac.append(
            {
                "year": int(yr),
                "ac_no": int(ac_no),
                "ac_name": grp.iloc[0]["ac_name"],
                "actual_winner": aw,
                "pred_winner": pw,
                "hit": bool(hit),
                "actual_share": round(float(act_sorted.iloc[0]["y_share"]) * 100, 1),
                "pred_share": round(float(pred_sorted.iloc[0]["pred_share"]) * 100, 1),
            }
        )

    return {
        "n_acs": total_acs,
        "seat_accuracy": round(seat_hits / max(1, total_acs), 4),
        "seat_hits": seat_hits,
        "top2_accuracy": round(top2_hits / max(1, total_acs), 4),
        "mae_pct_pts": round(mae * 100, 2),
        "rmse_pct_pts": round(rmse * 100, 2),
        "sample_misses": [r for r in per_ac if not r["hit"]][:12],
    }


def main():
    df, ctx = build_feature_table()
    hist_df = df[df["year"] < 2027].dropna(subset=["y_share"]).copy()
    pred_2027_df = df[df["year"] == 2027].copy()

    # Temporal Leave-One-Election-Out Backtesting
    backtests = {}
    oof_frames = []
    for test_yr in (2012, 2017, 2022):
        tr = hist_df[hist_df["year"] != test_yr]
        te = hist_df[hist_df["year"] == test_yr]
        m_cv = fit_ensemble(tr)
        preds_te = predict_with_decomposition(m_cv, te)
        oof_frames.append(preds_te)
        backtests[str(test_yr)] = evaluate_backtest(preds_te, ctx["ac_races"])
        print(
            f"Backtest {test_yr}: Seat Acc = {backtests[str(test_yr)]['seat_hits']}/{backtests[str(test_yr)]['n_acs']} "
            f"({backtests[str(test_yr)]['seat_accuracy']*100:.1f}%) | "
            f"Top-2 = {backtests[str(test_yr)]['top2_accuracy']*100:.1f}% | "
            f"MAE = {backtests[str(test_yr)]['mae_pct_pts']:.2f} pts"
        )

    oof_all = pd.concat(oof_frames, ignore_index=True)
    # Empirical residual standard deviation by party for Monte Carlo calibration
    party_resid_sd = {}
    for p in MODEL_PARTIES:
        sub = oof_all[(oof_all["party"] == p) & (oof_all["contested_flag"] == 1)]
        resids = (sub["y_share"] - sub["pred_share"]).to_numpy()
        party_resid_sd[p] = round(float(np.std(resids)) if len(resids) > 5 else 0.04, 4)

    # Fit final production model on all historical cycles (2012, 2017, 2022)
    final_model = fit_ensemble(hist_df)
    preds_2027 = predict_with_decomposition(final_model, pred_2027_df)

    # Save artifacts
    with (DATA_DIR / "trained_model.pkl").open("wb") as f:
        pickle.dump({"model": final_model, "features": ALL_FEATURES, "party_resid_sd": party_resid_sd}, f)

    backtest_summary = {
        "years": backtests,
        "overall_oof_mae_pct_pts": round(float(mean_absolute_error(oof_all["y_share"], oof_all["pred_share"])) * 100, 2),
        "party_residual_sd": party_resid_sd,
        "feature_count": len(ALL_FEATURES),
    }
    (DATA_DIR / "backtest_report.json").write_text(json.dumps(backtest_summary, indent=2), encoding="utf-8")
    pred_2027_df.to_json(DATA_DIR / "ac_features_2027.json", orient="records", indent=2)
    preds_2027.to_json(DATA_DIR / "ml_baseline_2027.json", orient="records", indent=2)

    print("\n=== 2027 ML Deterministic Baseline Seat Tally ===")
    winners_27 = preds_2027.sort_values("pred_share", ascending=False).groupby("ac_no").first()
    print(winners_27["party"].value_counts().to_dict())
    panaji = preds_2027[preds_2027["ac_no"] == 11].sort_values("pred_share", ascending=False)
    print("\n=== AC 11 Panaji ML Breakdown ===")
    for _, r in panaji.head(6).iterrows():
        print(
            f"  {r['party']:4s}: {r['pred_share']*100:5.1f}% | "
            f"Party={r['party_loyalty_component']*100:+5.1f} | "
            f"Local={r['local_connections_component']*100:+5.1f} | "
            f"Demo={r['demographics_component']*100:+5.1f}"
        )


if __name__ == "__main__":
    main()