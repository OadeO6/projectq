# projectq

The processing platform: it takes the audio of a possible Quran recitation and produces timed captions, for a caption app first and a social platform later.

## Language

### What goes in and comes out

**Audio**:
The sound of an upload, identified by its content. Two uploads with the same sound are one Audio.
_Avoid_: file, media, video (an upload may be a video; what we process is its Audio)

**Upload**:
One file a client sent. It leads to exactly one Audio.

**Recognition**:
What was recited in an Audio and when, as references to words of the Quran with times, caption cuts and doubts. It contains no text: neither Arabic nor translation.
_Avoid_: transcript, result, analysis

**Source**:
One published translation of the Quran, with a licence status.
_Avoid_: translation (ambiguous between the Source and the text on a caption)

**Main source / Enabled source**:
The Source rendered by default for a product / a Source its users may ask for.

**Rendering**:
A Recognition written out as captions in one or more Sources. It can always be made again from the Recognition.
_Avoid_: timeline, translated result

### How work moves

**Job**:
One request to process an Upload, from acceptance to completion. It may be satisfied by an existing Recognition.
_Avoid_: task, run (those are the orchestrator's words)

**Work**:
The one piece of processing for an Audio and a kind of output. Any number of Jobs wait on it.

**Dispatch**:
One sending of a step to the orchestrator, with a priority: the prepare of an Upload, a Work in a mode, or a Rendering. Each can be sent more than once, by a new Dispatch; one Dispatch is one run.

**Sender**:
The part of the Backend that gives Hatchet the Dispatches that are to be sent, and cancels runs that nobody wants any more. One copy of the Backend does it at a time, as for the next two.

**Reconciler**:
Looks after the runs that were started, and sends again what Hatchet lost.

**Checker**:
Looks for trouble every minute, and says so.

**Attempt**:
One try at a Dispatch, on one node. Only the first result for a Work, a prepare or a rendering is accepted.

**Mode**:
`cpu` or `gpu`, chosen by a Product module for each Job.
_Avoid_: tier (a tier belongs to the Product module; Processing never knows it)

**Backend**:
Our one Go program, made of Modules: Processing now, the social platform's Modules later (R36). Split into services only when needed.

**Module**:
A part of the Backend that owns its own tables and offers one service; other Modules reach it only through that service.

**Control plane**:
The Processing Module of the Backend: it owns Jobs, Recognitions and their history.

**Orchestrator**:
The system that moves tasks to nodes (Hatchet). It is not the record of anything.

**Node**:
Any place that runs Attempts, with a number of slots.

**Pull node**:
A machine of ours that connects out and takes work.

**Provider**:
A company that runs Attempts for us on request (Modal), reached through an **Adapter**.

**Slot**:
Room for one Attempt on a Node.

**Product module**:
A Module of the Backend that has users, tiers and notifications (the caption app's, later the social platform's). It chooses the Mode; Processing never sees users or tiers.
_Avoid_: product backend (until 2026-12-23 these were separate systems calling our API; since R36 they are Modules of the same Backend)
