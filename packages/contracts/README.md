# The contracts

What the parts exchange, in a form no language owns. What each document means and why it looks as it does: `docs/recognition-format.md`, `docs/api.md`, `docs/system-design.md` ("Tasks and reports").

| Here | What |
|---|---|
| `schemas/recognition`, `schemas/captions` | what is stored: the Recognition (format 1) and the caption file (`captions/1`) |
| `schemas/tasks` | what travels through Hatchet: ids only |
| `schemas/node` | what a worker and the control plane say to each other |
| `schemas/common` | shapes the others share: ids, times, codes |
| `openapi/api.json` | the API, OpenAPI 3.0.3. The backend's types and routes are generated from it (`make generate`), and so will the apps' clients be |
| `examples/<contract>/good` | documents that both languages must take and write back unchanged |
| `examples/<contract>/wrong` | documents that both must refuse: `because` says why, `at` where. `rule` marks what no schema can say: the types refuse it, in these words |
| `src/`, `contracts.go` | the Python types (pydantic); the schemas embedded for Go, whose types are in `backend/internal/contract` |

## Changing one

1. Change the schema, and add an example: a good one that uses the change, and a wrong one if it sets a new limit.
2. Change the types on both sides, or run `make generate` for the API. In the same commit.
3. For the API: `components.examples` in `api.json` are copies of files in `examples/api.*`, for the docs page. A test names the one that differs.
4. `make check`. Tell whoever works on the other side.

Do not use `propertyNames`: the Go library then reports a wrong place now and then (v6.0.3). `patternProperties` with `additionalProperties: false` says the same.

Field names are in lower case, everywhere: Go would take `Duration` for `duration`, so the backend refuses a document with a capital in a name.

What may change: a new field that may be absent, a new code. A field never changes its meaning. A stored format that must break gets a new number, and the old one stays readable for good, with its example.

The caption file is written down twice, in `schemas/captions` for the renderer and in `openapi/api.json` for the apps. A test holds them together, and another holds the Python types to the schemas, keyword by keyword.

## Where the examples come from

`recognition/good` and `captions/good` are real engine results, made by `spikes/recognition-format/examples.py`; those named `made-up-*` are not, because no real result has the case yet. `made_by` is invented everywhere: the saved results do not record it. All other examples are written by hand.

The Arabic is the Tanzil Project's Uthmani text (CC BY 3.0, [tanzil.net](https://tanzil.net)), the translation Pickthall's of 1930. The translation is the freest we have; our copy of it came through Quran.com and is to be replaced by one from a public-domain library before launch (`docs/licences.md`), these examples with it.
