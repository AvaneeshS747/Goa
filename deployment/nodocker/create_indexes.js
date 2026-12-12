// Create missing supporting indexes for Goa API queries after mongorestore.
// Safe and idempotent to run multiple times against MongoDB 4.4, 7.0, 8.0, or 9.0.
//
// Usage:
//   mongosh "$ADMIN_MONGO_URI" --file create_indexes.js
// Or with custom DB names:
//   ELECTORS_DB=goa_electors_db ELECTIONS_DB=goa_elections_db mongosh "$ADMIN_MONGO_URI" --file create_indexes.js

const electorsDbName = (typeof process !== "undefined" && process.env && process.env.ELECTORS_DB) || "goa_electors_db";
const electionsDbName = (typeof process !== "undefined" && process.env && process.env.ELECTIONS_DB) || "goa_elections_db";

const electorsDb = db.getSiblingDB(electorsDbName);
const electionsDb = db.getSiblingDB(electionsDbName);

function ensureIndex(collection, keys, options) {
  const opts = Object.assign({ background: true }, options || {});
  const name = collection.createIndex(keys, opts);
  print(`[${collection.getDB().getName()}.${collection.getName()}] ensured index: ${name}`);
}

// 1. households: support /api/analysis/households sort ([ac_number, part_number, _id]) and size filter
ensureIndex(electorsDb.households, { ac_number: 1, part_number: 1, _id: 1 }, { name: "ac_number_1_part_number_1__id_1" });
ensureIndex(electorsDb.households, { total_voters: 1, ac_number: 1, part_number: 1 }, { name: "total_voters_1_ac_number_1_part_number_1" });

// 2. voters: turn distinct("status") and distinct("relative_type") in /filters from COLLSCAN into DISTINCT_SCAN
ensureIndex(electorsDb.voters, { status: 1 }, { name: "status_1" });
ensureIndex(electorsDb.voters, { relative_type: 1 }, { name: "relative_type_1" });

// 3. assembly_results: support /api/elections/results, turnout, margins, and maps/constituency-summary
ensureIndex(electionsDb.assembly_results, { election_subtype: 1, year: -1, ac_no: 1 }, { name: "election_subtype_1_year_-1_ac_no_1" });
ensureIndex(electionsDb.assembly_results, { election_subtype: 1, delimitation: 1, year: -1 }, { name: "election_subtype_1_delimitation_1_year_-1" });
ensureIndex(electionsDb.assembly_results, { election_subtype: 1, margin_pct: 1 }, { name: "election_subtype_1_margin_pct_1" });

// 4. vp_results: support district and taluka queries without COLLSCAN
ensureIndex(electionsDb.vp_results, { district: 1, year: -1 }, { name: "district_1_year_-1" });
ensureIndex(electionsDb.vp_results, { taluka: 1, year: -1 }, { name: "taluka_1_year_-1" });

// 5. municipal_results: support body_short and district queries without COLLSCAN
ensureIndex(electionsDb.municipal_results, { body_short: 1, year: -1 }, { name: "body_short_1_year_-1" });
ensureIndex(electionsDb.municipal_results, { district: 1, year: -1 }, { name: "district_1_year_-1" });

// 6. zp_results: support district filter
ensureIndex(electionsDb.zp_results, { district: 1, year: -1 }, { name: "district_1_year_-1" });

print("All Goa supporting indexes verified/created.");
