# Files

Where every file lives, who may touch it, and what it costs. Read before writing code that stores or reads a file, and before changing provider. Prices were read on 2026-12-22; check them again before relying on them.

## What we keep

| Kind | Key | Written by | Read by | Kept | Public |
|---|---|---|---|---|---|
| Upload, as received (audio or video) | `uploads/{upload id}` | the caller, through a one-time address | the prepare step; again only when reprocessing | for good (R25); after 30 days in the cheaper class | no |
| Sound of a video | `sound/{upload id}` (its type is stored with it) | the prepare step: the video's audio track copied out unchanged, no re-encoding | reprocessing, and any product that wants the sound alone | for good, like the upload (R29) | no |
| Normalised sound | `work/{attempt id}.flac`; the Audio's row holds the key of the one in use | the prepare step | a node or provider, through a short-lived address | 1 day; it can be made again from the upload | no |
| Recognition | `recognitions/{recognition id}.json.gz` | the control plane, from what a node reports | the renderer | for good | no |
| Caption file | `captions/{recognition id}/{source}-{renderer version}.json` | the renderer | anyone, through the CDN | until replaced by a newer renderer version | yes |

- **A key is known when the address is signed**, which is before the prepare step has looked at the file. That is why the normalised sound is named by the Attempt, not by the Audio, and a video's sound has no ending.
- **The database holds keys, never addresses.** The provider and its domain are configuration, so moving provider never means rewriting rows.
- **Uploads are named by id, not by file name.** File names stay in the database.
- **Public addresses use the Recognition's id, never the sound's hash.** A hash in a public address would let anyone check whether a given recording has been uploaded.
- **Caption files never change.** They are served with `Cache-Control: public, max-age=31536000, immutable`, so the CDN keeps them and readers never ask us twice. S3 takes that header from whoever writes the file: it is part of the signed address, and the worker's order says to send it (`headers`).
- **A video is stored once.** A product can show it from our storage (through the CDN, with an address we sign), so the social platform need not keep a copy of its own. [proposed]
- An upload refused before any processing (not audio, too big, never finished) is not a user's recitation and is removed after 7 days. Our reading of R25; the owner may say otherwise.

## Provider: Cloudflare R2 [proposed; nothing created yet]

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

- **Callers and their apps** get one address per job to put one file: valid for an hour, for that key and content type only.
- **Workers and providers**, the prepare step and the renderer included, get addresses for exactly the files of the task they are doing. They hold no storage key at all. Only the control plane has one.
- **Deleting** needs an administrator's key. On top of that, R2 bucket locks refuse deletion and overwriting: `uploads/` for 30 days (mistakes), `recognitions/` without end. They can be lifted by the account owner when a deletion is really wanted (an account removed on request).

## Second copy [proposed]

Every night the Recognitions and a dump of both databases are copied to a second provider (B2). They are small: about 2 GB a year at the social platform's size. Uploads are not copied: R2 keeps several copies itself, and what remains is the risk of losing the account. That is accepted while they are cheap to replace (the client still has them); look again before the social platform launches.

## Checked

- **R2 refuses an upload that differs from its address** (tested 12-23): an address signed for 10 bytes of `audio/mp4` took exactly that (200) and refused 1 000 bytes (403) and another type (403).

## Not checked yet

- Reading time from R2 into a Modal container, in the GPU path. To measure when the account exists.
- Whether reads served from Cloudflare's cache are counted as R2 operations. The cost table assumes not.
- Browsers need a CORS rule on the bucket to upload directly.

Sources: [R2 pricing](https://developers.cloudflare.com/r2/pricing/), [R2 lifecycle rules](https://developers.cloudflare.com/r2/buckets/object-lifecycles), [R2 bucket locks](https://developers.cloudflare.com/r2/buckets/bucket-locks/), [R2 signed addresses](https://developers.cloudflare.com/r2/api/s3/presigned-urls/), [B2 pricing](https://www.backblaze.com/cloud-storage/pricing), [Hetzner object storage](https://www.hetzner.com/storage/object-storage/), [S3 pricing](https://aws.amazon.com/s3/pricing/).
