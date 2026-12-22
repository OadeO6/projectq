---
status: proposed
date: 2026-12-22
serves: R2, R25
---
# Files on Cloudflare R2, through the S3 API only

What will cost most is keeping every upload (R25) and serving caption files to viewers in many countries (R2). R2 has no download charges, has its CDN in the same account, and has a cheaper class that old uploads move to by themselves. One provider while we are small; all code speaks the S3 API and the database holds keys, not addresses, so another provider is a configuration change (`../storage.md`).

## Considered options
- **Amazon S3.** About twice the storage price, and every download is charged.
- **Backblaze B2 or Hetzner alone.** Cheaper to store, but no CDN of their own and slower to reach from far away. B2 stays the candidate for old uploads past about 50 TB.
- **Two providers from the start.** Saves nothing worth the complexity at the caption app's size: about $4 a month in total.
