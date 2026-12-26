"""Every example, held against its schema and against its Python type.

examples/<contract>/good/*.json     a document both must take, and the type must write back unchanged
examples/<contract>/wrong/*.json    {"because", "at", "document"}: a document both must refuse, the schema at the place
                                    named. "rule" marks what no schema can say: only the types refuse it, with these
                                    words.

The Go side does the same: backend/internal/contract and backend/internal/httpapi.
"""

import json
from collections.abc import Iterator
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
    "node.standing": node.Standing,
    "node.refusal": node.Refusal,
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
    return Draft202012Validator({"$ref": ref}, registry=REGISTRY, format_checker=Draft202012Validator.FORMAT_CHECKER)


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
        with pytest.raises(ValidationError) as refused:
            TypeAdapter(TYPES[name]).validate_json(json.dumps(example["document"]))
        assert example.get("rule", "") in str(refused.value)


LONG, NO_SUCH_DAY = "x" * 5000, "2026-02-31T00:00:00.000Z"
STRANGE: list[Any] = [True, -1, 0, 1.5, 200, 10**6, "", "x", "X y", LONG, NO_SUCH_DAY, [], {}, ["x"]]


def places(node: Any, at: tuple[Any, ...] = ()) -> Iterator[tuple[Any, ...]]:
    if at:
        yield at
    inner = node.items() if isinstance(node, dict) else enumerate(node[:2]) if isinstance(node, list) else ()
    for key, value in inner:
        yield from places(value, (*at, key))


def changed(document: Any, at: tuple[Any, ...]) -> Iterator[Any]:
    """The document without what is at this place, with a list's first item twice, and with something strange there."""
    *way, last = at

    def copy() -> tuple[Any, Any]:
        whole = json.loads(json.dumps(document))
        holder = whole
        for key in way:
            holder = holder[key]
        return whole, holder

    whole, holder = copy()
    del holder[last]
    yield whole
    whole, holder = copy()
    if isinstance(holder[last], list) and holder[last]:
        holder[last].append(holder[last][0])
        yield whole
    for value in STRANGE:
        whole, holder = copy()
        if holder[last] != value:  # to Python, true is 1
            holder[last] = value
            yield whole


@pytest.mark.parametrize("name", TYPES)
def test_schema_and_type_agree_on_every_change(name: str) -> None:
    """Both are written by hand. Change the good examples at one place after the other: what one refuses, so does the
    other, except for the rules a schema cannot say."""
    schema, read = validator(name), TypeAdapter(TYPES[name])
    seen = set()
    for path in sorted((ROOT / "examples" / name / "good").glob("*.json")):
        document = json.loads(path.read_text())
        for at in places(document):
            place = tuple("item" if isinstance(key, int) else key for key in at)
            if place in seen:
                continue
            seen.add(place)
            for strange in changed(document, at):
                taken = schema.is_valid(strange)
                try:
                    read.validate_json(json.dumps(strange))
                except ValidationError as error:
                    ours = all(e["type"] == "value_error" for e in error.errors())
                    assert not taken or ours, f"only the type refuses a change at {at}: {error}"
                else:
                    assert taken, f"only the schema refuses a change at {at}: {strange!r:.300}"


def shape(node: Any, document: Any) -> Any:
    """A schema with its references followed, and without what says nothing about which documents are taken."""
    if isinstance(node, list):
        return [shape(n, document) for n in node]
    if not isinstance(node, dict):
        return node
    if "$ref" in node:
        beside = set(node) - {"$ref", "title", "description", "default"}
        assert not beside, f"put {beside} into what {node['$ref']} names: here it would not be compared"
        file, _, way = node["$ref"].partition("#")
        found = document = SCHEMAS[file] if file else document
        for key in filter(None, way.split("/")):
            found = found[key]
        return shape(found, document)
    if "anyOf" in node:  # how pydantic writes a field that may be absent
        (node,) = (n for n in node["anyOf"] if n != {"type": "null"})
        return shape(node, document)
    # Rules across fields: pydantic does not write them down. They have wrong examples of their own.
    silent = {"$schema", "$defs", "title", "description", "default", "oneOf", "dependentRequired"}
    out = {k: v for k, v in node.items() if k not in silent}
    if "const" in out:
        out["enum"] = [out.pop("const")]
    if "enum" in out:
        out.pop("type", None)
    if "patternProperties" in out:
        out["additionalProperties"] = False
    for k in ("properties", "patternProperties"):
        if k in out:
            out[k] = {name: shape(n, document) for name, n in out[k].items()}
    if "items" in out:
        out["items"] = shape(out["items"], document)
    return out | {"required": sorted(out.get("required", []))} if out.get("type") == "object" else out


@pytest.mark.parametrize("name", TYPES)
def test_the_type_says_what_the_schema_says(name: str) -> None:
    kind, _, definition = name.partition(".")
    schema = SCHEMAS[f"{kind}.schema.json"]
    written = TYPES[name].model_json_schema()
    assert shape(written, written) == shape(schema["$defs"][definition] if definition else schema, schema)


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
    broken = json.loads(path.read_text()) | {"source": 7}
    broken["read"]["url"] = "ftp://bucket/x?X-Amz-Signature=1"
    with pytest.raises(ValidationError) as refused:
        node.ORDER.validate_python(broken)
    assert "Signature" not in str(refused.value)
    with pytest.raises(ValidationError) as refused:
        node.RenderOrder.model_validate(broken)
    assert "Signature" not in str(refused.value)


def test_the_api_shows_the_examples_that_are_tested() -> None:
    shown = API["components"]["examples"]
    for key, example in shown.items():
        document, name = key.split(".")
        path = ROOT / f"examples/api.{document}/good/{name}.json"
        assert example["value"] == json.loads(path.read_text()), (
            f"components.examples.{key} is not {path.name} any more"
        )
    # Whatever is JSON on the docs page has one, and each is of the document it stands beside.
    for where in [*API["paths"].values(), API["components"]["responses"]]:
        for media in contents(where):
            schema = media["schema"]["$ref"].split("/")[-1]
            refs = [e["$ref"].removeprefix("#/components/examples/") for e in media["examples"].values()]
            assert refs and all(r in shown and r.startswith(schema + ".") for r in refs), f"{schema}: {refs}"
    # Reading a job shows it in every state it can be in, and the live stream shows two of them.
    ok = API["paths"]["/v1/jobs/{id}"]["get"]["responses"]["200"]["content"]["application/json"]["examples"]
    states = {shown[e["$ref"].split("/")[-1]]["value"]["state"] for e in ok.values()}
    assert states == set(API["components"]["schemas"]["JobState"]["enum"])
    stream = API["paths"]["/v1/jobs/{id}/events"]["get"]["responses"]["200"]["content"]["text/event-stream"]["example"]
    events = [json.loads(e.removeprefix("event: job\ndata: ")) for e in stream.split("\n\n") if e]
    assert events == [shown["Job.recognising"]["value"], shown["Job.completed"]["value"]]
    # Examples with the same id are one job: what was asked stays, and its times never change once they are known.
    jobs: dict[str, dict[str, Any]] = {}
    for example in (e["value"] for key, e in shown.items() if key.startswith("Job.")):
        asked = {k: example.get(k) for k in ("reference", "mode", "priority")}
        asked |= {"sources": example["outputs"]["captions"]["sources"]}
        asked |= {k: v for k, v in example["times"].items() if k != "ended"}
        known = jobs.setdefault(example["id"], {})
        assert known | asked == asked | known, f"{example['state']}: {asked} is not {known}"
        known |= asked
    assert events[0]["since"] < events[1]["since"]
    # Every call stands in one of the page's groups.
    calls = [call for path in API["paths"].values() for verb, call in path.items() if verb != "parameters"]
    assert {tag for call in calls for tag in call["tags"]} == {group["name"] for group in API["tags"]}
    assert all(len(call["tags"]) == 1 for call in calls)


def contents(node: Any) -> Iterator[dict[str, Any]]:
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "application/json":
                yield value
            else:
                yield from contents(value)


def test_schemas_are_valid() -> None:
    for schema in SCHEMAS.values():
        Draft202012Validator.check_schema(schema)
    validate_openapi(API)
