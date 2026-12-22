---
status: accepted
date: 2026-12-22
decided-by: reasoning; the costs that support it are in ../storage.md
serves: R2
---
# Viewers read static files, never this system

On the social platform every viewer of every video needs captions: millions of reads, worldwide, against one processing per upload. Renderings are therefore immutable files in object storage behind a CDN, named by Recognition, Source, options and renderer version. A feed carries the address of the file for the viewer's language. Only the first request for a language nobody asked for yet reaches the renderer.

What a caller does with a file is its own affair (R17); this record is only about how we hand it over.

The alternative, an API that builds captions per request, would put all viewer traffic on the processing system. The MVP does not need the CDN, but it does need results to be *files with stable names* from the first day; that is the part that is costly to add later.
