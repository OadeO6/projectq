# Files

Where every file lives, who may touch it, and what it costs. Read before writing code that stores or reads a file, and before changing provider. Prices were read on 2026-12-22; check them again before relying on them.

## What we keep

| Kind | Key | Written by | Read by | Kept | Public |
|---|---|---|---|---|---|
| Upload, as received (audio or video) | `uploads/{upload id}` | the caller, through an address for that file alone | the prepare step; again only when reprocessing | for good (R25); after 30 days in the cheaper class | no |
| Sound of a video | `sound/{upload id}` (its type is stored with it) | the prepare step: the video's audio track copied out unchanged, no re-encoding | reprocessing, and any product that wants the sound alone | for good, like the upload (R29) | no |
| Normalised sound | `work/{attempt id}.flac`; the Audio's row holds the key of the one in use | the prepare step | a node or provider, through a short-lived address | 7 days; it can be made again from the upload | no |
| Recognition | `recognitions/{recognition id}.json.gz` | the control plane, from what a node reports | the renderer | for good | no |
| Caption file | `captions/{recognition id}/{source}-{renderer version}.json` | the renderer | anyone, through the CDN; until there is one, whoever has the signed address a job gives | until replaced by a newer renderer version | yes, behind the CDN |

- **A key is known when the address is signed**, which is before the prepare step has looked at the file. That is why the normalised sound is named by the Attempt, not by the Audio, and a video's sound has no ending.
- **The database holds keys, never addresses.** The provider and its domain are configuration, so moving provider never means rewriting rows.
- **The normalised sound is kept for 7 days** (decided 2026-12-28; it was one). Work that waits longer for a node is handed a sound that is gone, and its job fails. At 1 000 uploads a day the copies of a week cost about $0.20 a month, at the social platform's 100 000 about $13: shorten it then, when nodes are never away for days. New Work relies on a copy for 6 days, so it can wait for a day at least (`SoundDays` in `jobs/create.go`, from which both follow).
- **The bucket's rules are code**: `server bucket` sets them (`processing.StorageRules`), so that another bucket gets the same ones. It replaces all lifecycle rules of the bucket, and needs credentials that may.
- **Uploads are named by id, not by file name.** File names stay in the database.
- **Public addresses use the Recognition's id, never the sound's hash.** A hash in a public address would let anyone check whether a given recording has been uploaded.
- **Caption files never change.** They are served with `Cache-Control: public, max-age=31536000, immutable`, so the CDN keeps them and readers never ask us twice. S3 takes that header from whoever writes the file: it is part of the signed address, and the worker's order says to send it (`headers`).
- **A video is stored once.** A product can show it from our storage (through the CDN, with an address we sign), so the social platform need not keep a copy of its own. [proposed]
- An upload refused before any processing (not audio, never finished) is not a user's recitation and may be removed after 7 days [not built: `../plans/later.md`]. Our reading of R25; the owner may say otherwise.

## Provider: Cloudflare R2 [built: `backend/internal/store`; the bucket `projectq-dev`]

One provider, reached only through the S3 API, so that another one is a configuration change.

| | R2 | Backblaze B2 | Hetzner | Amazon S3 |
|---|---|---|---|---|
| Storage per TB a month | $18.50 (new accounts from 2027), $10 infrequent class | $6.95 | about €6.50 | $23 |
| Downloads | free | free up to 3× what is stored | about €1 per TB beyond 1 TB | $0.09 per GB |
| CDN in front | its own, same account | through Cloudflare | none | CloudFront, paid separately |

R2 wins on what grows fastest for us: caption files read by viewers worldwide (R2), and uploads coming from everywhere. Old uploads move to its cheaper class after 30 days by a lifecycle rule.

What it costs after a year of growth:

| | Stored | A month |
|---|---|---|
| Caption app: 1 000 uploads a day, 1.5 minutes each | 0.4 TB | about $4, nearly all inside the free tier |
| Social platform: 100 000 a day, 1 minute, 10 million caption views a day | 27 TB | about $370; $410 if the CDN catches only half the reads |
| The same with every upload a video, which we keep with its sound (R29) | about 350 TB | about $3 800 |

Storage then grows by about $25 a month every month. The point at which a second, cheaper provider for old uploads pays for its extra complexity: around 50 TB, which saves about a third of the storage bill. B2 would hold the same 27 TB for $188.

## Who may do what

- **Callers and their apps** get one address per job to put one file: valid for an hour from the job's creation, for that key, size and content type only. It may be used twice within the hour: a client whose answer was lost sends the file again and is not refused. Allowing one write only (`If-None-Match`) was left out for that.
- **An upload is read as the content we were told of, and no other.** Its ETag is noted when it has arrived, and is signed into the address the prepare step reads it at (`If-Match`): a file that was replaced since is refused by storage (412), and its job fails. Otherwise a job that names an Audio months later, and is prepared again from the upload, could show the captions of another recording (R4; found in the review of 2026-12-28).
- **Whoever reads captions** gets a signed address that works for a day, made anew each time a job is read. With `STORAGE_PUBLIC` set to the CDN's address they get that one, which never changes. A CDN's domain opens a whole bucket, so the caption files need a bucket of their own by then, or a rule that opens `captions/` only.
- **Workers and providers**, the prepare step and the renderer included, get addresses for exactly the files of the task they are doing, for 30 minutes; a worker asks for new ones by itself. They hold no storage key at all. Only the control plane has one.
- **Rotating the credentials** (R33) ends every address that was signed with the old ones, at once. Whoever holds one gets a new one by asking again: the job, or `start`.
- **Deleting** needs an administrator's key: no code of ours deletes a file. On top of that, R2 bucket locks [not set yet] refuse deletion and overwriting: `uploads/` for 30 days (mistakes), `recognitions/` without end. They can be lifted by the account owner when a deletion is really wanted (an account removed on request).

## Second copy [proposed]

Every night the Recognitions and a dump of both databases are copied to a second provider (B2). They are small: about 2 GB a year at the social platform's size. Uploads are not copied: R2 keeps several copies itself, and what remains is the risk of losing the account. That is accepted while they are cheap to replace (the client still has them); look again before the social platform launches.

## Checked

**Asked of R2 itself, on 2026-12-28**, and again whenever somebody runs `go test ./internal/store -run TestR2 -r2` in `backend/` (a few requests to `projectq-dev`):
- An address signed for 10 bytes of `audio/mp4` takes exactly that, also a second time. It refuses one byte more or less, another type, no type, and reading (403 each).
- A type that was not signed may be sent all the same, and is stored: that is how a video's sound gets its own.
- A `Cache-Control` that was signed must be sent, and the file is then served with it.
- An address stops working when its time is over, and works for no other key.
- An address that was signed with `If-Match` gives that content only: 412 once the file was replaced, 200 when the same file was sent twice, 403 when the header is left out.
- The AWS SDK must be told to leave its checksum out (`RequestChecksumCalculation`): by default it signs one of the empty body into every address for writing.

## Not checked yet

- Reading time from R2 into a Modal container, in the GPU path. To measure when the account exists.
- Whether reads served from Cloudflare's cache are counted as R2 operations. The cost table assumes not.
- Browsers need a CORS rule on the bucket to upload directly.
- Whether a file keeps its ETag when R2 moves it to the cheaper class after 30 days. We expect so, because the content stays, and Cloudflare's pages do not say. If it changed, no upload older than that could be prepared again (412): `../plans/later.md` says by when to look.

Sources: [R2 pricing](https://developers.cloudflare.com/r2/pricing/), [R2 lifecycle rules](https://developers.cloudflare.com/r2/buckets/object-lifecycles), [R2 bucket locks](https://developers.cloudflare.com/r2/buckets/bucket-locks/), [R2 signed addresses](https://developers.cloudflare.com/r2/api/s3/presigned-urls/), [B2 pricing](https://www.backblaze.com/cloud-storage/pricing), [Hetzner object storage](https://www.hetzner.com/storage/object-storage/), [S3 pricing](https://aws.amazon.com/s3/pricing/).
