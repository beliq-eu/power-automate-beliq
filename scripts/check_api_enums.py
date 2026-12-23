#!/usr/bin/env python3
"""The connector's enums against the enums of the API it calls.

Every enum the connector definition types is a copy of one in the API's own
openapi.json. A value the connector offers must be one the API has. A value the
API has that the connector leaves out must stand in LEFT_OUT with its reason,
and a reason for a value the connector now offers, or the API no longer has,
fails too, so that no reason outlives its value.

Reads https://api.beliq.eu/openapi.json, or the file given as the one argument.
Exit codes: 0 clean, 1 findings, 2 the spec could not be read.
"""

from __future__ import annotations

import json
import sys
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SWAGGER = ROOT / "Beliq" / "apiDefinition.swagger.json"
SPEC_URL = "https://api.beliq.eu/openapi.json"
FETCH_TIMEOUT_S = 60

WAITS_FOR_IMPORT = (
    "Widening this enum changes the connector definition, which waits for the "
    "connector's first live import in a tenant (README.md, Status and follow-ups)."
)
VALIDATE_DETECTS = WAITS_FOR_IMPORT + " With auto, Validate detects the format from the document."
NO_RULESET = "GET /v1/rulesets has no entry for it, so no check depth is published for it."
PARSE_READS_CII_AND_UBL = "POST /v1/parse reads CII and UBL documents only, whatever its format hint says."
STANDARD_DEFAULT = "The profile the API applies to its standard when the request names none."
SET_IN_FACTURX_PROFILE = "Factur-X and ZUGFeRD take their profile in facturxProfile, a field of its own here."

LEFT_OUT: dict[str, dict[str, str]] = {
    "validate format": {
        "fatturapa": VALIDATE_DETECTS,
        "facturae": VALIDATE_DETECTS,
        "eslog": VALIDATE_DETECTS,
        "poland_ksef_fa3": VALIDATE_DETECTS,
        "sdi_messaggio": "An SdI file message, not an invoice. " + NO_RULESET,
        "poland_ksef_fa2": "KSeF FA(2), the structure FA(3) replaced. " + NO_RULESET,
    },
    "parse format": {
        value: PARSE_READS_CII_AND_UBL
        for value in ("fatturapa", "facturae", "eslog", "sdi_messaggio", "poland_ksef_fa2", "poland_ksef_fa3")
    },
    "convert targetProfile": {
        "minimum": WAITS_FOR_IMPORT,
        "basic": WAITS_FOR_IMPORT,
    },
    "generate facturxProfile": {
        "minimum": WAITS_FOR_IMPORT,
        "basic": WAITS_FOR_IMPORT,
    },
    "generate profile": {
        "xrechnung": STANDARD_DEFAULT,
        "peppol": STANDARD_DEFAULT,
        "ordinaria": STANDARD_DEFAULT,
        "eracun": STANDARD_DEFAULT,
        "fa3": STANDARD_DEFAULT,
        "romania-ro-cius": WAITS_FOR_IMPORT,
        **{
            value: SET_IN_FACTURX_PROFILE
            for value in ("minimum", "basicwl", "basic", "en16931", "extended", "extended-ctc-fr")
        },
    },
}


def resolve(node: dict, doc: dict) -> dict:
    while "$ref" in node:
        target = doc
        for key in node["$ref"].removeprefix("#/").split("/"):
            target = target[key]
        node = target
    return node


def enum_values(schema: dict, doc: dict) -> list[str]:
    """The values of an enum, also when the API spells it as anyOf or oneOf of one-value enums."""
    schema = resolve(schema, doc)
    if "enum" in schema:
        return list(schema["enum"])
    values: list[str] = []
    for key in ("anyOf", "oneOf"):
        for branch in schema.get(key, []):
            values += enum_values(branch, doc)
    return values


def parameter(doc: dict, path: str, name: str) -> dict:
    for param in doc["paths"][path]["post"].get("parameters", []):
        param = resolve(param, doc)
        if param["name"] == name:
            return param
    raise KeyError(f"POST {path} has no parameter {name}")


def connector_param(path: str, name: str) -> Callable[[dict], list[str]]:
    return lambda swagger: list(parameter(swagger, path, name)["enum"])


def connector_property(definition: str, name: str) -> Callable[[dict], list[str]]:
    return lambda swagger: list(swagger["definitions"][definition]["properties"][name]["enum"])


def api_param(path: str, name: str) -> Callable[[dict], list[str]]:
    return lambda spec: enum_values(parameter(spec, path, name)["schema"], spec)


def generate_body(spec: dict) -> dict:
    content = spec["paths"]["/v1/generate"]["post"]["requestBody"]["content"]
    return resolve(content["application/json"]["schema"], spec)


def api_generate_property(name: str) -> Callable[[dict], list[str]]:
    return lambda spec: enum_values(generate_body(spec)["properties"][name], spec)


def api_invoice_property(name: str) -> Callable[[dict], list[str]]:
    def read(spec: dict) -> list[str]:
        invoice = resolve(generate_body(spec)["properties"]["invoice"], spec)
        return enum_values(invoice["properties"][name], spec)

    return read


def api_finding_severity(spec: dict) -> list[str]:
    content = spec["paths"]["/v1/validate"]["post"]["responses"]["200"]["content"]
    data = resolve(resolve(content["application/json"]["schema"], spec)["properties"]["data"], spec)
    finding = resolve(resolve(data["properties"]["errors"], spec)["items"], spec)
    return enum_values(finding["properties"]["severity"], spec)


@dataclass(frozen=True)
class Pair:
    name: str
    connector: Callable[[dict], list[str]]
    api: Callable[[dict], list[str]]


PAIRS = [
    Pair("validate format", connector_param("/v1/validate", "format"), api_param("/v1/validate", "format")),
    Pair("parse format", connector_param("/v1/parse", "format"), api_param("/v1/parse", "format")),
    Pair("convert sourceFormat", connector_param("/v1/convert", "sourceFormat"), api_param("/v1/convert", "sourceFormat")),
    Pair("convert targetFormat", connector_param("/v1/convert", "targetFormat"), api_param("/v1/convert", "targetFormat")),
    Pair("convert targetProfile", connector_param("/v1/convert", "targetProfile"), api_param("/v1/convert", "targetProfile")),
    Pair("generate standard", connector_property("GenerateRequest", "standard"), api_generate_property("standard")),
    Pair("generate output", connector_property("GenerateRequest", "output"), api_generate_property("output")),
    Pair("generate facturxProfile", connector_property("GenerateRequest", "facturxProfile"), api_generate_property("facturxProfile")),
    Pair("generate profile", connector_property("GenerateRequest", "profile"), api_generate_property("profile")),
    Pair("generate template", connector_property("GenerateRequest", "template"), api_generate_property("template")),
    Pair("invoice documentType", connector_property("Invoice", "documentType"), api_invoice_property("documentType")),
    Pair("validate finding severity", connector_property("Finding", "severity"), api_finding_severity),
]


def compare(name: str, connector: list[str], api: list[str], left_out: dict[str, str]) -> list[str]:
    findings = [f"{name}: offers {value!r}, which the API does not take" for value in connector if value not in api]
    missing = [value for value in api if value not in connector]
    findings += [
        f"{name}: leaves out {value!r}, which the API takes; offer it, or give the reason in LEFT_OUT"
        for value in missing
        if value not in left_out
    ]
    findings += [
        f"{name}: LEFT_OUT gives a reason for {value!r}, which the connector "
        + ("offers" if value in connector else "and the API both lack")
        for value in left_out
        if value not in missing
    ]
    return findings


def check(swagger: dict, spec: dict) -> list[str]:
    findings: list[str] = []
    for name in LEFT_OUT.keys() - {pair.name for pair in PAIRS}:
        findings.append(f"LEFT_OUT names {name!r}, which no pair checks")
    for pair in PAIRS:
        try:
            connector, api = pair.connector(swagger), pair.api(spec)
        except KeyError as err:
            findings.append(f"{pair.name}: not found ({err})")
            continue
        findings += compare(pair.name, connector, api, LEFT_OUT.get(pair.name, {}))
    return findings


def read_spec(source: str | None) -> dict:
    if source:
        return json.loads(Path(source).read_text(encoding="utf-8"))
    with urllib.request.urlopen(SPEC_URL, timeout=FETCH_TIMEOUT_S) as response:
        return json.load(response)


def main(argv: list[str]) -> int:
    try:
        spec = read_spec(argv[1] if len(argv) > 1 else None)
    except (OSError, ValueError) as err:
        print(f"check_api_enums: could not read the API spec: {err}", file=sys.stderr)
        return 2
    swagger = json.loads(SWAGGER.read_text(encoding="utf-8"))
    findings = check(swagger, spec)
    for finding in findings:
        print(f"  {finding}", file=sys.stderr)
    version = spec.get("info", {}).get("version", "?")
    print(f"check_api_enums: {len(PAIRS)} enums against openapi.json {version}, {len(findings)} findings")
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
