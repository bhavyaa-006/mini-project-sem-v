"""Parse the FSSAI extract and idempotently seed the Neon hazard catalog."""

import argparse
import csv
import html
import re
import sys
from collections import Counter
from pathlib import Path

ENGINE_ROOT = Path(__file__).resolve().parents[1]
if str(ENGINE_ROOT) not in sys.path:
    sys.path.insert(0, str(ENGINE_ROOT))

from scripts._backend_db import configure_backend_db

CSV_FIELDS = (
    "canonical_name",
    "aliases",
    "severity",
    "domain",
    "reason",
    "source_url",
    "regulatory_source",
    "scientific_details",
    "e_number",
    "source_section",
)
REQUIRED_FIELDS = set(CSV_FIELDS[:-1])
FSSAI_SOURCE = "FSSAI Extract"
UNVERIFIED_LACTOSE_ROW = "Lactose — user-specified 0.05% threshold"
FSSAI_URL = "https://fssai.gov.in/"
SOURCE_TITLE = (
    "Food Safety and Standards (Food Products Standards and Food Additives) "
    "Regulations, 2011 (Version-XII, 08.09.2020)"
)


def _plain(value: str) -> str:
    value = html.unescape(value).strip()
    value = re.sub(r"\*\*(.*?)\*\*", r"\1", value)
    value = re.sub(r"\*(.*?)\*", r"\1", value)
    value = value.replace("$", "")
    value = re.sub(r"\\text\{([^}]*)\}", r"\1", value)
    value = value.replace(r"\times", "×").replace(r"\le", "≤").replace(r"\ge", "≥")
    value = value.replace(r"\circ", "°")
    value = (
        value.replace(r"\%", "%")
        .replace(r"\mu", "µ")
        .replace(r"\alpha", "α")
        .replace(r"\beta", "β")
        .replace("NO_3", "NO₃")
        .replace("NO_2", "NO₂")
    )
    return re.sub(r"\s+", " ", value).strip()


def _cells(line: str) -> list[str]:
    return [_plain(cell) for cell in line.strip().strip("|").split("|")]


def _is_separator(cells: list[str]) -> bool:
    return bool(cells) and all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells)


def _heading_reference(heading: str) -> str:
    match = re.search(r"\(([^()]*(?:Reg|Table|Appendix B)[^()]*)\)\s*$", heading, re.I)
    return _plain(match.group(1)) if match else ""


def _lookup(row: dict[str, str], *names: str) -> str:
    normalized = {key.casefold(): value for key, value in row.items()}
    for name in names:
        value = normalized.get(name.casefold())
        if value:
            return value
    return ""


def _aliases_for(parameter: str) -> list[str]:
    aliases = [parameter]
    aliases.extend(
        part.strip()
        for part in re.split(r"\s*(?:/|;)\s*", parameter)
        if part.strip()
    )
    expansions = {
        "E. coli": "Escherichia coli",
        "S. aureus": "Staphylococcus aureus",
        "V. cholerae": "Vibrio cholerae",
        "L. monocytogenes": "Listeria monocytogenes",
        "Salmonella sp.": "Salmonella",
    }
    aliases.extend(expansions[item] for item in tuple(aliases) if item in expansions)
    return list(dict.fromkeys(alias for alias in aliases if alias))


def _level(section: str, hazard_type: str, limit: str) -> str:
    if "2.3" in section or hazard_type.casefold() == "safety":
        return "high"
    if re.search(r"\b(absent|negative|not detectable|below detectable limits|nil)\b", limit, re.I):
        return "high"
    if hazard_type.casefold() == "hygiene":
        return "moderate"
    return "moderate"


def _csv_record(
    name: str,
    aliases: list[str],
    severity: str,
    reason: str,
    details: str,
    source: str,
    source_section: str,
    *,
    source_url: str = FSSAI_URL,
    domain: str = "food",
    e_number: str = "",
) -> dict[str, str]:
    return {
        "canonical_name": name,
        "aliases": "|".join(dict.fromkeys(aliases)),
        "severity": severity,
        "domain": domain,
        "reason": reason,
        "source_url": source_url,
        "regulatory_source": source,
        "scientific_details": details,
        "e_number": e_number,
        "source_section": source_section,
    }


def _table_records(text: str) -> tuple[list[dict[str, str]], Counter[str]]:
    lines = text.splitlines()
    records: list[dict[str, str]] = []
    counts: Counter[str] = Counter()
    heading = ""
    index = 0
    while index < len(lines):
        line = lines[index].strip()
        if line.startswith("#"):
            heading = line.lstrip("#").strip()
        if not line.startswith("|"):
            index += 1
            continue

        table_lines: list[str] = []
        while index < len(lines) and lines[index].strip().startswith("|"):
            table_lines.append(lines[index].strip())
            index += 1
        parsed = [_cells(item) for item in table_lines]
        if len(parsed) < 3:
            continue
        headers = parsed[0]
        if _is_separator(parsed[1]):
            data_rows = parsed[2:]
        else:
            continue
        reference_default = _heading_reference(heading)
        section_number = re.match(r"(\d+(?:\.\d+)*)", heading)
        section = section_number.group(1) if section_number else heading

        for cells in data_rows:
            if _is_separator(cells):
                continue
            if len(cells) != len(headers):
                raise ValueError(
                    f"Malformed Markdown table under {heading!r}: "
                    f"row has {len(cells)} cells, expected {len(headers)}"
                )
            row = dict(zip(headers, cells, strict=True))
            reference = _lookup(row, "Reference") or reference_default
            if "4.2" in section:
                product = _lookup(row, "Food / Allied Product")
                rule = "Permitted radiation processing dose"
                purpose = _lookup(row, "Purpose")
                limit = (
                    f"Min Dose (kGy)={_lookup(row, 'Min Dose (kGy)')}; "
                    f"Max Dose (kGy)={_lookup(row, 'Max Dose (kGy)')}"
                )
                parameter = (
                    f"{rule} — {_lookup(row, 'Class')} — {product} — {purpose}"
                )
                name = parameter
                aliases = [rule, _lookup(row, "Class"), product, purpose]
            elif "2.2" in section:
                parameter = _lookup(row, "Chemical Hazard")
                for water_type, column in (
                    ("Mineral Water", "Mineral Water Limit"),
                    ("Packaged Drinking Water", "Packaged Drinking Water Limit"),
                ):
                    limit = _lookup(row, column)
                    name = f"{parameter} — {water_type}"
                    details = (
                        f"Source: {SOURCE_TITLE}; Regulation: {reference}; "
                        f"Chemical Hazard={parameter}; {column}={limit}"
                    )
                    records.append(_csv_record(
                        name,
                        [parameter, water_type],
                        _level(section, "", limit),
                        f"FSSAI {reference}: {parameter} limit for {water_type} is {limit}. "
                        "A standard is not evidence that a sample exceeded it.",
                        details,
                        FSSAI_SOURCE,
                        heading,
                    ))
                    counts[section] += 1
                continue
            else:
                product = _lookup(row, "Product Category", "Food Category", "Category")
                parameter = _lookup(
                    row,
                    "Organism / Parameter",
                    "Chemical Hazard",
                    "Physical Hazard",
                    "Hazard / Substance",
                )
                limit_parts = []
                for key in ("n", "c", "m", "M", "Unit", "Stage / Notes", "Notes"):
                    value = _lookup(row, key)
                    if value:
                        limit_parts.append(f"{key}={value}")
                direct_limit = _lookup(
                    row,
                    "Limit",
                    "Maximum Limit",
                    "Maximum Permissible Limit",
                    "Maximum limit",
                )
                if direct_limit:
                    limit_parts.insert(0, f"Limit={direct_limit}")
                limit = "; ".join(dict.fromkeys(limit_parts))
                hazard_type = _lookup(row, "Hazard Type")
                if "1.6" in section:
                    limit = f"Maximum Limit={_lookup(row, 'Maximum Limit')}"
                    direct_limit = _lookup(row, "Maximum Limit")
                    if direct_limit:
                        limit = f"Maximum Limit={direct_limit}"
                if not parameter:
                    raise ValueError(
                        f"No hazard/parameter column in table under {heading!r}"
                    )
                name = f"{parameter} — {product}" if product else parameter
                if "4.2" in section:
                    name = parameter
                aliases = _aliases_for(parameter)
                if product:
                    aliases.append(product)

            if not reference:
                raise ValueError(f"Missing FSSAI reference for {heading!r}")
            details = (
                f"Source: {SOURCE_TITLE}; Regulation/Table: {reference}; "
                + "; ".join(f"{key}={value}" for key, value in row.items() if value)
            )
            if len(name) > 255 or len(details) > 1000:
                raise ValueError(
                    f"Neon field limit exceeded for {name!r} "
                    f"(name={len(name)}, scientific_details={len(details)})"
                )
            reason = (
                f"FSSAI {reference}: {parameter} criterion for {product or 'food'}"
                + (f" is {limit}." if limit else ".")
                + " This rule is not evidence of a measured exceedance."
            )
            if len(reason) > 500:
                raise ValueError(f"Neon reason field exceeds 500 characters for {name!r}")
            records.append(_csv_record(
                name,
                aliases,
                _level(section, hazard_type, limit),
                reason,
                details,
                FSSAI_SOURCE,
                heading,
            ))
            counts[section] += 1
    return records, counts


def _prohibited_records(text: str) -> list[dict[str, str]]:
    entries = {
        1: ("Coumarin", "Dihydrocoumarin"),
        2: ("Tonka bean (Dipteryx odorata)",),
        3: ("Beta-asarone", "Cinnamyl anthranilate"),
        4: ("Estragole",),
        5: ("Ethyl methyl ketone",),
        6: ("Ethyl-3-phenylglycidate",),
        7: ("Eugenyl methyl ether",),
        8: ("Methyl beta-naphthyl ketone",),
        9: ("p-Propylanisole",),
        10: ("Safrole", "Isosafrole"),
        11: ("Alpha-thujone", "Beta-thujone", "Isothujone"),
        12: ("Diethylene glycol", "Monoethyl ether"),
    }
    lines = text.splitlines()
    in_prohibited_section = False
    records: list[dict[str, str]] = []
    for line in lines:
        stripped = line.strip()
        if re.match(r"###\s+2\.3\b", stripped):
            in_prohibited_section = True
            continue
        if in_prohibited_section and stripped.startswith("#"):
            break
        if not in_prohibited_section:
            continue
        match = re.match(r"(\d+)\.\s+(.*)", stripped)
        if not match:
            continue
        item_number = int(match.group(1))
        original = _plain(match.group(2))
        substances = entries.get(item_number)
        if not substances:
            raise ValueError(f"Unexpected prohibited-substance item {item_number}")
        for substance in substances:
            details = (
                f"Source: {SOURCE_TITLE}; FSSAI Regulation 3.3.1. "
                f"Source list item {item_number}: {original}"
            )
            records.append(_csv_record(
                substance,
                [substance, original],
                "high",
                f"Strictly prohibited in any article of food under FSSAI Regulation 3.3.1.",
                details,
                FSSAI_SOURCE,
                "2.3 Prohibited Flavouring Agents & Solvents",
            ))
    if len(records) != 18:
        raise ValueError(f"Expected 18 prohibited substances, parsed {len(records)}")
    return records


def _radiological_residue_records(text: str) -> list[dict[str, str]]:
    lines = text.splitlines()
    in_section = False
    records: list[dict[str, str]] = []
    for line in lines:
        stripped = line.strip()
        if re.match(r"###\s+4\.1\b", stripped):
            in_section = True
            continue
        if in_section and stripped.startswith("#"):
            break
        if not in_section:
            continue
        match = re.match(r"\*\s*\*\*([^*]+):\*\*\s+Max\s+(.+)", stripped)
        if not match:
            continue
        name, limit = _plain(match.group(1)), _plain(match.group(2))
        reference = "Reg 2.10.7 & 2.10.8"
        records.append(_csv_record(
            f"{name} emitters — water",
            [f"{name} emitters", name, "radioactive residues"],
            "moderate",
            f"FSSAI {reference}: maximum {name.casefold()} emitter activity is {limit}.",
            f"Source: {SOURCE_TITLE}; Regulation: {reference}; {name} emitters: maximum {limit}",
            FSSAI_SOURCE,
            "4.1 Radioactive Residues in Water",
        ))
    if len(records) != 2:
        raise ValueError(f"Expected 2 radiological residue limits, parsed {len(records)}")
    return records


def parse_fssai_markdown(path: Path) -> tuple[list[dict[str, str]], Counter[str]]:
    text = path.read_text(encoding="utf-8")
    records, counts = _table_records(text)
    records.extend(_prohibited_records(text))
    counts["2.3 Prohibited Flavouring Agents & Solvents"] = 18
    radiological = _radiological_residue_records(text)
    records.extend(radiological)
    counts["4.1 Radioactive Residues in Water"] = len(radiological)
    if sum(counts.values()) != 295:
        raise ValueError(
            f"Expected 295 FSSAI-extract rules after expanding water limits and "
            f"prohibited substances, parsed {sum(counts.values())}"
        )
    return records, counts


def read_base_catalog(path: Path) -> list[dict[str, str]]:
    if not path.is_file():
        raise FileNotFoundError(f"Base hazard catalog does not exist: {path}")
    records = []
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames or not REQUIRED_FIELDS.issubset(reader.fieldnames):
            missing = sorted(REQUIRED_FIELDS - set(reader.fieldnames or []))
            raise ValueError(f"{path} is missing columns: {', '.join(missing)}")
        for row in reader:
            if (
                (row.get("regulatory_source") or "").strip() == FSSAI_SOURCE
                or (row.get("canonical_name") or "").strip() == UNVERIFIED_LACTOSE_ROW
            ):
                continue
            records.append({
                key: (row.get(key) or "").strip()
                for key in CSV_FIELDS
            })
    return records


def validate_catalog(records: list[dict[str, str]]) -> None:
    seen: set[tuple[str, str]] = set()
    for index, row in enumerate(records, start=2):
        name = row["canonical_name"].strip()
        category = row["domain"].strip().lower()
        level = row["severity"].strip().lower()
        key = (category, name.casefold())
        if not name or category not in {"food", "cosmetic"}:
            raise ValueError(f"Catalog row {index}: invalid name/category")
        if level not in {"low", "moderate", "high"}:
            raise ValueError(f"Catalog row {index}: invalid severity {level!r}")
        if key in seen:
            raise ValueError(f"Catalog row {index}: duplicate name/category: {name}")
        if len(name) > 255 or len(row["reason"]) > 500:
            raise ValueError(f"Catalog row {index}: name/reason exceeds Neon column limits")
        if len(row["regulatory_source"]) > 50 or len(row["e_number"]) > 20:
            raise ValueError(f"Catalog row {index}: source/e_number exceeds Neon column limits")
        if len(row["scientific_details"]) > 1000:
            raise ValueError(
                f"Catalog row {index}: scientific_details exceeds Neon column limit "
                f"({len(row['scientific_details'])})"
            )
        seen.add(key)


def write_catalog(path: Path, records: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(records)


def seed_records(records: list[dict[str, str]], session_factory, dry_run: bool = False) -> tuple[int, int]:
    from app.models.hazard_ingredient import HazardIngredient

    inserted = 0
    updated = 0
    with session_factory() as session:
        by_key = {
            (row.category, row.name.casefold()): row
            for row in session.query(HazardIngredient).all()
        }
        for data in records:
            key = (data["domain"], data["canonical_name"].casefold())
            db_data = {
                "name": data["canonical_name"],
                "aliases": list(dict.fromkeys(
                    alias.strip()
                    for alias in data["aliases"].split("|")
                    if alias.strip()
                )),
                "category": data["domain"],
                "hazard_level": data["severity"],
                "reason": data["reason"],
                "regulatory_source": data["regulatory_source"],
                "scientific_details": data["scientific_details"] or None,
                "e_number": data["e_number"] or None,
            }
            record = by_key.get(key)
            if record is None:
                record = HazardIngredient(**db_data)
                session.add(record)
                by_key[key] = record
                inserted += 1
            elif any(getattr(record, field) != value for field, value in db_data.items()):
                for field, value in db_data.items():
                    setattr(record, field, value)
                updated += 1
        if dry_run:
            session.rollback()
        else:
            session.commit()
    return inserted, updated


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--fssai-md",
        type=Path,
        default=Path.home() / "Downloads" / "fssai_food_safety_hazards_database.md",
        help="Attached FSSAI Markdown extract",
    )
    parser.add_argument(
        "--csv",
        type=Path,
        default=ENGINE_ROOT / "data" / "hazards" / "master.csv",
        help="Generated full-catalog backup CSV",
    )
    parser.add_argument("--db-url", default=None)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    if not args.fssai_md.is_file():
        parser.error(f"FSSAI Markdown extract not found: {args.fssai_md}")
    base = read_base_catalog(args.csv.resolve())
    fssai_records, section_counts = parse_fssai_markdown(args.fssai_md.resolve())
    records = [*base, *fssai_records]
    validate_catalog(records)
    write_catalog(args.csv.resolve(), records)

    session_factory, engine = configure_backend_db(args.db_url)
    try:
        inserted, updated = seed_records(records, session_factory, args.dry_run)
    finally:
        engine.dispose()
    action = "Would insert/update" if args.dry_run else "Inserted/updated"
    print(
        f"{action}: {inserted} inserted, {updated} updated; "
        f"FSSAI rules={len(fssai_records)}, "
        f"base catalog rules={len(records) - len(fssai_records)}, "
        f"catalog_size={len(records)}"
    )
    for section, count in sorted(section_counts.items()):
        print(f"{section}: {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())