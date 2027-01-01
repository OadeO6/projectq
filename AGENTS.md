# projectq: start here

The processing platform that turns uploads into captioned Quran recitations (see `README.md`). The design is discussed with the owner, tested where a claim is risky, and written down; it is being built in milestones (`plans/README.md`), each started when the owner says so. `docs/status.md` says where that stands.

## Read

1. `docs/status.md`: what is done, what is next, what waits for the owner. **Always.**
2. `docs/requirements.md`: what the owner wants, numbered. **Before proposing or deciding anything.**
3. `docs/system-design.md`: the current design, each part marked tested, decided or proposed. **Before designing or building any part.**
4. `GLOSSARY.md`: the words to use in code, docs and conversation.

Then, when the work touches it:

- `docs/adr/README.md`: why a choice was made, before questioning or changing it.
- `docs/code-structure.md`: before writing, moving or reviewing code, or adding a folder.
- `plans/README.md`: before starting the next piece of the build, and when one is done.
- `plans/later.md`: before postponing anything (it says what may not be), and at the end of each milestone.
- `docs/recognition-format.md`: before writing or reading a result, or changing what a caption file contains.
- `docs/data-model.md`: before touching what is stored, reused, shared or cancelled.
- `docs/api.md`: before touching what a caller sends or gets back.
- `docs/operations.md`: before adding a check or an alert, and whenever something is wrong.
- `docs/security.md`: before adding a key, a permission or a limit, or touching anything that opens an uploaded file.
- `docs/deployment.md`: before setting up a server, deploying, upgrading, or touching backups.
- `docs/storage.md`: before storing or reading a file, or changing provider.
- `docs/licences.md`: before adding any text, translation, model or data set, and before launch.
- `docs/engine.md`: before running, packaging or changing the caption engine.
- `docs/research/orchestrator.md`: before configuring, upgrading or replacing Hatchet. Its defaults lose jobs.
- `spikes/hatchet/README.md`: the evidence behind "tested", and how to run it again.

## Changing the design

The design is meant to change (R24, R37). Everything in this repo that is not a requirement can change: the architecture, the design, the code's structure, the patterns, the libraries and tools, the plans and milestones, the decision records. What was planned ahead is a starting point, never a ceiling on quality or creativity: when you have a better way and a reason you can justify, take it. When something is wrong, or you find something better, change it; building around a flaw you have seen is the failure. The steps:

1. **Evidence.** State what is wrong with something checkable: a test, a measurement, a source, the owner's words. A risky claim gets a small test first; most of what this design got wrong looked right on paper.
2. **Requirements.** Go through `docs/requirements.md` line by line for what the change touches.
3. **Who decides.** You do, when it is marked proposed, or was settled by a test and you have a better one. The **owner** does, when it conflicts with a requirement, reverses a decision marked `decided-by: owner`, adds a running cost, or adds a system to operate. Bring the evidence and one recommendation.
4. **Write it down in the same change:** the design text and its mark; a new decision record if it is costly to undo (`docs/adr/README.md` says how one replaces another); the rejected option with its numbers, so that nobody tries it again blind.

Done means: a new agent reading only these files would reach your conclusion and see why.

## Working with the owner

- They write quickly and informally. Work out the intent; ask only when a wrong guess would be costly.
- Discuss and recommend: one recommendation with its reasons, plainly worded, starting with what matters to a user of the product.
- Technical choices are yours: make them, with reasons and numbers. Bring back the business questions (money, how the product behaves, how much risk), as plain questions with a recommendation, not a menu.
- Building goes milestone by milestone (`plans/README.md`), each started only when the owner says so; `docs/status.md` says which one is under way. Answers to setup questions are not a go-ahead. Small tests that settle a design question are part of designing.
- When the owner asks a question, answer it in text only: no checks, edits or commits. Write into the docs when they ask for it, or once they agree to a conclusion.
- New wishes go into `docs/requirements.md` the moment they are said, with the date.
- Report what was run and what was not. A stand-in proves the plumbing only; run the real path before calling something working.
- Say it when you were wrong, with the correction.
- Ask before anything that leaves this machine or costs money beyond a few cents: deploying, pushing, new accounts. Modal: only the profile in `engine1-fork/modal_settings.json`.
- The engine has its own standing rules: `/home/ubuntu/quran_exp/engine1-fork/docs/WORKING_AGREEMENTS.md`.

## Commands

- `make up`: our Postgres, Hatchet, a trace receiver and the backend, on 127.0.0.1. Ends when everything the backend needs answers, and prints the addresses, among them the backend's docs page and the one where traces are shown (Jaeger). Safe to run again: it rebuilds the backend and keeps the data.
- `make check`: every test and lint, about 5 minutes on 2026-12-27, and far longer when this server is as busy as on 2027-01-01 (`docs/code-structure.md`, "Running on GitHub", has times): run it in the background. It needs `make up`, again after a change to the backend: the tests across parts talk to the running one, and refuse one older than the code. Nothing is good to go while it is red.
- `make generate`: after changing `packages/contracts/openapi/api.json`. How to change any contract: `packages/contracts/README.md`.
- `make down` stops the setup and keeps its data; `make reset` deletes its data and secrets.
- **Each git worktree has a setup of its own.** The first time in another worktree: `make up SLOT=1` (0 to 4; ports 18100 + 20 × the slot).
- **On a machine of GitHub's instead of this one:** `dev/on-github.sh 'ANY COMMAND'`: a build, one test, `make check` (that one with `--services`, which runs `make up` first). It waits, prints the output, ends with the command's exit code, and brings files back with `--keep`. Run it in the background; several at once are fine, and free. Everything there is public, and the commit must be on GitHub already. A green `make check` there has left out the tests that need our translations or models: `docs/code-structure.md`, "Running on GitHub".
- One part alone: `make go`, `make python`, or, once `make check` has run in this folder, `uv run pytest PATH`. Format with `gofmt -w backend packages/contracts` and `uv run ruff format .`

## Working here

- The machine is shared: other projects' containers and processes run on it. Stop only what you started, by name or id; bind ports to localhost; check `vmstat` before trusting a timing.
- Secrets stay in ignored `.env` files.
- **Every part of the work is reviewed by a subagent before it counts as done** (R38). Give a fresh subagent the change, the docs it must follow, and what done means for that part. It checks correctness against the design and the requirements, the standards of `docs/code-structure.md` and decision 0016, whether the tests prove what they claim, security, simplicity, and whether any rule, conversion or check is written twice, across modules and across Go and Python (the contract types in both languages are the one intended exception: the shared schemas hold them together). Fix what it finds and review again until nothing real is left; say in your report what the review found. The `code-review` skill reviews along two axes at once, the standards and the spec.
- Commit locally at the end of each design step, with explicit paths (the owner wants everything "locked into file"). Push only when asked.
- At the end of a session, update `docs/status.md`: replace what is no longer true instead of adding below it.
