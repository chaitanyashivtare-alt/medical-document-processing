"""Group per-document extractions into one pseudonymous record per patient.

Nothing is inferred or averaged: findings keep the documents they came from, lab
results stay a per-document list, conflicting facts are reported, never resolved.
"""

from __future__ import annotations

from collections import defaultdict

RECORD_SCHEMA_VERSION = "1.1"
_TERM_FIELDS = ("diagnoses", "symptoms", "procedures", "past_history")
_NOTICE = ("Pseudonymous record assembled from extracted statements. Documents are linked "
           "only by an exact medical record number. Not a diagnosis; missing values are null.")


def _strip(item: dict, *drop: str) -> dict:
    return {k: v for k, v in item.items() if k not in ("span", *drop)}


def _terms(docs: list[dict], field: str) -> list[dict]:
    by_name: dict[str, dict] = {}
    for d in docs:
        for it in d["extraction"][field]:
            e = by_name.setdefault(it["name"], {"name": it["name"], "document_ids": [],
                                                "certainties": set()})
            if d["document_id"] not in e["document_ids"]:
                e["document_ids"].append(d["document_id"])
            e["certainties"].add(it.get("certainty", "stated"))
    return [{"name": e["name"], "document_ids": e["document_ids"],
             "certainty": "stated" if "stated" in e["certainties"] else "uncertain"}
            for e in sorted(by_name.values(), key=lambda x: x["name"].lower())]


def _clinicians(docs: list[dict]) -> list[dict]:
    """Doctor names as written in each document (shown to administrators and clinicians)."""
    by_name: dict[str, list[str]] = {}
    for d in docs:
        for name in d.get("people", {}).get("doctors", []):
            ids = by_name.setdefault(name, [])
            if d["document_id"] not in ids:
                ids.append(d["document_id"])
    return [{"name": n, "document_ids": ids}
            for n, ids in sorted(by_name.items(), key=lambda x: x[0].lower())]


def _build_one(patient_id: str, linked_by: str, docs: list[dict],
               link_warnings: list[str]) -> dict:
    docs = sorted(docs, key=lambda d: d["document_id"])
    warnings = list(dict.fromkeys(link_warnings))

    genders = {d["extraction"]["demographics"]["gender"]["value"]
               for d in docs if d["extraction"]["demographics"]["gender"]}
    if len(genders) > 1:
        warnings.append("conflicting_gender_across_documents")
    ages = []
    for d in docs:
        a = d["extraction"]["demographics"]["age"]
        if a:   # ages of 90+ are generalised to a band by de-identification: keep the band, not "missing"
            ages.append({"document_id": d["document_id"], "age_years": a["age_years"],
                         **({"band": a["band"]} if a.get("band") else {})})

    meds: dict[str, dict] = {}
    for d in docs:
        for m in d["extraction"]["medications"]:
            e = meds.setdefault(m["name"], {"name": m["name"], "document_ids": [], "entries": []})
            e["document_ids"].append(d["document_id"])
            e["entries"].append({"document_id": d["document_id"],
                                 **_strip(m, "name", "section")})

    labs = [{"document_id": d["document_id"], **_strip(r, "section")}
            for d in docs for r in d["extraction"]["lab_results"]]

    all_missing = set.intersection(*(set(d["extraction"]["missing_fields"]) for d in docs))
    for d in docs:
        warnings += [f"{d['document_id']}: {w}" for w in d["extraction"]["warnings"]]

    return {
        "schema_version": RECORD_SCHEMA_VERSION,
        "patient_id": patient_id,
        "linked_by": linked_by,
        "document_count": len(docs),
        "document_ids": [d["document_id"] for d in docs],
        "demographics": {
            "gender": {"value": next(iter(genders)), "evidence": "stated"} if len(genders) == 1 else None,
            "age_by_document": ages,
        },
        "encounters": [{"document_id": d["document_id"], **d["extraction"]["encounter"]} for d in docs],
        "clinicians": _clinicians(docs),
        **{f: _terms(docs, f) for f in _TERM_FIELDS},
        "medications": sorted(meds.values(), key=lambda x: x["name"].lower()),
        "lab_results": labs,
        "missing_in_all_documents": sorted(all_missing),
        "warnings": warnings,
        "privacy": {"pseudonymous": True,
                    "residual_check_all_clean": all(
                        d["privacy"]["residual_check"] == "clean" for d in docs),
                    "date_policy": docs[0]["privacy"]["date_policy"]},
        "notice": _NOTICE,
    }


def build_patient_records(items: list[dict]) -> list[dict]:
    """`items`: dicts with document_id, patient_id, linked_by, link_warning, extraction, privacy."""
    groups: dict[str, list[dict]] = defaultdict(list)
    for it in items:
        groups[it["patient_id"]].append(it)
    out = []
    for pid, docs in sorted(groups.items()):
        warns = [d["link_warning"] for d in docs if d.get("link_warning")]
        out.append(_build_one(pid, docs[0]["linked_by"], docs, warns))
    return out
