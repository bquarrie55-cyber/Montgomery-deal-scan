#!/usr/bin/env python3
"""Montgomery BRRRR deal scan.

One RentCast listings call per run, first-pass math on every new listing in the
target ZIPs, rent and value AVM calls for the top few, then a short
results/latest.json for the sheet step to read. Settings live in config.json;
see README.md.

The RentCast key is read only from the RENTCAST_API_KEY environment variable
(a GitHub Actions repo secret). It is never printed or written to disk.
"""

import argparse
import calendar
import datetime as dt
import json
import math
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
API = "https://api.rentcast.io/v1"


# ---------------------------------------------------------------- files

def load_json(path, default):
    p = ROOT / path
    if not p.exists():
        return default
    return json.loads(p.read_text())


def save_json(path, data):
    p = ROOT / path
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, indent=2) + "\n")


# ---------------------------------------------------------------- sheet math
# These mirror the Pipeline sheet's formulas exactly, so the score here is the
# score the sheet will show once the row is added.

def excel_round(x):
    """Excel ROUND(x, 0): halves round away from zero."""
    return math.copysign(math.floor(abs(x) + 0.5), x)


def pmt(rate_annual, years, principal):
    """-PMT(rate/12, years*12, principal): monthly principal and interest."""
    r = rate_annual / 12
    n = years * 12
    if r == 0:
        return principal / n
    return principal * r / (1 - (1 + r) ** -n)


def clamp01(x):
    return max(0.0, min(1.0, x))


def underwrite(price, rehab, arv, rent, taxes_yr, ins_yr, zip_code, a):
    """Columns R, S, T, E, F, G, C and B of the Pipeline sheet, plus DSCR."""
    all_in = price * (1 + a["closing_cost_pct"]) + rehab                 # R
    refi_loan = arv * a["refi_ltv"]                                       # S
    pi = pmt(a["refi_rate"], a["amort_years"], refi_loan)                 # T
    opex = a["pm_pct"] + a["vacancy_pct"] + a["maintenance_pct"] + a["capex_pct"]
    cash_flow = rent * (1 - opex) - (taxes_yr + ins_yr) / 12 - pi         # E
    all_in_pct = all_in / arv                                             # F
    cash_left = all_in - refi_loan                                        # G
    bonus = 10 if zip_code and zip_code.lower() in a["score_bonus_zips_text"].lower() else 0
    score = excel_round(                                                  # C
        35 * clamp01(cash_flow / a["target_cash_flow"])
        + 35 * clamp01((a["max_all_in_pct_arv"] + 0.15 - all_in_pct) / 0.15)
        + 20 * clamp01(1 - cash_left / a["max_cash_left_in"])
        + bonus
    )
    if score >= a["buy_score"] and cash_flow >= a["target_cash_flow"]:   # B
        verdict = "Buy"
    elif score >= a["maybe_score"]:
        verdict = "Maybe"
    else:
        verdict = "Pass"
    piti = pi + (taxes_yr + ins_yr) / 12
    dscr = rent / piti if piti else None
    return {
        "all_in": round(all_in, 2),
        "refi_loan": round(refi_loan, 2),
        "pi_mo": round(pi, 2),
        "cash_flow_mo": round(cash_flow, 2),
        "all_in_pct_arv": round(all_in_pct, 4),
        "cash_left_in": round(cash_left, 2),
        "dscr": round(dscr, 2) if dscr is not None else None,
        "score": int(score),
        "verdict": verdict,
    }


# ---------------------------------------------------------------- assumptions

def rehab_for(year_built, cfg):
    if not year_built:
        return cfg["rehab_if_year_unknown"], True
    for band in cfg["rehab_by_year_built"]:
        if band["built_before"] is None or year_built < band["built_before"]:
            return band["rehab"], False
    return cfg["rehab_by_year_built"][-1]["rehab"], False


def fallback_rent(beds, cfg):
    table = {int(k): v for k, v in cfg["first_pass_rent_by_beds"].items()}
    beds = int(beds or min(table))
    if beds in table:
        return table[beds]
    return table[max(table)] if beds > max(table) else table[min(table)]


# ---------------------------------------------------------------- budget

def remaining_scheduled_runs(today, weekdays):
    """Scheduled runs left this month after today, each needing one listings call."""
    last = calendar.monthrange(today.year, today.month)[1]
    return sum(
        1 for d in range(today.day + 1, last + 1)
        if dt.date(today.year, today.month, d).weekday() in weekdays
    )


class Budget:
    def __init__(self, cfg, today):
        self.limit = cfg["monthly_call_budget"]
        self.usage = load_json("usage.json", {})
        month = today.strftime("%Y-%m")
        if self.usage.get("month") != month:
            self.usage = {"month": month, "calls": 0, "log": []}
        self.usage["budget"] = self.limit

    @property
    def used(self):
        return self.usage["calls"]

    def left(self):
        return self.limit - self.used

    def record(self, endpoint, status):
        self.usage["calls"] += 1
        self.usage["log"].append({
            "at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "endpoint": endpoint,
            "status": status,
        })

    def save(self):
        save_json("usage.json", self.usage)


# ---------------------------------------------------------------- RentCast

class RentCast:
    def __init__(self, key, budget):
        self.key = key
        self.budget = budget

    def get(self, path, params):
        if self.budget.left() < 1:
            raise RuntimeError("monthly call budget reached")
        url = f"{API}{path}?{urllib.parse.urlencode(params)}"
        req = urllib.request.Request(url, headers={"X-Api-Key": self.key, "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                data = json.load(r)
                self.budget.record(path, r.status)
                return data
        except urllib.error.HTTPError as e:
            # Count it: a failed call may still be billed. Never echo headers.
            self.budget.record(path, e.code)
            raise RuntimeError(f"RentCast {path} returned HTTP {e.code}") from None


def as_list(data):
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for k in ("listings", "data", "results"):
            if isinstance(data.get(k), list):
                return data[k]
    return []


# ---------------------------------------------------------------- scan

def street(listing):
    line = (listing.get("addressLine1") or "").strip()
    if listing.get("addressLine2"):
        line += " " + listing["addressLine2"].strip()
    if not line:
        line = (listing.get("formattedAddress") or "").split(",")[0].strip()
    return line


def notes_for(row, today):
    est = []
    if row["arv_est"]:
        est.append("ARV (list x1.35)")
    if row["rent_est"]:
        est.append("rent (HUD FMR by beds)")
    if row["rehab_year_unknown"]:
        est.append("rehab (year built unknown)")
    parts = [f"RentCast scan {today.isoformat()}."]
    parts.append("Est: " + "; ".join(est) + "." if est else "ARV and rent from RentCast AVM.")
    parts.append(f"Rehab by year built ({row['year_built'] or 'n/a'}); taxes 0.6% of price and ins $1,800/yr assumed.")
    if row.get("avm_skipped"):
        parts.append("AVM skipped to stay in the call budget.")
    extra = []
    if row.get("mls_number"):
        extra.append(f"MLS {row['mls_number']}")
    if row.get("days_on_market") is not None:
        extra.append(f"{row['days_on_market']} DOM")
    if row.get("sqft"):
        extra.append(f"{row['sqft']:,} sf")
    if extra:
        parts.append(", ".join(extra) + ".")
    parts.append(f"DSCR {row['dscr']}." if row.get("dscr") is not None else "")
    return " ".join(p for p in parts if p)


def build_row(l, cfg, today):
    a = cfg["sheet_assumptions"]
    price = float(l["price"])
    year = l.get("yearBuilt")
    rehab, year_unknown = rehab_for(year, cfg)
    return {
        "id": l.get("id"),
        "address": street(l),
        "formatted_address": l.get("formattedAddress"),
        "zip": str(l.get("zipCode") or ""),
        "price": price,
        "beds": l.get("bedrooms"),
        "baths": l.get("bathrooms"),
        "sqft": l.get("squareFootage"),
        "year_built": year,
        "rehab": rehab,
        "arv": round(price * cfg["arv_fallback_multiple"]),
        "rent": fallback_rent(l.get("bedrooms"), cfg),
        "taxes_yr": round(price * cfg["tax_rate_of_price"]),
        "ins_yr": cfg["insurance_per_year"],
        "listing_url": l.get("listingUrl") or l.get("url") or "",
        "mls_number": l.get("mlsNumber"),
        "days_on_market": l.get("daysOnMarket"),
        "source": "RentCast",
        "arv_est": True,
        "rent_est": True,
        "rehab_year_unknown": year_unknown,
        "avm_skipped": False,
    }


def score_row(row, cfg):
    row.update(underwrite(row["price"], row["rehab"], row["arv"], row["rent"],
                          row["taxes_yr"], row["ins_yr"], row["zip"], cfg["sheet_assumptions"]))
    box = cfg["target_box"]
    row["meets_box"] = bool(
        row["cash_flow_mo"] >= box["min_cash_flow"]
        and row["cash_left_in"] < box["max_cash_left_in"]
        and row["dscr"] is not None and row["dscr"] >= box["min_dscr"]
    )
    return row


def apply_avm(row, rc):
    params = {"address": row["formatted_address"] or row["address"], "propertyType": "Single Family"}
    for k_src, k_api in (("beds", "bedrooms"), ("baths", "bathrooms"), ("sqft", "squareFootage")):
        if row.get(k_src):
            params[k_api] = row[k_src]
    rent = rc.get("/avm/rent/long-term", params)
    if rent.get("rent"):
        row["rent"] = round(float(rent["rent"]))
        row["rent_est"] = False
    value = rc.get("/avm/value", params)
    if value.get("price"):
        row["arv"] = round(float(value["price"]))
        row["arv_est"] = False


def sheet_cells(row, today):
    """Only the input columns. B, C, E, F, G, R, S and T are sheet formulas."""
    return {
        "A": f"{row['address']}, Montgomery AL",
        "D": "New",
        "H": row["price"], "I": row["rehab"], "J": row["arv"], "K": row["rent"],
        "L": row["taxes_yr"], "M": row["ins_yr"], "N": row["zip"],
        "O": row["beds"], "P": row["baths"],
        "Q": "Other",
        "U": today.isoformat(),
        "V": row["listing_url"],
        "W": row["notes"],
    }


def run(cfg, listings_override=None, write_state=True):
    today = dt.datetime.now(dt.timezone.utc).date()
    budget = Budget(cfg, today)
    seen = load_json("seen.json", {})
    notes = []
    out = {
        "run_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "date": today.isoformat(),
        "scanned": 0, "in_target_zips": 0, "new": 0, "reported": 0, "buy": 0,
        "avm_calls": 0, "calls_used_this_month": 0, "budget": cfg["monthly_call_budget"],
        "notes": notes, "listings": [],
    }

    if listings_override is not None:
        listings, rc = listings_override, None
    else:
        key = os.environ.get("RENTCAST_API_KEY", "").strip()
        if not key:
            notes.append("RENTCAST_API_KEY secret is missing, so nothing was scanned.")
            save_json("results/latest.json", out)
            return out
        if budget.left() < 1:
            notes.append(f"Monthly budget of {budget.limit} calls is used up, so nothing was scanned.")
            save_json("results/latest.json", out)
            return out
        rc = RentCast(key, budget)
        s = cfg["search"]
        params = {
            "city": s["city"], "state": s["state"],
            "propertyType": s["property_type"], "status": s["status"],
            "price": f"{s['price_min']}:{s['price_max']}",
            "bedrooms": f"{s['bedrooms_min']}:20",
            "limit": s["page_limit"],
        }
        try:
            listings = as_list(rc.get("/listings/sale", params))
        except RuntimeError as e:
            notes.append(f"Listings call failed: {e}.")
            listings = None
        if listings is None:
            budget.save()
            out["calls_used_this_month"] = budget.used
            save_json("results/latest.json", out)
            return out

    s = cfg["search"]
    zips = set(cfg["target_zips"])
    out["scanned"] = len(listings)
    if len(listings) >= s["page_limit"]:
        notes.append(f"RentCast returned a full page of {s['page_limit']}; some listings may be missing.")

    candidates = []
    for l in listings:
        z = str(l.get("zipCode") or "")
        price = l.get("price")
        if z not in zips or not price:
            continue
        if not (s["price_min"] <= price <= s["price_max"]):
            continue
        if (l.get("bedrooms") or 0) < s["bedrooms_min"]:
            continue
        if (l.get("status") or s["status"]).lower() != s["status"].lower():
            continue
        out["in_target_zips"] += 1
        lid = l.get("id") or l.get("formattedAddress")
        if lid in seen:
            continue
        seen[lid] = today.isoformat()
        candidates.append(score_row(build_row(l, cfg, today), cfg))
    out["new"] = len(candidates)

    # Rent and value AVMs for the best first-pass deals, inside the budget.
    candidates.sort(key=lambda r: r["cash_flow_mo"], reverse=True)
    top = candidates[: cfg["avm_top_n"]]
    if rc and top:
        # Keep one listings call for each scheduled scan left this month, and
        # spread the spare calls evenly across this run and those (2 per listing).
        reserve = remaining_scheduled_runs(today, cfg["scheduled_weekdays_utc"])
        spare = budget.left() - reserve
        per_run = math.ceil(spare / (reserve + 1)) if spare > 0 else 0
        can_do = per_run // 2
        for i, row in enumerate(top):
            if i >= can_do:
                row["avm_skipped"] = True
                continue
            before = budget.used
            try:
                apply_avm(row, rc)
            except RuntimeError as e:
                notes.append(f"AVM for {row['address']} failed: {e}.")
            out["avm_calls"] += budget.used - before
            score_row(row, cfg)
        skipped = sum(1 for r in top if r["avm_skipped"])
        if skipped:
            notes.append(f"Skipped AVM calls for {skipped} of the top {len(top)} to spread the "
                         f"{budget.limit}-call budget across this month's {reserve} remaining scan(s).")

    keep = [r for r in candidates if r["score"] >= cfg["min_score_to_report"]]
    keep.sort(key=lambda r: (r["score"], r["cash_flow_mo"]), reverse=True)
    for r in keep:
        r["notes"] = notes_for(r, today)
        r["estimate_flags"] = [f for f, on in (("arv_est", r["arv_est"]), ("rent_est", r["rent_est"]),
                                              ("rehab_year_unknown", r["rehab_year_unknown"]),
                                              ("avm_skipped", r["avm_skipped"])) if on]
        r["sheet"] = sheet_cells(r, today)
    out["listings"] = keep
    out["reported"] = len(keep)
    out["buy"] = sum(1 for r in keep if r["verdict"] == "Buy")
    out["calls_used_this_month"] = budget.used

    if write_state:
        save_json("seen.json", seen)
        budget.save()
        save_json("results/latest.json", out)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fixture", help="Score a saved listings JSON file instead of calling RentCast.")
    args = ap.parse_args()
    cfg = load_json("config.json", None)
    if args.fixture:
        out = run(cfg, listings_override=as_list(json.loads(Path(args.fixture).read_text())), write_state=False)
    else:
        out = run(cfg)
    print(f"scanned={out['scanned']} in_zips={out['in_target_zips']} new={out['new']} "
          f"reported={out['reported']} buy={out['buy']} avm_calls={out['avm_calls']} "
          f"calls_this_month={out['calls_used_this_month']}/{out['budget']}")
    for n in out["notes"]:
        print("note:", n)
    return 0


if __name__ == "__main__":
    sys.exit(main())
