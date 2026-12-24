"""Every example, held against its schema and against its Python type.

examples/<contract>/good/*.json     a document both must take, and the type must write back unchanged
examples/<contract>/wrong/*.json    {"because", "at", "document"}: a document both must refuse, the schema at the place
                                    named. With "rule": true the schema cannot say it, and only the types refuse.

The Go side does the same: backend/internal/contract and backend/internal/httpapi.
"""

import json
from pathlib import Path
from typing import Any, get_args

import pytest
from jsonschema import Draft202012Validator
from openapi_schema_validator import OAS30Validator
from openapi_spec_validator import validate as validate_openapi
from projectq_contracts import captions, node, recognition, tasks
from pydantic import TypeAdapter, ValidationError
from referencing import Registry, Resource

ROOT = Path(__file__).parents[1]
SCHEMAS = {p.name: json.loads(p.read_text()) for p in (ROOT / "schemas").glob("*.json")}
REGISTRY: Registry[Any] = Registry().with_resources(
    (name, Resource.from_contents(schema)) for name, schema in SCHEMAS.items()
)
API = json.loads((ROOT / "openapi/api.json").read_text())

TYPES: dict[str, Any] = {
    "recognition": recognition.Recognition,
    "captions": captions.CaptionFile,
    "tasks.prepare_input": tasks.PrepareInput,
    "tasks.recognize_input": tasks.RecognizeInput,
    "tasks.render_input": tasks.RenderInput,
    "tasks.output": tasks.Output,
    "node.start": node.Start,
    "node.unwanted": node.Unwanted,
    "node.prepare_order": node.PrepareOrder,
    "node.recognize_order": node.RecognizeOrder,
    "node.render_order": node.RenderOrder,
    "node.call": node.Call,
    "node.progress": node.Progress,
    "node.prepare_result": node.PrepareResult,
    "node.recognize_result": node.RecognizeResult,
    "node.render_result": node.RenderResult,
    "node.failure": node.Failure,
    "node.receipt": node.Receipt,
}
"""The API has no Python types: workers do not call it."""


def contract(path: Path) -> str:
    return path.parent.parent.name


def files(which: str) -> list[Any]:
    found = sorted((ROOT / "examples").glob(f"*/{which}/*.json"))
    return [pytest.param(p, id=f"{contract(p)}/{p.stem}") for p in found]


def validator(name: str) -> Any:
    kind, _, definition = name.partition(".")
    if kind == "api":
        root = {"$ref": f"#/components/schemas/{definition}", "components": API["components"]}
        return OAS30Validator(root)
    ref = f"{kind}.schema.json" + (f"#/$defs/{definition}" if definition else "")
    return Draft202012Validator({"$ref": ref}, registry=REGISTRY)


def refusals(name: str, document: Any) -> list[str]:
    """Where the schema refuses it, as JSON pointers."""
    return ["".join(f"/{part}" for part in e.absolute_path) for e in validator(name).iter_errors(document)]


@pytest.mark.parametrize("path", files("good"))
def test_good(path: Path) -> None:
    name, document = contract(path), json.loads(path.read_text())
    assert refusals(name, document) == []
    if name in TYPES:
        read = TypeAdapter(TYPES[name]).validate_json(path.read_bytes())
        assert json.loads(read.to_json()) == document


@pytest.mark.parametrize("path", files("wrong"))
def test_wrong(path: Path) -> None:
    name, example = contract(path), json.loads(path.read_text())
    at = refusals(name, example["document"])
    if example.get("rule"):
        assert at == [], "the schema refuses it too: then it is no rule"
        assert name in TYPES, "nothing here would refuse it"
    else:
        assert example["at"] in at
    if name in TYPES:
        with pytest.raises(ValidationError):
            TypeAdapter(TYPES[name]).validate_json(json.dumps(example["document"]))


def test_every_contract_has_good_and_wrong_examples() -> None:
    helpers = {"address", "order", "usage", "known_stage", "file_code", "node_code"}
    messages = {f"node.{d}" for d in SCHEMAS["node.schema.json"]["$defs"] if d not in helpers}
    messages |= {f"tasks.{d}" for d in SCHEMAS["tasks.schema.json"]["$defs"]}
    assert set(TYPES) == messages | {"recognition", "captions"}
    whole = {"JobRequest", "Job", "ErrorAnswer", "SourceList", "Capacity", "Event", "EventPage"}
    for name in set(TYPES) | {f"api.{w}" for w in whole}:
        for which in ("good", "wrong"):
            assert list((ROOT / "examples" / name / which).glob("*.json")), f"{name} has no {which} example"


def test_an_order_is_read_by_its_step() -> None:
    for name in ("unwanted", "prepare_order", "recognize_order", "render_order"):
        for path in (ROOT / "examples" / f"node.{name}" / "good").glob("*.json"):
            assert type(node.ORDER.validate_json(path.read_bytes())) is TYPES[f"node.{name}"]
            assert refusals("node.order", json.loads(path.read_text())) == []


def test_the_api_shows_the_same_caption_file() -> None:
    """The file has one shape and is written down twice: as the renderer's schema, and in the API for the apps."""
    for path in (ROOT / "examples/captions/good").glob("*.json"):
        assert refusals("api.CaptionFile", json.loads(path.read_text())) == []
    own, api = SCHEMAS["captions.schema.json"], API["components"]["schemas"]
    caption = own["properties"]["captions"]["items"]
    assert set(own["properties"]) == set(api["CaptionFile"]["properties"])
    assert set(own["required"]) == set(api["CaptionFile"]["required"])
    assert set(caption["properties"]) == set(api["Caption"]["properties"])
    assert set(caption["required"]) == set(api["Caption"]["required"])


def test_named_codes_are_the_schemas() -> None:
    defs = SCHEMAS["node.schema.json"]["$defs"]
    assert list(get_args(node.Stage)) == defs["known_stage"]["enum"]
    assert list(get_args(node.FileCode)) == defs["file_code"]["enum"]
    assert list(get_args(node.NodeCode)) == defs["node_code"]["enum"]


def test_an_address_is_not_printed() -> None:
    path = next((ROOT / "examples/node.render_order/good").glob("*.json"))
    assert "Signature" not in repr(node.RenderOrder.model_validate_json(path.read_bytes()))


def test_schemas_are_valid() -> None:
    for schema in SCHEMAS.values():
        Draft202012Validator.check_schema(schema)
    validate_openapi(API)
