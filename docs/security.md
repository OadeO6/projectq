# Keys, limits, and files from strangers

> **For now (R31, owner 12-23):** one API key shared by all callers, and no per-user or per-product features. What concerns users and products below is the later design; what concerns nodes, money (the GPU ceiling, R30) and files from strangers applies now.

Who may do what, how much anyone may spend, and how we read files we did not make. Read before adding a key, a permission, a limit, or anything that opens an uploaded file. **[proposed]** unless marked.

## Who proves what

| Who | Proves itself with | May |
|---|---|---|
| A product's backend | an API key: several per product so one can be replaced while the other works | create and read its own jobs and events; `gpu` and `force` only if its key allows them |
| That product's app (phone, browser) | the two addresses of one job: putting its file (1 hour), following it (read-only) | exactly that, for that job |
| A viewer | nothing | read caption files through the CDN |
| A CPU node | a Hatchet token with the `worker` capability only, and a node token for the control plane; one pair per node | take tasks; report on the attempts it holds; read sound through addresses it is given. Its Hatchet token can do more than that: see below |
| Prepare step, renderer, GPU adapter | the same; the Modal token only in the adapter. No storage keys: each task comes with addresses for its files | their own work |
| The owner and their team | accounts on Hatchet's dashboard and our admin pages, reachable only over the private network, with two-factor login | everything. Deleting files needs a separate administrator key, and bucket locks still apply |

- **Now [built]: two lists of keys**, `KEYS_CALLERS_FILE` for the API and `KEYS_NODES_FILE` for the workers: a line for each key, a name and the key's SHA-256 (`backend/internal/keys`). The name is the product, or the node; a name may have several keys while one is replaced; the file is read at every request, so a line taken out counts at once. **Replace the file by a whole new one (`mv`), and never edit it in place:** a worker whose line is missing hears that it is unknown. It keeps a finished result for ten minutes: Hatchet sees a worker that is well, so nobody else gets that work before this one gives it up. After a minute it takes no new work, and it ends once what it has is delivered or given up, to be started again: a worker takes work only once its key is known. What it was handed in that minute it gives back a little later, as a try that failed (three of them fail the job), so that it is not handed to the same worker again. **So when a key is taken away on purpose, from a node that is no longer trusted, the work it had is done elsewhere, but late:** listening that has begun goes on to its end, its result is held for ten minutes, and only then is it given to another node, as the next of its three tries. A new key: `openssl rand -hex 32`, and its line with `printf %s "$KEY" | sha256sum`. A job, its events and its cancelling belong to the product that made it: to another it does not exist. A node speaks for itself only: it starts in its own name, and another node's Attempt is unknown to it.
- **API keys** [later] look like `pq_live_` followed by 32 random characters. We store only their SHA-256 and show the key once. The prefix identifies it in logs; the last time each was used is recorded; revoking takes effect at once.
- **Events to a product** carry an HMAC-SHA256 signature over the time and the body. Older than 5 minutes is refused. Two secrets can be active while one is being replaced.
- **Hatchet tokens can be limited, but `worker` is wide** (read in Hatchet's source, v0.124.6, `internal/permissions/tokens.yaml`, and tried against it; `tests/test_hatchet.py`). A node's token **can** start runs, read every run and its input, and change or delete workflows. It **cannot** cancel or replay. This file said until 2026-12-24 that it could do none of these; that was wrong. What follows from it:
  - Hatchet's inputs hold ids only, never an address, a text or a secret (`system-design.md`, "Tasks and reports").
  - A run is not proof that we asked for it: a worker acts only on the order the control plane gives it for a Dispatch it knows. A made-up run gets `unwanted`.
  - A stolen node token can still disturb the flow: junk runs, a deleted workflow. The reconciler repairs what is lost; the remedy is to revoke the token.
- **The control plane's Hatchet token** holds `runs:trigger`, `runs:read` and `runs:manage` (cancel and replay; there is no `runs:cancel`). It cannot act as a worker or change workflows (tried).
- **Secrets on servers** live in files only root can read, loaded by Compose. Never in the repository unencrypted. The Modal token exists only on the main server.

## Limits

Set per product by the owner and changed without a release:

| Limit | When reached |
|---|---|
| Requests a minute | refused with `429` and when to try again |
| Jobs waiting at once | refused the same way |
| Minutes of audio a day, per mode | refused with `limit_reached` |
| GPU spending a day, in dollars | the job runs on CPU if it allows the other mode, otherwise `gpu_budget_reached` |

The backend itself enforces them. A limit that only Caddy knew would not hold on the private network, where the internal side answers `/v1/` too (`api.md`, "Reading and trying it").

Besides these, for everyone together:

- **A ceiling on GPU spending a day** (R27): **$10 before production** (R30). Modal's bill arrives hours late, so we count ourselves: the seconds each container lived, times the price. At 80 % the owner is told; at 100 % no new GPU work starts. The number of calls running at once is capped as well (tested, record 0006).
- **Fairness between a product's users** (tested, `system-design.md`). A quota per user is the product's business (R8): it knows its tiers, we do not.
- **Files:** a size limit per kind, the longest recording (R26), the formats below.

**Two walls, because each covers the other's weakness:**

| | Ours | Modal's own ([budgets](https://modal.com/docs/guide/budgets)) |
|---|---|---|
| Counted | per day, per product, as jobs run | per month, the whole account |
| When reached | jobs that allow it go to CPU; the others are refused with a code; the owner was warned at 80 % | Modal stops everything that would cost more: GPU jobs fail |
| Depends on | our code working | nothing of ours |
| Set by | the owner, in our configuration | the owner, on Modal's Usage & Billing page |

The adapter treats "Modal refused for its budget" like any provider outage: the job goes to CPU if allowed, and the owner is told.

One GPU job alone costs about one or two cents: the container lives 25–30 s for a short recording (start, work, idle wait, shutdown) at $1.42 an hour. $5 a day therefore covers roughly 250–400 GPU jobs.

## Reading files from strangers

Uploads are hostile until proven otherwise. A media tool reads many formats, and some of them can point at other files.

**Tested 12-22** with three disguised uploads (an HLS playlist and an `ffconcat` list pointing at a local web address and at a local file), run through engine1-fork's audio extraction:
- Nothing reached the web server, in any variant.
- **A playlist named `.m3u8` and pointing at a local file was accepted: its sound was taken from that other file.** On a server holding other users' uploads, that is a leak. Named `.mp4`, or with no extension at all, it was refused.
- **A DASH list (`<MPD`) is followed whatever the file is called**, with no extension too, to any file on the machine (tested 12-27, ffmpeg 6.1.1): the name protects against HLS only.
- With the formats limited to a list (MP4 family, Matroska/WebM, MP3, Ogg, WAV, FLAC, AAC) and only the `file` protocol allowed, the playlist was refused and a real video still read.

The rules, all of them, because no single one is enough:
1. **Allowed formats and protocols are listed** on every `ffprobe` and `ffmpeg` call; anything else is refused. Never trust a file's name. **[built]** Only one module starts these tools, and it cannot open an upload without the list (`packages/engine/src/projectq_engine/preparing/tools.py`).
2. **The prepare step runs in its own container** with no network, a read-only system, a user without privileges, only that one file visible, and limits on CPU, memory and time. **Not kept yet:** today it is a process of its own (`workers/src/projectq_workers/preparing.py`) that is not told where anything of ours is, with limits on its time, its memory and what it may write. But it runs as the worker's user, who can also read the worker's two tokens. It must be kept before a stranger can send us a file, so before the API is open to anybody (M4, `plans/README.md`).
3. **Decoding stops at the longest accepted length** (R26), whatever the file claims about itself. A small file can unpack into hours of sound. **[built]** The length a file declares is not used to refuse it either: of many files it is a guess, and 40 s were taken for 156 (tested). Of a clip that was cut out without encoding, the tools also read the sound before the cut, which the file still holds, however long: only the caller's limit on time ends that.
4. **`ffmpeg` is pinned to one version** and updated deliberately: security fixes matter, and a different version can change the decoded samples, hence the hash (record 0008).

## Still open

- What we store includes videos (R29), so we host whatever callers send. Taking down unlawful content on request needs a procedure; the bucket locks allow it for the account owner.
- Users' voices are personal data under the laws of their countries. A lawyer should look at this with `licences.md` before launch, and deleting on request will be needed (`storage.md`).
