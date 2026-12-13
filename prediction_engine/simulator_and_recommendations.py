#!/usr/bin/env python3
"""Vectorized Hierarchical Monte Carlo Simulator, Counterfactual Flip Engine, and Real-Time Recommendations."""

from __future__ import annotations

import json
import math
import statistics
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import numpy as np

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"

ELECTIONS_JSON = Path("/Users/avaneesh/Goa/frontend_data/elections_by_ac.json")
AC_SUMMARY_JSON = Path("/Users/avaneesh/Goa/frontend_data/ac_summary.json")
MONGO_EXPORT = DATA_DIR / "mongo_elections_export.json"
PS_2027_JSON = DATA_DIR / "polling_stations_2027_draft.json"
RELIGION_JSON = DATA_DIR / "ac_religion_aggregates.json"
SLATE_2027_JSON = DATA_DIR / "candidate_slate_2027.json"
ML_BASELINE_JSON = DATA_DIR / "ml_baseline_2027.json"
AC_FEATURES_JSON = DATA_DIR / "ac_features_2027.json"
BACKTEST_JSON = DATA_DIR / "backtest_report.json"
FORM20_2022_JSON = DATA_DIR / "form20_2022_booths.json"
LIVE_SIGNALS_JSON = DATA_DIR / "live_signals.json"

MODEL_PARTIES = ["BJP", "INC", "MGP", "AAP", "GFP", "RGP", "SHS", "NCP", "AITC", "IND", "OTH"]
SLATE_6_PARTIES = ["BJP", "INC", "IND", "AAP", "SHS", "RGP"]
VIEWER_LENS_PARTIES = ["BJP", "INC", "MGP", "AAP", "GFP", "RGP", "SHS", "IND"]

REGION_OF_AC = {
    **{ac: "North Coastal" for ac in (1, 2, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15)},
    **{ac: "Bicholim-Sattari" for ac in (3, 16, 17, 18, 19)},
    **{ac: "Ponda-Mormugao" for ac in (20, 21, 22, 23, 24, 25, 26, 27)},
    **{ac: "Salcete" for ac in (28, 29, 30, 31, 32, 33, 34, 35)},
    **{ac: "Kushavati" for ac in (36, 37, 38, 39, 40)},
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


def default_live_signals() -> dict[str, Any]:
    """Default live scenario & ground signals (editable via API/UI)."""
    return {
        "scenario_name": "2027 Goa Structural + Ground Baseline",
        "simulations": 20000,
        "seed": 2027,
        "alliances": [],  # e.g. [["BJP", "MGP"], ["INC", "GFP"]]
        "state_swing_pts": {},  # e.g. {"BJP": 0.0, "INC": 0.0}
        "ac_overrides": {},  # Optional per-AC live candidate/momentum adjustments
        "polls": {},  # Optional live AC polls: {"11": {"shares": {...}, "weight": 0.35}}
    }


class PredictionEngine:
    """In-memory fast simulation, counterfactual, and booth-recommendation engine."""

    def __init__(self):
        self.ml_rows = json.loads(ML_BASELINE_JSON.read_text(encoding="utf-8"))
        self.feat_rows = json.loads(AC_FEATURES_JSON.read_text(encoding="utf-8"))
        self.slate = {int(k): v for k, v in json.loads(SLATE_2027_JSON.read_text(encoding="utf-8")).items()}
        self.ac_summary = {int(x["ac_no"]): x for x in json.loads(AC_SUMMARY_JSON.read_text(encoding="utf-8"))}
        self.elec_by_ac = {int(k): v for k, v in json.loads(ELECTIONS_JSON.read_text(encoding="utf-8")).items()}
        self.mongo = json.loads(MONGO_EXPORT.read_text(encoding="utf-8"))
        self.ps_2027 = json.loads(PS_2027_JSON.read_text(encoding="utf-8"))
        self.religion = {int(k): v for k, v in json.loads(RELIGION_JSON.read_text(encoding="utf-8")).items()}
        self.backtest = json.loads(BACKTEST_JSON.read_text(encoding="utf-8")) if BACKTEST_JSON.exists() else {}
        self.form20_2022 = (
            {int(k): v for k, v in json.loads(FORM20_2022_JSON.read_text(encoding="utf-8")).items()}
            if FORM20_2022_JSON.exists()
            else {}
        )

        # Index baseline shares & decompositions by (ac_no, party)
        self.base_by_ac: dict[int, dict[str, dict]] = defaultdict(dict)
        for r in self.ml_rows:
            self.base_by_ac[int(r["ac_no"])][r["party"]] = r

        self.feat_by_ac: dict[int, dict[str, dict]] = defaultdict(dict)
        for r in self.feat_rows:
            self.feat_by_ac[int(r["ac_no"])][r["party"]] = r

        # Index booth stats (2026) and polling stations (2027 draft)
        self.booths_2026: dict[tuple[int, int], dict] = {}
        for b in self.mongo["booth_stats"]:
            self.booths_2026[(int(b["ac_number"]), int(b["part_number"]))] = b

        self.ps_by_ac: dict[int, list[dict]] = defaultdict(list)
        for p in self.ps_2027:
            self.ps_by_ac[int(p["ac_no"])].append(p)

        # Precompute AC volatility & expected turnout
        self.ac_volatility: dict[int, float] = {}
        self.ac_turnout_est: dict[int, float] = {}
        self.ac_electors_2027: dict[int, int] = {}
        for ac_no in range(1, 41):
            gens = [
                r for r in self.elec_by_ac[ac_no]
                if r.get("election_subtype") == "general" and r.get("year") in (2012, 2017, 2022)
            ]
            gens.sort(key=lambda x: x["year"])
            turnouts = [float(r["turnout_pct"]) for r in gens if r.get("turnout_pct")]
            self.ac_turnout_est[ac_no] = round(statistics.mean(turnouts) / 100.0, 4) if turnouts else 0.80

            ps_list = self.ps_by_ac.get(ac_no, [])
            tot27 = sum(p["draft_2027_total"] for p in ps_list) if ps_list else int(self.ac_summary[ac_no]["total_voters"])
            self.ac_electors_2027[ac_no] = tot27

            # Volatility from historical BJP/INC swings
            diffs = []
            for i in range(1, len(gens)):
                for p in ("BJP", "INC", "MGP"):
                    s1 = sum(c.get("vote_pct", 0) for c in gens[i]["candidates"] if norm_party(c.get("party")) == p)
                    s0 = sum(c.get("vote_pct", 0) for c in gens[i - 1]["candidates"] if norm_party(c.get("party")) == p)
                    diffs.append(abs(s1 - s0) / 100.0)
            mean_diff = statistics.mean(diffs) if diffs else 0.06
            self.ac_volatility[ac_no] = max(0.75, min(1.45, mean_diff / 0.06))

        # Index historical booth-level results per AC (2022 OCR if available, else 2017 + 2012 Form 20)
        self.booth_history_by_ac: dict[int, dict[int, dict]] = defaultdict(dict)
        for ac_no in range(1, 41):
            # Gather 2012, 2017 from elections_by_ac.json and 2022 from form20_2022_booths.json
            for yr in (2012, 2017):
                r = next((x for x in self.elec_by_ac[ac_no] if x.get("year") == yr and x.get("election_subtype") == "general"), None)
                for b in (r or {}).get("booth_results") or []:
                    pn = int(b["part_number"])
                    entry = self.booth_history_by_ac[ac_no].setdefault(pn, {"ps_name": b.get("ps_name"), "years": {}})
                    tot_v = max(1, int(b.get("valid_votes") or 1))
                    shares = Counter()
                    for cv in b.get("candidate_votes") or []:
                        shares[norm_party(cv.get("party"))] += int(cv.get("votes") or 0) / tot_v
                    sorted_s = sorted(shares.items(), key=lambda kv: -kv[1])
                    margin_pct = (sorted_s[0][1] - (sorted_s[1][1] if len(sorted_s) > 1 else 0.0)) * 100.0
                    entry["years"][yr] = {
                        "valid_votes": tot_v,
                        "winner_party": sorted_s[0][0] if sorted_s else None,
                        "margin_pct": round(margin_pct, 2),
                        "shares": {p: round(shares.get(p, 0.0) * 100.0, 2) for p in MODEL_PARTIES if shares.get(p, 0.0) > 0},
                    }
            if ac_no in self.form20_2022:
                for b in self.form20_2022[ac_no].get("booths") or []:
                    pn = int(b["part_number"])
                    entry = self.booth_history_by_ac[ac_no].setdefault(pn, {"ps_name": None, "years": {}})
                    tot_v = max(1, int(b.get("valid_votes") or 1))
                    shares = Counter()
                    for cv in b.get("candidate_votes") or []:
                        shares[norm_party(cv.get("party"))] += int(cv.get("votes") or 0) / tot_v
                    sorted_s = sorted(shares.items(), key=lambda kv: -kv[1])
                    margin_pct = (sorted_s[0][1] - (sorted_s[1][1] if len(sorted_s) > 1 else 0.0)) * 100.0
                    entry["years"][2022] = {
                        "valid_votes": tot_v,
                        "winner_party": sorted_s[0][0] if sorted_s else None,
                        "margin_pct": round(margin_pct, 2),
                        "shares": {p: round(shares.get(p, 0.0) * 100.0, 2) for p in MODEL_PARTIES if shares.get(p, 0.0) > 0},
                    }

    def _effective_shares(self, signals: dict[str, Any]) -> np.ndarray:
        """Compute (40, P) adjusted share matrix incorporating state swings, alliances, AC overrides, and polls."""
        P = len(MODEL_PARTIES)
        p_idx = {p: i for i, p in enumerate(MODEL_PARTIES)}
        mat = np.zeros((40, P), dtype=np.float64)

        state_swing = signals.get("state_swing_pts") or {}
        alliances = signals.get("alliances") or []
        ac_overrides = signals.get("ac_overrides") or {}
        polls = signals.get("polls") or {}

        for ac_no in range(1, 41):
            row = np.array([self.base_by_ac[ac_no][p]["pred_share"] for p in MODEL_PARTIES], dtype=np.float64)

            # 1. Apply alliances (senior + junior partner seat-sharing transfer)
            for pair in alliances:
                if len(pair) != 2:
                    continue
                lead, junior = pair[0], pair[1]
                if lead in p_idx and junior in p_idx:
                    li, ji = p_idx[lead], p_idx[junior]
                    if row[ji] > 0:
                        # In seats where junior is stronger or incumbent, keep junior; otherwise consolidate to lead
                        feat_j = self.feat_by_ac[ac_no].get(junior, {})
                        feat_l = self.feat_by_ac[ac_no].get(lead, {})
                        if feat_j.get("is_incumbent_mla") == 1 and feat_l.get("is_incumbent_mla") != 1:
                            row[ji] += row[li] * 0.85
                            row[p_idx["OTH"]] += row[li] * 0.15
                            row[li] = 0.0
                        else:
                            row[li] += row[ji] * 0.85
                            row[p_idx["IND"]] += row[ji] * 0.10
                            row[p_idx["OTH"]] += row[ji] * 0.05
                            row[ji] = 0.0

            # 2. Apply statewide swing (percentage points)
            for p, delta_pts in state_swing.items():
                if p in p_idx and row[p_idx[p]] > 0:
                    row[p_idx[p]] = max(0.0, row[p_idx[p]] + float(delta_pts) / 100.0)

            # 3. Apply AC-specific candidate/local overrides
            ov = ac_overrides.get(str(ac_no)) or ac_overrides.get(ac_no)
            if ov:
                for p, delta_pts in (ov.get("party_deltas_pts") or {}).items():
                    if p in p_idx:
                        row[p_idx[p]] = max(0.0, row[p_idx[p]] + float(delta_pts) / 100.0)
                for p in ov.get("drop_parties") or []:
                    if p in p_idx and row[p_idx[p]] > 0:
                        # Redistribute dropped party proportionally among remaining active contenders
                        dropped = row[p_idx[p]]
                        row[p_idx[p]] = 0.0
                        if row.sum() > 0:
                            row += dropped * (row / row.sum())

            # 4. Blend live AC polling if provided
            poll = polls.get(str(ac_no)) or polls.get(ac_no)
            if poll and poll.get("shares"):
                w = min(0.75, max(0.05, float(poll.get("weight", 0.35))))
                p_vec = np.array([float(poll["shares"].get(p, row[i])) for i, p in enumerate(MODEL_PARTIES)])
                if p_vec.sum() > 0:
                    p_vec /= p_vec.sum()
                    row = (1.0 - w) * row + w * p_vec

            s = row.sum()
            mat[ac_no - 1] = row / s if s > 0 else row
        return mat

    def simulate(self, signals: dict[str, Any] | None = None) -> dict[str, Any]:
        """Run vectorized 10,000-election Monte Carlo simulation across all 40 ACs."""
        sig = {**default_live_signals(), **(signals or {})}
        n_sims = int(sig.get("simulations", 10000))
        seed = int(sig.get("seed", 2027))
        rng = np.random.default_rng(seed)

        base_mat = self._effective_shares(sig)  # (40, P)
        P = len(MODEL_PARTIES)

        resid_sd = self.backtest.get("party_residual_sd") or {}
        party_sds = np.array([max(0.015, min(0.075, float(resid_sd.get(p, 0.04)))) for p in MODEL_PARTIES])

        # Hierarchical shock components (zero-mean across parties to stay sum-preserving)
        # 1. Statewide shock: (S, 1, P)
        state_shock = rng.normal(0.0, 0.018, size=(n_sims, 1, P))
        state_shock -= state_shock.mean(axis=2, keepdims=True)

        # 2. Sub-regional shock: 5 regions -> (S, 40, P)
        regions = sorted(set(REGION_OF_AC.values()))
        reg_idx = np.array([regions.index(REGION_OF_AC[ac]) for ac in range(1, 41)])
        reg_draws = rng.normal(0.0, 0.022, size=(n_sims, len(regions), P))
        reg_draws -= reg_draws.mean(axis=2, keepdims=True)
        reg_shock = reg_draws[:, reg_idx, :]

        # 3. Seat/Candidate local shock: (S, 40, P) scaled by AC volatility & empirical party SD
        vols = np.array([self.ac_volatility[ac] for ac in range(1, 41)])[:, None]  # (40, 1)
        local_sd = (party_sds[None, :] * 0.65) * vols  # (40, P)
        local_shock = rng.normal(0.0, local_sd[None, :, :], size=(n_sims, 40, P))

        # Apply shocks only to active parties (share > 0.002)
        active_mask = (base_mat > 0.002)[None, :, :]
        sim_shares = np.where(active_mask, np.maximum(0.0, base_mat[None, :, :] + state_shock + reg_shock + local_shock), 0.0)
        sim_totals = np.maximum(1e-9, sim_shares.sum(axis=2, keepdims=True))
        sim_shares = sim_shares / sim_totals  # (S, 40, P)

        # Winners per simulation: (S, 40)
        winners = np.argmax(sim_shares, axis=2)

        # Aggregate state-level seat distributions
        seat_counts = np.zeros((n_sims, P), dtype=np.int32)
        for pi in range(P):
            seat_counts[:, pi] = (winners == pi).sum(axis=1)

        seat_ranges = []
        for pi, party in enumerate(MODEL_PARTIES):
            vals = np.sort(seat_counts[:, pi])
            if vals[-1] == 0:
                continue
            largest_mask = np.argmax(seat_counts, axis=1) == pi
            seat_ranges.append(
                {
                    "party": party,
                    "p10": int(vals[int(0.10 * n_sims)]),
                    "p50": int(vals[int(0.50 * n_sims)]),
                    "p90": int(vals[int(0.90 * n_sims)]),
                    "mean": round(float(vals.mean()), 1),
                    "majority_prob": round(float((vals >= 21).mean()), 3),
                    "largest_prob": round(float(largest_mask.mean()), 3),
                }
            )
        seat_ranges.sort(key=lambda x: (-x["p50"], -x["mean"], x["party"]))

        # Per-AC detailed forecast + Party-vs-Local decomposition
        ac_forecasts = []
        for ac_no in range(1, 41):
            i = ac_no - 1
            win_counts = Counter(int(w) for w in winners[:, i])
            probs = {MODEL_PARTIES[pi]: round(cnt / n_sims, 3) for pi, cnt in win_counts.items()}
            p10 = np.percentile(sim_shares[:, i, :], 10, axis=0)
            p50 = np.percentile(sim_shares[:, i, :], 50, axis=0)
            p90 = np.percentile(sim_shares[:, i, :], 90, axis=0)

            sorted_p = sorted(probs.items(), key=lambda kv: -kv[1])
            fav_party, fav_prob = sorted_p[0]
            runner_party = sorted_p[1][0] if len(sorted_p) > 1 else None

            est_polled = int(round(self.ac_electors_2027[ac_no] * self.ac_turnout_est[ac_no]))
            fav_idx = MODEL_PARTIES.index(fav_party)
            run_idx = MODEL_PARTIES.index(runner_party) if runner_party else fav_idx
            proj_margin_pct = round(float((p50[fav_idx] - p50[run_idx]) * 100.0), 2) if runner_party else 0.0
            proj_margin_votes = int(round(est_polled * proj_margin_pct / 100.0))

            # Party Loyalty vs Local Connections decomposition
            slate_info = self.slate[ac_no]
            candidates_detail = {}
            for pi, p in enumerate(MODEL_PARTIES):
                b_row = self.base_by_ac[ac_no][p]
                f_row = self.feat_by_ac[ac_no][p]
                slot = slate_info["slots"].get(p, {})
                if p in SLATE_6_PARTIES or p50[pi] >= 0.015 or probs.get(p, 0) > 0:
                    candidates_detail[p] = {
                        "party": p,
                        "candidate_name": slot.get("name") or f"{p} Candidate",
                        "role": slot.get("role") or ("Active Contender" if p50[pi] >= 0.01 else "Standard Slate"),
                        "is_incumbent": bool(slot.get("is_incumbent_mla")),
                        "switched_since_2022": bool(slot.get("switched_since_2022")),
                        "win_prob": probs.get(p, 0.0),
                        "share_p10": round(float(p10[pi]) * 100.0, 1),
                        "share_p50": round(float(p50[pi]) * 100.0, 1),
                        "share_p90": round(float(p90[pi]) * 100.0, 1),
                        "est_votes_p50": int(round(est_polled * float(p50[pi]))),
                        "decomposition": {
                            "party_loyalty_pts": round(float(b_row["party_loyalty_component"]) * 100.0, 1),
                            "local_connections_pts": round(float(b_row["local_connections_component"]) * 100.0, 1),
                            "demographics_pts": round(float(b_row["demographics_component"]) * 100.0, 1),
                            "ls_2024_share_pct": round(float(f_row["ls_share"]) * 100.0, 1),
                            "zp_2025_share_pct": round(float(f_row["zp_share"]) * 100.0, 1),
                            "mp_vs_mla_gap_pts": round(float(f_row["mp_vs_mla_gap"]) * 100.0, 1),
                        },
                    }

            status_tier = (
                "Safe" if fav_prob >= 0.75
                else "Likely" if fav_prob >= 0.60
                else "Lean" if fav_prob >= 0.50
                else "Toss-Up"
            )

            # Party Loyalty vs Local Dominance verdict for this AC
            fav_dec = candidates_detail[fav_party]["decomposition"]
            local_weight = abs(fav_dec["local_connections_pts"])
            party_weight = abs(fav_dec["party_loyalty_pts"])
            driver_type = (
                "Local Candidate & Connections Driven"
                if local_weight > party_weight * 0.85 or fav_party == "IND"
                else "Party Loyalty Driven"
                if party_weight > local_weight * 1.4
                else "Balanced Party + Local Network"
            )

            ac_forecasts.append(
                {
                    "ac_no": ac_no,
                    "ac_name": slate_info["ac_name"],
                    "region": REGION_OF_AC[ac_no],
                    "current_mla": slate_info.get("current_mla"),
                    "current_party": slate_info.get("current_party"),
                    "seat_status": slate_info.get("status"),
                    "electors_2027_draft": self.ac_electors_2027[ac_no],
                    "est_turnout_pct": round(self.ac_turnout_est[ac_no] * 100.0, 1),
                    "est_votes_polled": est_polled,
                    "favorite": fav_party,
                    "favorite_prob": fav_prob,
                    "runner_up": runner_party,
                    "proj_margin_pct": proj_margin_pct,
                    "proj_margin_votes": proj_margin_votes,
                    "competitiveness": status_tier,
                    "driver_type": driver_type,
                    "top": [{"party": p, "prob": pr} for p, pr in sorted_p[:4]],
                    "candidates": candidates_detail,
                }
            )

        return {
            "target": "2027 Goa Assembly Election",
            "simulations": n_sims,
            "majority_seats": 21,
            "signals_applied": sig,
            "seat_ranges": seat_ranges,
            "baseline_seats": dict(Counter(a["favorite"] for a in ac_forecasts)),
            "acs": ac_forecasts,
            "backtest": self.backtest,
        }

    def analyze_party_lens(self, ac_no: int, party: str, sim_result: dict[str, Any] | None = None) -> dict[str, Any]:
        """Generate counterfactual flip conditions & real-time booth/demographic recommendations for `(ac_no, party)`."""
        party = norm_party(party)
        sim = sim_result or self.simulate()
        ac_pred = next(a for a in sim["acs"] if a["ac_no"] == ac_no)
        cands = ac_pred["candidates"]

        # Ensure selected party exists in view even if minor
        if party not in cands:
            b_row = self.base_by_ac[ac_no][party]
            f_row = self.feat_by_ac[ac_no][party]
            cands[party] = {
                "party": party,
                "candidate_name": f"{party} Candidate",
                "role": "Challenger",
                "is_incumbent": False,
                "win_prob": 0.0,
                "share_p10": 0.0,
                "share_p50": round(b_row["pred_share"] * 100.0, 1),
                "share_p90": round(b_row["pred_share"] * 100.0 + 3.0, 1),
                "est_votes_p50": int(round(ac_pred["est_votes_polled"] * b_row["pred_share"])),
                "decomposition": {
                    "party_loyalty_pts": round(b_row["party_loyalty_component"] * 100.0, 1),
                    "local_connections_pts": round(b_row["local_connections_component"] * 100.0, 1),
                    "demographics_pts": round(b_row["demographics_component"] * 100.0, 1),
                    "ls_2024_share_pct": round(f_row["ls_share"] * 100.0, 1),
                    "zp_2025_share_pct": round(f_row["zp_share"] * 100.0, 1),
                    "mp_vs_mla_gap_pts": round(f_row["mp_vs_mla_gap"] * 100.0, 1),
                },
            }

        target = cands[party]
        leader_p = ac_pred["favorite"]
        leader = cands[leader_p]
        est_polled = ac_pred["est_votes_polled"]
        is_leading = (leader_p == party)

        # 1. Counterfactual Flip / Defense Math
        if not is_leading:
            gap_pts = round(leader["share_p50"] - target["share_p50"], 1)
            # In a 2-way transfer (1 pt from leader to target closes 2 pts of margin)
            direct_swing_needed = round(gap_pts / 2.0 + 0.5, 1)
            votes_gap = int(round(est_polled * gap_pts / 100.0))
            votes_to_flip = int(round(est_polled * direct_swing_needed / 100.0))

            # Check alliance / vote-splitting opportunities among non-leading contenders
            split_allies = [
                (p, c["share_p50"])
                for p, c in cands.items()
                if p not in (party, leader_p, "OTH") and c["share_p50"] >= 3.0
            ]
            split_allies.sort(key=lambda kv: -kv[1])

            flip_conditions = [
                f"Close a {gap_pts:.1f} pt deficit (~{votes_gap:,} votes) against {leader_p} ({leader['candidate_name']}).",
                f"Direct Head-to-Head Path: Shifting {direct_swing_needed:.1f}% of polled votes (~{votes_to_flip:,} voters) directly from {leader_p} to {party} flips the lead.",
            ]
            if split_allies:
                top_ally, ally_sh = split_allies[0]
                if ally_sh >= direct_swing_needed * 0.85:
                    flip_conditions.append(
                        f"Coalition / Consolidation Path: {top_ally} holds {ally_sh:.1f}% (~{int(est_polled * ally_sh / 100):,} votes). Consolidating ~80% of {top_ally}'s base puts {party} within striking distance or ahead."
                    )
            if leader_p == "IND" or cands.get("IND", {}).get("share_p50", 0) >= 10.0:
                ind_sh = cands.get("IND", {}).get("share_p50", 0)
                flip_conditions.append(
                    f"Independent / Rebel Factor: IND holds {ind_sh:.1f}% in this AC — local candidate dynamics outweigh party branding here."
                )
        else:
            runner_p = ac_pred["runner_up"] or "INC"
            runner = cands.get(runner_p, {"share_p50": 0.0, "candidate_name": runner_p})
            margin_pts = round(target["share_p50"] - runner["share_p50"], 1)
            vuln_swing = round(margin_pts / 2.0 + 0.3, 1)
            flip_conditions = [
                f"{party} leads {runner_p} ({runner['candidate_name']}) by {margin_pts:.1f} pts (~{int(est_polled * margin_pts / 100):,} votes).",
                f"Vulnerability Threshold: A {vuln_swing:.1f}% net swing toward {runner_p} (~{int(est_polled * vuln_swing / 100):,} voters switching) flips the seat.",
            ]
            if target["switched_since_2022"]:
                flip_conditions.append(
                    "Defection Retention Risk: Current MLA switched parties since 2022; retaining >75% of personal booth strongholds is critical."
                )

        # 2. Booth-Level Priority Targets (from 2012/2017/2022 Form 20 + Draft Roll 2027)
        booth_targets = self._rank_target_booths(ac_no, party)

        # 3. Demographic & Party-Momentum Recommendations
        f_row = self.feat_by_ac[ac_no][party]
        rel = self.religion.get(ac_no, {})
        summ = self.ac_summary[ac_no]
        youth_pct = round(f_row["youth_pct"] * 100.0, 1)
        senior_pct = round(f_row["senior_pct"] * 100.0, 1)
        growth_pct = round(f_row["growth_22_27"] * 100.0, 1)
        mp_mla_gap = round(f_row["mp_vs_mla_gap"] * 100.0, 1)
        zp_trend = round(f_row["zp_trend"] * 100.0, 1)

        recommendations = []
        if abs(mp_mla_gap) >= 4.0:
            if mp_mla_gap > 0:
                recommendations.append(
                    {
                        "lever": "Convert MP Party Loyalty into MLA Votes",
                        "priority": "High",
                        "detail": f"{party} scored {mp_mla_gap:+.1f} pts higher in 2024 Lok Sabha than its 2022 Assembly baseline here. Focus on local candidate visibility and Panchayat/booth workers to capture loyal party voters who split tickets locally.",
                    }
                )
            else:
                recommendations.append(
                    {
                        "lever": "Protect Local Candidate Base (Outperforms Party Brand)",
                        "priority": "High",
                        "detail": f"MLA/local vote runs {abs(mp_mla_gap):.1f} pts ahead of the 2024 LS party baseline. Campaign should emphasize local constituency delivery and personal connections over national messaging.",
                    }
                )

        if abs(zp_trend) >= 2.0:
            recommendations.append(
                {
                    "lever": "2025 Zilla Panchayat Momentum Signal",
                    "priority": "Medium",
                    "detail": f"{party}'s ZP grassroots share shifted {zp_trend:+.1f} pts between 2020 and Dec 2025 in this AC's ZP belt.",
                }
            )

        if youth_pct >= 12.0 or growth_pct >= 4.0:
            recommendations.append(
                {
                    "lever": "Youth & Newly Enrolled Voter Drive",
                    "priority": "High",
                    "detail": f"18–25 voters make up {youth_pct:.1f}% of the roll, and the electorate grew {growth_pct:+.1f}% from 2022 to the 2027 Draft Roll. Prioritize first-time voter mobilization in high-growth booths.",
                }
            )

        if senior_pct >= 24.0:
            recommendations.append(
                {
                    "lever": "Senior Citizen & Household Turnout Operations",
                    "priority": "Medium",
                    "detail": f"{senior_pct:.1f}% of electors are 60+ across {summ.get('total_households', 0):,} households; assisted polling-day turnout and welfare/healthcare outreach carry outsized impact.",
                }
            )

        if booth_targets["swing_booths"]:
            top_b = booth_targets["swing_booths"][0]
            recommendations.append(
                {
                    "lever": "Micro-Target Razor-Thin Swing Booths",
                    "priority": "High",
                    "detail": f"Focus ground committees on the {len(booth_targets['swing_booths'])} tightest battleground booths (starting with Part {top_b['part_number']}: {top_b['ps_name']}, historical margin {top_b['margin_pct']:.1f}%).",
                }
            )

        return {
            "ac_no": ac_no,
            "ac_name": ac_pred["ac_name"],
            "viewer_party": party,
            "is_leading": is_leading,
            "win_prob": target["win_prob"],
            "share_range_pct": [target["share_p10"], target["share_p50"], target["share_p90"]],
            "est_votes_p50": target["est_votes_p50"],
            "decomposition": target["decomposition"],
            "driver_type": ac_pred["driver_type"],
            "flip_conditions": flip_conditions,
            "recommendations": recommendations,
            "target_booths": booth_targets,
            "ac_demographics_context": {
                "youth_18_25_pct": youth_pct,
                "senior_60_plus_pct": senior_pct,
                "roll_growth_22_27_pct": growth_pct,
                "community_shares_pct": {
                    "Hindu": rel.get("hindu_pct"),
                    "Catholic": rel.get("catholic_pct"),
                    "Muslim": rel.get("muslim_pct"),
                },
            },
        }

    def _rank_target_booths(self, ac_no: int, party: str) -> dict[str, list[dict]]:
        ps_lookup = {int(p["part_number"]): p for p in self.ps_by_ac.get(ac_no, [])}
        hist_map = self.booth_history_by_ac.get(ac_no, {})
        rows = []
        for pn, ps in ps_lookup.items():
            b26 = self.booths_2026.get((ac_no, pn), {})
            bh = hist_map.get(pn, {})
            yrs = bh.get("years") or {}
            latest_yr = max(yrs) if yrs else None
            latest = yrs.get(latest_yr, {}) if latest_yr else {}
            party_sh = latest.get("shares", {}).get(party, 0.0)
            margin_pct = latest.get("margin_pct", 99.0)
            tot27 = int(ps.get("draft_2027_total") or b26.get("total_voters") or 0)
            tot26 = int(b26.get("total_voters") or tot27 or 1)
            youth_pct = round((b26.get("age_18_25", 0) / max(1, tot26)) * 100.0, 1)
            growth_pct = round(((tot27 - tot26) / max(1, tot26)) * 100.0, 1)
            rows.append(
                {
                    "part_number": pn,
                    "ps_name": ps.get("ps_name") or bh.get("ps_name") or f"Part {pn}",
                    "electors_2027": tot27,
                    "roll_growth_26_27_pct": growth_pct,
                    "youth_pct": youth_pct,
                    "latest_hist_year": latest_yr,
                    "latest_winner": latest.get("winner_party"),
                    "margin_pct": margin_pct,
                    "party_share_pct": party_sh,
                }
            )

        swing = sorted([r for r in rows if r["latest_hist_year"] is not None], key=lambda x: (x["margin_pct"], -x["electors_2027"]))[:5]
        stronghold = sorted([r for r in rows if r["party_share_pct"] > 0], key=lambda x: (-x["party_share_pct"], -x["electors_2027"]))[:5]
        growth = sorted(rows, key=lambda x: (-x["roll_growth_26_27_pct"], -x["youth_pct"], -x["electors_2027"]))[:5]
        return {
            "swing_booths": swing,
            "mobilization_strongholds": stronghold,
            "high_growth_youth_booths": growth,
        }


def main():
    eng = PredictionEngine()
    sim = eng.simulate()
    print("=== 2027 Monte Carlo Seat Ranges ===")
    for r in sim["seat_ranges"]:
        print(f"  {r['party']:4s}: median={r['p50']:2d} (P10={r['p10']:2d}, P90={r['p90']:2d}) | maj_prob={r['majority_prob']*100:5.1f}%")
    print("\n=== Sample AC Lens: AC 11 Panaji (BJP vs IND) ===")
    for p in ("IND", "BJP", "INC"):
        lens = eng.analyze_party_lens(11, p, sim)
        print(f"\nViewer={p}: win_prob={lens['win_prob']*100:.1f}%, share={lens['share_range_pct']}")
        for fc in lens["flip_conditions"]:
            print("  Flip:", fc)
        for rec in lens["recommendations"][:2]:
            print("  Rec:", rec["lever"], "->", rec["detail"])

    out_path = DATA_DIR / "simulation_2027_snapshot.json"
    out_path.write_text(json.dumps(sim, indent=2), encoding="utf-8")
    print(f"\nSaved {out_path}")


if __name__ == "__main__":
    main()