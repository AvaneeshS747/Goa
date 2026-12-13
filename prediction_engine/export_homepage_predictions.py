#!/usr/bin/env python3
"""Export ML-calibrated 2027 predictions, party-lens counterfactuals, and booth targets into homepage/assets/data.json."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))

from prediction_engine.simulator_and_recommendations import (
    LIVE_SIGNALS_JSON,
    VIEWER_LENS_PARTIES,
    PredictionEngine,
    default_live_signals,
)

HOMEPAGE_DATA = Path("/Users/avaneesh/Goa/homepage/assets/data.json")


def main():
    eng = PredictionEngine()
    signals = (
        json.loads(LIVE_SIGNALS_JSON.read_text(encoding="utf-8"))
        if LIVE_SIGNALS_JSON.exists()
        else default_live_signals()
    )
    sim = eng.simulate(signals)

    data = json.loads(HOMEPAGE_DATA.read_text(encoding="utf-8"))

    # Add SHS to party_meta if missing
    if "SHS" not in data["party_meta"]:
        data["party_meta"]["SHS"] = {
            "label": "SHS",
            "full": "Shiv Sena",
            "color": "#d6682c",
        }

    # Enrich each AC in forecast with full prediction infosheet & 8 party lenses
    enriched_acs = []
    for ac_pred in sim["acs"]:
        ac_no = ac_pred["ac_no"]
        baseline_map = {
            p: round(eng.base_by_ac[ac_no][p]["pred_share"], 6)
            for p in eng.base_by_ac[ac_no]
        }

        party_lenses = {}
        for vp in VIEWER_LENS_PARTIES:
            lens = eng.analyze_party_lens(ac_no, vp, sim)
            # Keep top 3 booths per bucket to keep data.json crisp
            tb = lens["target_booths"]
            party_lenses[vp] = {
                "is_leading": lens["is_leading"],
                "win_prob": lens["win_prob"],
                "share_range_pct": lens["share_range_pct"],
                "est_votes_p50": lens["est_votes_p50"],
                "decomposition": lens["decomposition"],
                "flip_conditions": lens["flip_conditions"],
                "recommendations": lens["recommendations"],
                "target_booths": {
                    "swing_booths": tb["swing_booths"][:3],
                    "mobilization_strongholds": tb["mobilization_strongholds"][:3],
                    "high_growth_youth_booths": tb["high_growth_youth_booths"][:3],
                },
                "ac_demographics_context": lens["ac_demographics_context"],
            }

        enriched_acs.append(
            {
                **ac_pred,
                "baseline": baseline_map,
                "party_lenses": party_lenses,
            }
        )

    bt = sim.get("backtest", {})
    yr_bt = bt.get("years", {})
    bt_str = ", ".join(
        f"{yr}: {info['seat_hits']}/{info['n_acs']} seats ({info['top2_accuracy']*100:.0f}% top-2)"
        for yr, info in sorted(yr_bt.items())
    )

    data["forecast"] = {
        "target": "2027 Goa Assembly Election (ML + Hierarchical Simulation)",
        "simulations": sim["simulations"],
        "seed": signals.get("seed", 2027),
        "majority_seats": 21,
        "baseline_seats": sim["baseline_seats"],
        "actual_2022_seats": data["forecast"].get("actual_2022_seats", {}),
        "seat_ranges": sim["seat_ranges"],
        "acs": enriched_acs,
        "backtest": bt,
        "method": {
            "baseline": (
                "ML ensemble (Ridge + Gradient Boosted Residual) trained on 2002–2022 Assembly, "
                "2009 & 2024 Lok Sabha AC segments, 2015–2025 Zilla Panchayat, 2012/2017 Form 20 booths, "
                "official 2026 Vidhan Sabha MLA party status, MyNeta affidavits, and 2026–2027 Draft Roll demographics."
            ),
            "uncertainty": (
                f"10,000 correlated hierarchical Monte Carlo elections calibrated on out-of-sample residual variance. "
                f"Backtest: {bt_str}."
            ),
            "note": "Model decomposes MP-level party loyalty vs MLA-level local connections; interactive overrides run live.",
        },
    }

    HOMEPAGE_DATA.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"Updated {HOMEPAGE_DATA} ({HOMEPAGE_DATA.stat().st_size / 1024:.1f} KB)")


if __name__ == "__main__":
    main()