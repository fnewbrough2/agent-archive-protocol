# Workstream: <workstream-slug>

Authority: one-off scoped handoff from <env>/<agent> dated <YYYY-MM-DD>. This file is not a full memory merge. The receiving environment imports only the bullet facts under Final results and keeps authority over its own memory.

## Goal

<one paragraph naming the outcome the receiver should be able to act on>

## Decisions

YYYY-MM-DD - <decision>. Reason: <why this decision was taken>

## Final results

- <one fact, 420 characters or fewer, with exact values>
- <another fact, still one line>

## Workstream-only rules

- This handoff covers <workstream-slug> only.
- The receiver writes replies into its own outbox and does not edit the sender's outbox.
- Do not import facts from any other workstream while applying this file.

## Stale or superseded

- <subject key>: superseded <YYYY-MM-DD> (was <old value>; replaced by <new value>).
