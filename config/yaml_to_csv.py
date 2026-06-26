"""
yaml_to_csv.py
Convert all YAML config files in config/japan/<scenario>/ to CSVs.

Each YAML file type is handled with a bespoke flattening strategy so that
the resulting CSV is both human-readable and losslessly round-trippable.

Output layout
--------------
csv_output/
  <scenario>/
    co2.csv
    commodities.csv
    costs.csv
    description.csv
    financials.csv
    impacts.csv
    regions.csv
    technologies.csv
    time_definition.csv

Run
---
    python yaml_to_csv.py [--config-dir config/japan] [--output-dir csv_output]
"""

import argparse
import csv
import os
from pathlib import Path

import yaml


# ── helpers ────────────────────────────────────────────────────────────────────

def load(path: Path) -> dict:
    with open(path) as fh:
        return yaml.safe_load(fh) or {}


def write_csv(path: Path, rows: list[list], header: list[str]):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(header)
        w.writerows(rows)


# ── per-file converters ────────────────────────────────────────────────────────

def convert_co2(data: dict) -> tuple[list, list]:
    """
    Columns: emission | technology | year | value
    """
    header = ["emission", "technology", "year", "value"]
    rows = []
    for emission, techs in (data.get("emission_activity_ratio") or {}).items():
        for tech, years in (techs or {}).items():
            for year, val in (years or {}).items():
                rows.append([emission, tech, year, val])
    return header, rows


def convert_commodities(data: dict) -> tuple[list, list]:
    """
    Columns: id | long_name | demand_year | demand_value
    Simple commodities have blank demand columns.
    """
    header = ["id", "long_name", "demand_year", "demand_value"]
    rows = []
    for c in data.get("commodities") or []:
        cid = c.get("id", "")
        name = c.get("long_name", "")
        demand = c.get("demand_annual")
        if demand:
            for year, val in demand.items():
                rows.append([cid, name, year, val])
        else:
            rows.append([cid, name, "", ""])
    return header, rows


def convert_costs(data: dict) -> tuple[list, list]:
    """
    Columns: variable | technology | year | value
    """
    header = ["variable", "technology", "year", "value"]
    rows = []
    for tech, years in (data.get("opex_variable") or {}).items():
        for year, val in (years or {}).items():
            rows.append(["opex_variable", tech, year, val])
    return header, rows


def convert_description(data: dict) -> tuple[list, list]:
    """
    Columns: key | value
    """
    header = ["key", "value"]
    rows = [[k, v] for k, v in data.items()]
    return header, rows


def convert_financials(data: dict) -> tuple[list, list]:
    """
    Columns: key | value
    """
    header = ["key", "value"]
    rows = [[k, v] for k, v in data.items()]
    return header, rows


def convert_impacts(data: dict) -> tuple[list, list]:
    """
    Columns: id | long_name | description | exogenous_annual | exogenous_total | penalty
             constraint_year | constraint_value
    """
    header = [
        "id", "long_name", "description",
        "exogenous_annual", "exogenous_total", "penalty",
        "constraint_year", "constraint_value",
    ]
    rows = []
    for imp in data.get("impacts") or []:
        base = [
            imp.get("id", ""),
            imp.get("long_name", ""),
            imp.get("description", ""),
            imp.get("exogenous_annual", ""),
            imp.get("exogenous_total", ""),
            imp.get("penalty", ""),
        ]
        constraint = imp.get("constraint_annual")
        if constraint:
            for year, val in constraint.items():
                rows.append(base + [year, val])
        else:
            rows.append(base + ["", ""])
    return header, rows


def convert_regions(data: dict) -> tuple[list, list]:
    """
    Columns: id
    """
    header = ["id"]
    rows = [[r.get("id", "")] for r in (data.get("regions") or [])]
    return header, rows


def _flatten_tech(tech: dict) -> list[list]:
    """
    Flatten one technology entry into rows.

    Columns:
      tech_id | tech_long_name | field | sub_key | year_or_mode | value

    Examples
    --------
    scalar field      → (tech_id, ..., "capex",             "",           "",       316)
    time-series field → (tech_id, ..., "residual_capacity", "",           2022,     76829556)
    operating_mode
      scalar ratio    → (tech_id, ..., "input_activity_ratio",  "BFBOF_MODE1", "COKE",  14.283)
      time-series     → (tech_id, ..., "output_activity_ratio", "BFBOF_MODE1", "PRIMARY_STEEL|2022", 1)
      opex_variable
        scalar        → (tech_id, ..., "opex_variable",     "DRI_MODE2",  "",       -112.31)
        time-series   → (tech_id, ..., "opex_variable",     "BFBOF_MODE3","2022",   9999)
    """
    rows = []
    tid = tech.get("id", "")
    tname = tech.get("long_name", "")

    SCALAR_FIELDS = {
        "opex_fixed", "capex", "availability_factor", "operating_life",
        "capacity_additional_max_growth_rate", "capacity_additional_max_floor",
        "capacity_factor_annual_min", "capacity_activity_unit_ratio",
    }
    TIME_SERIES_FIELDS = {
        "capacity_additional_max", "residual_capacity",
        "capacity_additional_min", "capacity_gross_max",
    }
    EXPR_FIELDS = {"capex", "opex_fixed"}  # may contain Python expressions

    for field, val in tech.items():
        if field in ("id", "long_name", "operating_modes"):
            continue
        if field in SCALAR_FIELDS or (isinstance(val, (int, float, str)) and field not in TIME_SERIES_FIELDS):
            rows.append([tid, tname, field, "", "", val])
        elif isinstance(val, dict):
            # time-series
            for year, v in val.items():
                rows.append([tid, tname, field, "", year, v])
        else:
            rows.append([tid, tname, field, "", "", val])

    for mode in tech.get("operating_modes") or []:
        mid = mode.get("id", "")
        # preserve mode-level metadata fields
        for meta_field in ("long_name", "description"):
            if meta_field in mode:
                rows.append([tid, tname, meta_field, mid, "", mode[meta_field]])
        for ratio_field in ("input_activity_ratio", "output_activity_ratio", "emission_activity_ratio"):
            for commodity, val in (mode.get(ratio_field) or {}).items():
                if isinstance(val, dict):
                    # time-series output ratio
                    for year, v in val.items():
                        rows.append([tid, tname, ratio_field, mid, f"{commodity}|{year}", v])
                else:
                    rows.append([tid, tname, ratio_field, mid, commodity, val])
        # opex_variable on the mode
        ov = mode.get("opex_variable")
        if ov is not None:
            if isinstance(ov, dict):
                for year, v in ov.items():
                    rows.append([tid, tname, "opex_variable", mid, year, v])
            else:
                rows.append([tid, tname, "opex_variable", mid, "", ov])

    return rows


def convert_technologies(data: dict) -> tuple[list, list]:
    header = ["tech_id", "tech_long_name", "field", "mode_id", "key", "value"]
    rows = []
    for tech in data.get("technologies") or []:
        rows.extend(_flatten_tech(tech))
    return header, rows


def convert_time_definition(data: dict) -> tuple[list, list]:
    """
    Columns: key | value
    """
    header = ["key", "value"]
    rows = []
    td = data.get("time_definition") or {}
    for k, v in td.items():
        if isinstance(v, list):
            rows.append([k, str(v)])
        else:
            rows.append([k, v])
    return header, rows


CONVERTERS = {
    "co2": convert_co2,
    "commodities": convert_commodities,
    "costs": convert_costs,
    "description": convert_description,
    "financials": convert_financials,
    "impacts": convert_impacts,
    "regions": convert_regions,
    "technologies": convert_technologies,
    "time_definition": convert_time_definition,
}


# ── main ───────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="Convert OSeMOSYS-Steel YAML configs to CSV.")
    parser.add_argument("--config-dir", default="config/japan", help="Root of scenario YAML dirs")
    parser.add_argument("--output-dir", default="csv_output", help="Where to write CSVs")
    args = parser.parse_args()

    config_root = Path(args.config_dir)
    out_root = Path(args.output_dir)

    scenarios = sorted(p for p in config_root.iterdir() if p.is_dir())
    if not scenarios:
        print(f"No scenario directories found under {config_root}")
        return

    for scenario_dir in scenarios:
        scenario = scenario_dir.name
        for name, converter in CONVERTERS.items():
            yaml_path = scenario_dir / f"{name}.yaml"
            if not yaml_path.exists():
                continue
            data = load(yaml_path)
            header, rows = converter(data)
            out_path = out_root / scenario / f"{name}.csv"
            write_csv(out_path, rows, header)
            print(f"  {scenario}/{name}.csv  ({len(rows)} rows)")

    print(f"\nDone. CSVs written to: {out_root}/")


if __name__ == "__main__":
    main()
