# What the owner wants

The owner's requirements, numbered so that a decision can name the ones it serves. This file is the measure for every design choice: **a choice that conflicts with a line here goes to the owner before it is made.** The design may change freely; this file changes only when the owner says something new. Add the date and, where the wording matters, the owner's own words.

Marks: **[owner]** said by the owner. **[derived]** our reading of what the owner said; correct it when the owner does.

## The product

- **R1 [owner 12-19]** First product: a simple auto-caption mobile app, the MVP, with low traffic.
- **R2 [owner 12-19]** Then, soon after: a social platform for sharing Quranic videos, used from many countries. "the processing will run on every single video that is to be posted", and every user scrolling the reels gets the result of each video they see.
- **R3 [owner 12-19]** On the social platform each upload also goes through various classifiers. Most processing must be quick, and users are often waiting for it.
- **R4 [owner, engine rules]** Paying users read the captions: nothing obviously wrong and nothing misleading may reach them. A caption under the wrong verse is the worst case.

## Processing

- **R5 [owner 12-14]** GPU mode runs on Modal. CPU mode runs on a number of servers that can be added and removed.
- **R6 [owner 12-19]** A CPU node is an ordinary server the owner already runs (a VPS or similar), connected as a node with a capacity. The main server can be one too when it has room.
- **R7 [owner 12-19]** Modal is just another node, of the GPU kind. Another Modal account or another GPU provider must be addable. "make everything modular"
- **R8 [owner 12-19]** The backend decides CPU or GPU. Free and paid tiers are the backend's logic, never the orchestrator's.
- **R9 [owner 12-19]** GPU mode: the user waits on the screen and expects the result "almost instantly". A cold start of about 7 s, which Modal's memory snapshot gives, is "manageable" [12-21].
- **R10 [owner 12-19]** CPU mode: also fast. For long audio the user can leave and is notified when it is ready.
- **R11 [owner 12-19]** Audio that was already processed is not processed again, whether CPU or GPU did it, unless forced.
- **R12 [owner 12-19]** Every result can be traced to the engine version that made it. The version stays 0 until the first official deployment.
- **R13 [owner 12-19]** Progress can be followed, even if coarse. Stuck work is visible. The time spent in each place is measured, including time in the queue.

## Translations

- **R14 [owner 12-19]** One main translation source, plus a list of enabled alternatives. A user can ask for another source than the one first used. Producing every source for every audio is wasteful. **The main one is Yusuf Ali [owner 12-31]:** "letes leave the Yusf ali as the default", said when Pickthall was proposed for the launch because the United States may still protect Yusuf Ali (`licences.md`). **His text is shown exactly as printed in 1938, with "God" and "Apostle" [owner 2027-01-01]:** its content is not changed.
- **R15 [owner, engine rules]** Only published, named, standard translations; never generated ones. Licence status per source: `engine1-fork/docs/LICENCES.md`.

## Input and output

- **R16 [owner 12-19, 12-21]** Input is an upload, audio or video. Normally the client app extracts the audio and sends only that. When a video arrives, we extract the audio ourselves. Other ways in (links) may be added later.
- **R17 [owner 12-19, 12-21]** Burning captions into the video is not part of this system. "Big no". "we are just providing the result just like a normal API"
- **R25 [owner 12-21]** Uploads and results are kept: "no plan to delete for now".
- **R29 [owner 12-22]** What a caller sends is stored: an audio file as it is; a video as it is **and** its sound as a separate file.
- **R26 [owner 12-21]** There is a longest accepted recording, a reasonable number for now, and it is configurable.

## Money and rights

- **R27 [owner 12-21]** No container is kept running on Modal, or started before there is a job: "we are just starting out and not much traffic yet so I don't want unnecessary credit to waste".
- **R30 [owner 12-22]** Before production, our own limit on GPU spending is **$10 a day**. Modal's monthly limit is the owner's to set on their account.
- **R42 [owner, passed on by the design session 2027-01-01]** The engine's tests run on Modal, on a GPU, not on this server, unless a test needs the CPU itself. Within the $10 a day of R30, with what it will cost said before each run and what it did cost after; and no container is kept running between runs (R27). How: `engine.md`, "Where the tests run". **No large test runs on a CPU, here or on Modal: they are wasteful** [owner, passed on the same day]. The goal is to check that the move of the engine is correct. So that is checked on a GPU, and on a CPU only a few chosen recordings are heard, where the CPU's own behaviour matters.
- **R28 [owner 12-21]** The texts we build on must be usable without a licence problem: "getting something we can use without issue shouldn't be difficult".

## The present phase [owner 12-23]

- **R31** No user features yet: "the backend should just contain plain standard endpoints" without user access control. The focus is "a solid foundation for the whole system flow", the processing flow and the infrastructure. Per-user fairness, quotas and per-product limits wait.
- **R32** This server is the main machine and the processing server for now.
- **R33** Object storage is Cloudflare R2. The credentials are in `~/.env.r2`, which the owner rotates from time to time: read them when needed, never copy them.
- **R34** Alerts: build what lies underneath; Telegram, Slack and the like are connected later.

## How it is built

- **R18 [owner 12-14]** The existing engine is an experiment's product. It is restructured into a proper package, and its inefficient flows may be fixed. "be careful and don't emulate poor design of the existing processing engine"
- **R19 [owner 12-21]** One monorepo for now; it can be split later.
- **R20 [owner 12-19, 12-21]** The orchestrator may be an extra system or our own, whatever fits best after research. Temporal is not suitable. Hatchet was chosen on 12-21.
- **R21 [owner 12-19]** Not yet: billing, Kubernetes, and the full monitoring / tracing setup. The design must leave room for them.
- **R22 [owner 12-19]** Any of Python, TypeScript, Go or Rust is possible; choose what suits the system.
- **R23 [owner 12-21]** Conclusions, designs, decisions, considerations and references are documented so that a new agent gets the full context and does not decide against what we want.
- **R24 [owner 12-21]** The design is not stiff. "it is meant to evolve and be updated": when something is not right, the agent reviews it, fixes it, or takes another approach.
- **R35 [owner 12-23]** The first milestone includes the backend's basic setup: it runs and answers a basic request. It has two health endpoints: a plain one, and one that checks that what the backend depends on, such as the database, is connected and reachable.
- **R36 [owner 12-23]** The backend being built now is the one the rest of the social media backend will be built on; it is split into separate services only when that becomes necessary. "the backend is what i plan to build the remaining social media backend on and only split when necessary"
- **R37 [owner 12-23]** Everything planned, the architecture and the design choices included, can change when an agent or a session has a justifiable reason. "i dont want our preplaning to affect the qulity and creativity of our system"
- **R38 [owner 12-23, 12-27]** Each part of the work is reviewed by a subagent before it is considered good to go: an isolated one, every time ("always use an isolated sub agent to review")
- **R39 [owner 12-24]** Before M1, the groundwork for traces and metrics is laid: the code is instrumented and exposes them. Where they are kept and viewed (dashboards, alert rules, error tracking) comes later (R21).
- **R40 [owner 12-26]** A page (Swagger) shows what the backend answers and lets one try it. **It reflects the backend as it is now: nothing that is only planned is on it.** "hope the swager dies not contain wiht is not inthe backend already and reflects the curecnt state of the backend". The owner reaches it, and the other pages of the local setup, from their laptop over their own Tailscale network.
- **R41 [owner 12-27]** The engine package's results may differ from engine1-fork's and still be correct: differences are judged, not forbidden ("the result can be both correct and not identical"). Heavy runs are strategic and selective, balancing stability against time: "the experiment has already done most of the heavy lifting so we need to be strategic and selective of what we run". They run on this server (R32).
- **R43 [owner, passed on by the design session 2027-01-01]** GitHub's machines are there for every session and for anything: the pipeline "should not be stiff; it should be usable to run anything we want to run, like builds and stuff, not forcing a particular stuff or particular test for all sessions". So nothing runs there by force on a push, and no merge waits for it. How: `code-structure.md`, "Running on GitHub".
