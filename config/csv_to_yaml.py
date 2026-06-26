"""
csv_to_yaml.py
Reconstruct OSeMOSYS-Steel YAML config files from the CSVs produced by yaml_to_csv.py.

Run
---
    python csv_to_yaml.py [--csv-dir csv_output] [--output-dir config_rebuilt/japan]
"""

import argparse
import ast
import csv
from collections import defaultdict
from pathlib import Path

import yaml


# ── helpers ────────────────────────────────────────────────────────────────────

def read_csv(path: Path) -> list[dict]:
    with open(path, newline="") as fh:
        return list(csv.DictReader(fh))


def cast(val: str):
    """Try to cast a string to int, then float, else keep as string."""
    if val == "" or val is None:
        return None
    try:
        return int(val)
    except ValueError:
        pass
    try:
        return float(val)
    except ValueError:
        pass
    return val


def write_yaml(path: Path, data: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as fh:
        yaml.dump(data, fh, default_flow_style=False, allow_unicode=True, sort_keys=False)


# ── per-file rebuilders ────────────────────────────────────────────────────────

def rebuild_co2(rows: list[dict]) -> dict:
    data: dict = {"emission_activity_ratio": {}}
    for r in rows:
        emission = r["emission"]
        tech = r["technology"]
        year = cast(r["year"])
        val = cast(r["value"])
        data["emission_activity_ratio"] \
            .setdefault(emission, {}) \
            .setdefault(tech, {})[year] = val
    return data


def rebuild_commodities(rows: list[dict]) -> dict:
    seen: dict[str, dict] = {}
    order: list[str] = []
    for r in rows:
        cid = r["id"]
        if cid not in seen:
            seen[cid] = {"id": cid, "long_name": r["long_name"]}
            order.append(cid)
        year = r.get("demand_year", "")
        val = r.get("demand_value", "")
        if year and val != "":
            seen[cid].setdefault("demand_annual", {})[cast(year)] = cast(val)
    return {"commodities": [seen[k] for k in order]}


def rebuild_costs(rows: list[dict]) -> dict:
    data: dict = {"opex_variable": {}}
    for r in rows:
        tech = r["technology"]
        year = cast(r["year"])
        val = cast(r["value"])
        data["opex_variable"].setdefault(tech, {})[year] = val
    return data


def rebuild_description(rows: list[dict]) -> dict:
    return {r["key"]: cast(r["value"]) or r["value"] for r in rows}


def rebuild_financials(rows: list[dict]) -> dict:
    return {r["key"]: cast(r["value"]) for r in rows}


def rebuild_impacts(rows: list[dict]) -> dict:
    seen: dict[str, dict] = {}
    order: list[str] = []
    for r in rows:
        iid = r["id"]
        if iid not in seen:
            seen[iid] = {
                "id": iid,
                "long_name": r["long_name"],
                "description": r["description"],
                "exogenous_annual": cast(r["exogenous_annual"]),
                "exogenous_total": cast(r["exogenous_total"]),
                "penalty": cast(r["penalty"]),
            }
            order.append(iid)
        year = r.get("constraint_year", "")
        val = r.get("constraint_value", "")
        if year and val != "":
            seen[iid].setdefault("constraint_annual", {})[cast(year)] = cast(val)
    return {"impacts": [seen[k] for k in order]}


def rebuild_regions(rows: list[dict]) -> dict:
    return {"regions": [{"id": r["id"]} for r in rows]}


def rebuild_technologies(rows: list[dict]) -> dict:
    """
    Inverse of _flatten_tech() in yaml_to_csv.py.

    Row schema: tech_id | tech_long_name | field | mode_id | key | value
    """
    tech_order: list[str] = []
    techs: dict[str, dict] = {}

    MODE_RATIO_FIELDS = {"input_activity_ratio", "output_activity_ratio", "emission_activity_ratio"}
    TIME_SERIES_FIELDS = {
        "capacity_additional_max", "residual_capacity",
        "capacity_additional_min", "capacity_gross_max",
    }

    for r in rows:
        tid = r["tech_id"]
        field = r["field"]
        mode_id = r["mode_id"]
        key = r["key"]
        raw_val = r["value"]
        val = cast(raw_val)

        if tid not in techs:
            tech_order.append(tid)
            techs[tid] = {"id": tid, "long_name": r["tech_long_name"]}

        tech = techs[tid]

        if mode_id:
            # ── operating mode row ──────────────────────────────────────────
            modes: list = tech.setdefault("operating_modes", [])
            mode = next((m for m in modes if m["id"] == mode_id), None)
            if mode is None:
                mode = {"id": mode_id}
                modes.append(mode)

            if field in ("long_name", "description"):
                mode[field] = raw_val  # keep as string

            elif field in MODE_RATIO_FIELDS:                # key may be "COMMODITY" or "COMMODITY|YEAR"
                if "|" in key:
                    commodity, year = key.split("|", 1)
                    mode.setdefault(field, {}) \
                        .setdefault(commodity, {})[cast(year)] = val
                else:
                    mode.setdefault(field, {})[key] = val

            elif field == "opex_variable":
                if key:  # year
                    mode.setdefault("opex_variable", {})[cast(key)] = val
                else:
                    mode["opex_variable"] = val

        else:
            # ── top-level technology field ──────────────────────────────────
            if field in TIME_SERIES_FIELDS:
                tech.setdefault(field, {})[cast(key)] = val
            else:
                # scalar or expression
                tech[field] = val

    return {"technologies": [techs[k] for k in tech_order]}


def rebuild_time_definition(rows: list[dict]) -> dict:
    td: dict = {}
    for r in rows:
        k = r["key"]
        v = r["value"]
        # seasons / day_types / daily_time_brackets are stored as list strings
        if v.startswith("[") and v.endswith("]"):
            try:
                v = ast.literal_eval(v)
            except Exception:
                pass
        else:
            v = cast(v) if cast(v) is not None else v
        td[k] = v
    return {"time_definition": td}


REBUILDERS = {
    "co2": rebuild_co2,
    "commodities": rebuild_commodities,
    "costs": rebuild_costs,
    "description": rebuild_description,
    "financials": rebuild_financials,
    "impacts": rebuild_impacts,
    "regions": rebuild_regions,
    "technologies": rebuild_technologies,
    "time_definition": rebuild_time_definition,
}


# ── main ───────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="Rebuild OSeMOSYS-Steel YAML configs from CSVs.")
    parser.add_argument("--csv-dir", default="csv_output", help="Root of per-scenario CSV dirs")
    parser.add_argument("--output-dir", default="config_rebuilt/japan", help="Where to write YAMLs")
    args = parser.parse_args()

    csv_root = Path(args.csv_dir)
    out_root = Path(args.output_dir)

    scenarios = sorted(p for p in csv_root.iterdir() if p.is_dir())
    if not scenarios:
        print(f"No scenario directories found under {csv_root}")
        return

    for scenario_dir in scenarios:
        scenario = scenario_dir.name
        for name, rebuilder in REBUILDERS.items():
            csv_path = scenario_dir / f"{name}.csv"
            if not csv_path.exists():
                continue
            rows = read_csv(csv_path)
            data = rebuilder(rows)
            out_path = out_root / scenario / f"{name}.yaml"
            write_yaml(out_path, data)
            print(f"  {scenario}/{name}.yaml")

    print(f"\nDone. YAMLs written to: {out_root}/")


if __name__ == "__main__":
    main()
