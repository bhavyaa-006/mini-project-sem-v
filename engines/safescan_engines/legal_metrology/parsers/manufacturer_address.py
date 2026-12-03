import re

from pydantic import BaseModel


class ManufacturerParseResult(BaseModel):
    has_entity_declaration: bool
    entity_snippet: str | None
    manufacturer_name: str | None
    manufacturer_address: str | None
    pin_code: str | None
    has_valid_pin: bool
    country_of_origin: str | None
    consumer_care_phone: str | None
    consumer_care_email: str | None


def parse_manufacturer_and_contact(text: str | None) -> ManufacturerParseResult:
    if not text or not text.strip():
        return ManufacturerParseResult(
            has_entity_declaration=False, entity_snippet=None,
            manufacturer_name=None, manufacturer_address=None, pin_code=None,
            has_valid_pin=False, country_of_origin=None,
            consumer_care_phone=None, consumer_care_email=None,
        )

    normalized = re.sub(r"[ \t]+", " ", text)
    entity = re.search(
        r"(?:MFD?\.?|MFG\.?|MANUFACTURED|MARKETED|MKTD\.?|PACKED|IMPORTED)"
        r"(?:\s*(?:&|AND|/)\s*(?:MFD?\.?|MFG\.?|MANUFACTURED|MARKETED|MKTD\.?|PACKED|IMPORTED))*"
        r"\s*BY"
        r"[\s:\-\n]{0,25}"
        r"([^\n]*(?:\n(?!\s*(?:MRP|EXP|USE\s+BY|BEST\s+BEFORE|"
        r"PKD|MFD|MFG|B\.?\s*NO|BATCH|LOT|FSSAI|CONSUMER|NET\s*(?:WT|WEIGHT|"
        r"QTY|QUANTITY)|INGREDIENTS?|COUNTRY\s+OF\s+ORIGIN|"
        r"MANUFACTURED\s+BY|MARKETED\s+BY|PACKED\s+BY)\b)[^\n]*){0,5})",
        normalized,
        re.I,
    )
    entity_snippet = entity.group(0).strip() if entity else None
    declaration = re.sub(
        r"^(?:MFD?\.?|MFG\.?|MANUFACTURED|MARKETED|MKTD\.?|PACKED|IMPORTED)"
        r"(?:\s*(?:&|AND|/)\s*(?:MFD?\.?|MFG\.?|MANUFACTURED|MARKETED|MKTD\.?|PACKED|IMPORTED))*"
        r"\s*BY[\s:\-\n]{0,25}",
        "",
        entity_snippet or "",
        flags=re.I,
    ).strip(" ,:-")
    pin_match = re.search(r"\b\d{6}\b", declaration)
    if pin_match:
        declaration = declaration[:pin_match.end()]
        pin_match = re.search(r"\b\d{6}\b", declaration)
    manufacturer_name = None
    manufacturer_address = None
    if declaration:
        lines = [line.strip(" ,:-") for line in declaration.splitlines() if line.strip()]
        if pin_match and len(lines) > 1:
            first_name, separator, first_address = lines[0].partition(",")
            manufacturer_name = first_name.strip(" ,:-") or None
            address_lines = ([first_address] if separator and first_address.strip() else [])
            address_lines.extend(lines[1:])
            if not any(pin_match.group(0) in line for line in address_lines):
                address_lines.append(pin_match.group(0))
            manufacturer_address = ", ".join(
                line.strip(" ,:-") for line in address_lines if line.strip(" ,:-")
            ) or None
        elif pin_match:
            before_pin = declaration[:pin_match.start()].rstrip(" ,")
            name, separator, address = before_pin.partition(",")
            manufacturer_name = name.strip(" ,:-") or None
            address = address.strip(" ,") if separator else ""
            manufacturer_address = (
                f"{address} {pin_match.group(0)}"
                if address.endswith(("-", ":"))
                else f"{address}, {pin_match.group(0)}"
                if address
                else pin_match.group(0)
            )
        else:
            manufacturer_name = lines[0] if lines else declaration or None
            if len(lines) > 1:
                manufacturer_address = ", ".join(lines[1:])
    country_match = re.search(
        r"Country\s+of\s+Origin\s*[:\-]?\s*([A-Za-z][A-Za-z ]*)",
        normalized,
        re.I,
    )
    country = None
    if country_match:
        country = re.sub(r"\s+", " ", country_match.group(1)).strip(" ,")
    phone_match = re.search(
        r"(?:(?:1800|1860)[\s\-]?\d{3,5}[\s\-]?\d{4,6}|"
        r"\+91[\s\-]?(?:\d[\s\-]?){10}|"
        r"\b0\d{2,4}[\s\-]?\d{3,5}[\s\-]?\d{3,6}\b)",
        normalized,
        re.I,
    )
    email_match = re.search(
        r"[\w\.-]+@[\w\.-]+\.\w+",
        normalized,
        re.I,
    )
    return ManufacturerParseResult(
        has_entity_declaration=entity is not None,
        entity_snippet=entity_snippet,
        manufacturer_name=manufacturer_name,
        manufacturer_address=manufacturer_address,
        pin_code=pin_match.group(0) if pin_match else None,
        has_valid_pin=pin_match is not None,
        country_of_origin=country,
        consumer_care_phone=phone_match.group(0).strip() if phone_match else None,
        consumer_care_email=email_match.group(0).strip() if email_match else None,
    )