#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Provides reference integration for ICD-O and WHO morphology classifications."""
from __future__ import annotations

import json
import re
import zipfile
from pathlib import Path
from typing import Any

from rdflib import Graph, Namespace
from rdflib.namespace import RDFS

ICDO_NS = Namespace("https://data.jrc.ec.europa.eu/collection/ICDO3_O#")
CODE_RE = re.compile(r"^(\d{4})\s*/\s*([0-6])$")
MODULES = (
    "ICDO3_1_v2_0.owl",
    "ICDO3_2_v2_0.owl",
)


def normalize_morphology_code(value: Any) -> str | None:
    """Normalize a morphology code without inferring missing components."""
    if value is None:
        return None
    text = str(value).strip().replace("／", "/")
    match = CODE_RE.fullmatch(text)
    if not match:
        return None
    return f"{match.group(1)}/{match.group(2)}"


def load_icdo_catalog(zip_path: str | Path) -> dict[str, dict[str, str]]:
    """Load ICD-O 3.1 terms and apply the ICD-O 3.2 updates."""
    path = Path(zip_path)
    if not path.is_file():
        raise FileNotFoundError(f"ICD-O archive not found: {path}")

    catalog: dict[str, dict[str, str]] = {}
    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
        for module in MODULES:
            member = f"ICDO3_O/{module}"
            if member not in names:
                raise ValueError(f"ICD-O archive is missing required module: {member}")
            graph = Graph()
            graph.parse(data=archive.read(member), format="xml")
            
            for subject, term in graph.subject_objects(ICDO_NS.principleTerm):
                local = str(subject).rsplit("#", 1)[-1]
                match = re.fullmatch(r"M_(\d{4})_(\d)", local)
                if not match:
                    continue
                language = getattr(term, "language", None)
                if language not in (None, "en"):
                    continue
                code = f"{match.group(1)}/{match.group(2)}"
                term_label = re.sub(
                    r"\s*\(from ICD-O-3\.2\)\s*$", "", str(term).strip()
                ).strip()
                catalog[code] = {
                    "name": term_label,
                    "source_module": "ICD-O-3.2" if module == MODULES[1] else "ICD-O-3.1",
                    "uri": str(subject),
                }

            
            
            
            
            if module == MODULES[1]:
                for subject, comment in graph.subject_objects(RDFS.comment):
                    local = str(subject).rsplit("#", 1)[-1]
                    match = re.fullmatch(r"M_(\d{4})_(\d)", local)
                    if not match:
                        continue
                    label = re.sub(
                        r"\s*\(from ICD-O-3\.2\)\s*$", "", str(comment).strip()
                    ).strip()
                    if label == str(comment).strip():
                        continue
                    code = f"{match.group(1)}/{match.group(2)}"
                    catalog[code] = {
                        "name": label,
                        "source_module": "ICD-O-3.2",
                        "uri": str(subject),
                    }
    return catalog


def load_who_catalog(json_path: str | Path) -> dict[str, Any]:
    """Load the supplied WHO tables without merging them into ICD-O."""
    path = Path(json_path)
    if not path.is_file():
        raise FileNotFoundError(f"WHO reference file not found: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("schema_version") != 1 or not isinstance(data.get("entries"), list):
        raise ValueError("Invalid who_morphology.json structure")
    by_site: dict[str, dict[str, list[dict[str, str]]]] = {}
    for entry in data["entries"]:
        code = normalize_morphology_code(entry.get("code"))
        if not code:
            continue
        site = entry["site"]
        by_site.setdefault(site, {}).setdefault(code, []).append(entry)
    return {"metadata": data.get("metadata", {}), "entries": data["entries"], "by_site": by_site}


def lookup_morphology(code: Any, icdo: dict, who: dict, site: str | None) -> dict[str, str]:
    """Return the ICD-O description and a separate WHO cross-check status."""
    normalized = normalize_morphology_code(code)
    if not normalized:
        has_value = code is not None and str(code).strip() not in ("", "—", "-")
        return {
            "code": str(code).strip() if has_value else "—",
            "icdo_name": "—",
            "who_status": ("Некорректный формат кода ICD-O" if has_value
                           else "Нет кода морфологии для сверки"),
            "who_name": "—",
        }

    icdo_item = icdo.get(normalized)
    icdo_name = icdo_item["name"] if icdo_item else "Код не найден в загруженных модулях ICD-O"
    if not site:
        return {"code": normalized, "icdo_name": icdo_name,
                "who_status": "Локализация не определена", "who_name": "—"}

    site_codes = who["by_site"].get(site, {})
    entries = site_codes.get(normalized, [])
    if entries:
        names = list(dict.fromkeys(e["name"] for e in entries))
        status = "Есть в предоставленном перечне WHO"
        if site == "OVARY" and normalized == "8382/3":
            status += ". Внимание: наименование WHO «Seromucinous carcinoma» расходится с термином в загруженной онтологии ICD-O"
        return {"code": normalized, "icdo_name": icdo_name,
                "who_status": status,
                "who_name": "; ".join(names)}

    
    
    notes = {
        ("OVARY", "8474/3"): "В WHO для серозно-муцинозной карциномы указан код 8382/3",
        ("OVARY", "8441/3"): "В WHO серозные карциномы представлены кодами 8460/3 и 8461/3; эквивалентность не предполагается",
        ("OVARY", "8470/3"): "В WHO для муцинозной аденокарциномы указан код 8480/3",
    }
    status = "Не найден в предоставленном перечне WHO для этой локализации"
    note = notes.get((site, normalized))
    if note:
        status += ". " + note
    return {"code": normalized, "icdo_name": icdo_name,
            "who_status": status, "who_name": "—"}


def site_from_icd10(icd10: Any) -> str | None:
    """Resolve one of the anatomical sites covered by the supplied WHO tables."""
    if not icd10:
        return None
    code = re.sub(r"[^A-Z0-9]", "", str(icd10).upper())
    if code.startswith("C56"):
        return "OVARY"
    if code.startswith("C48"):
        return "PERITONEUM"
    if code.startswith("C570") or code.startswith("C57.0"):
        return "FALLOPIAN_TUBE"
    return None


def who_codes_missing_from_icdo(icdo: dict, who: dict) -> list[str]:
    """Return WHO codes missing from the loaded ICD-O modules."""
    who_codes = {normalize_morphology_code(e.get("code")) for e in who.get("entries", [])}
    return sorted(code for code in who_codes if code and code not in icdo)
