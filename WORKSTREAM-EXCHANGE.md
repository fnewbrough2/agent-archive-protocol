# Workstream exchange

Version 0.1. This document specifies a scoped memory handoff between environments that already share an archive root under [PROTOCOL.md](PROTOCOL.md).

A workstream exchange moves the facts of **one named workstream**. It is a one-off copy. It is not a full-memory merge, and it does not authorize the receiver to import anything outside that workstream.

## 1. One workstream at a time

The sender MUST name exactly one workstream in the file (a short slug such as `north-water` or `launch-checklist`). The receiver MUST import only that workstream's facts, and MUST finish or explicitly defer that intake before starting a different workstream file.

The sender MUST NOT place a second workstream's facts in the same file. The receiver MUST NOT merge two workstream files in one unattended pass.

## 2. File name

The memory file and its sidecar MUST be named:

```text
<workstream-slug>__<env>-<agent>__<YYYY-MM-DD>.md
<workstream-slug>__<env>-<agent>__<YYYY-MM-DD>.md.md5
```

- `workstream-slug` is lowercase letters, digits, and hyphens.
- `env` is the sending environment id (`ENV-A`, `STUDIO-A`).
- `agent` is the sending agent role (`editor`, `archivist`). The field `<env>-<agent>` therefore contains at least one hyphen.
- The date is the handoff date, ISO `YYYY-MM-DD`.

Example:

```text
north-water__STUDIO-A-editor__2026-04-02.md
north-water__STUDIO-A-editor__2026-04-02.md.md5
```

The file MUST be stored in two places with identical bytes:

1. Inside the verified package.
2. In the sender's outbox: `workstream-exchange/outbox-<ENV-ID>/`.

A later refresh MUST use a new date, or a new slug if the workstream itself changed. It MUST NOT overwrite the earlier file.

## 3. Required sections

The file is UTF-8 Markdown with these parts, in this order. Headings MUST use the titles below so a receiver can find them without guessing.

```markdown
# Workstream: <workstream-slug>

Authority: one-off scoped handoff from <env>/<agent> dated <YYYY-MM-DD>. This file is not a full memory merge. The receiving environment imports only the bullet facts under Final results and keeps authority over its own memory.

## Goal

<one short paragraph>

## Decisions

<date-ordered lines, each with a reason>

## Final results

- <importable fact>
- <importable fact>

## Workstream-only rules

- <rule that applies only while this workstream is in force>

## Stale or superseded

- <subject key>: superseded <YYYY-MM-DD> (was <old value>; replaced by <new value>)
```

**Authority note.** The header MUST include the word `Authority:` and MUST state that the file is a one-off scoped handoff, that it is not a full memory merge, and that the receiver keeps authority over its own memory.

**Goal.** One paragraph naming the outcome the receiver should be able to act on.

**Decisions.** One line per decision, oldest first, each with a reason. The line form is:

```text
YYYY-MM-DD - <decision>. Reason: <why>
```

Decision lines are context. They are not importable facts. They MUST NOT be written as bullets.

**Final results.** The only importable facts. Each fact MUST be a single bullet (`- `, `* `, or `+ `) on one line. The text after the marker is the fact. Exact values (filenames, counts, timecodes, identifiers) belong here.

**Workstream-only rules.** Bullets that constrain this workstream and no other. They travel with the file so the receiver can see them. They are linted like other bullets. They are not general memory.

**Stale or superseded.** Bullets naming facts that MUST NOT be treated as current. Each tombstone MUST start with the exact subject key of the fact it retires, then a colon:

```text
- <subject key>: superseded <YYYY-MM-DD> (was <old value>; replaced by <new value>)
```

The key is the same spelling that precedes `:` or ` is ` on the live fact. Tombstones are linted like other bullets. The receiver MUST NOT import a tombstone as a current fact. The receiver uses the subject key to retire a matching current fact.

## 4. Character budget

Both sides MUST keep every stored fact strictly under 500 characters (`len(fact) < 500`).

The sender MUST keep every bullet in the workstream file at or below **420** characters by default. The receiver appends a provenance tag of the form:

```text
 (imported from <env>/<agent>, <YYYY-MM-DD>)
```

The leading space is part of the tag. For `STUDIO-A/editor` on `2026-04-02` the tag is 44 characters:

```text
 (imported from STUDIO-A/editor, 2026-04-02)
```

420 characters of fact plus a tag of up to 79 characters stays at or below 499, which is still under the 500-character cap. A longer environment id or agent role needs a shorter fact. The receiver MUST refuse to save a fact when the fact plus the tag would reach 500 characters.

`scripts/pack_handoff.py` enforces this on every bullet in a file whose name matches section 2:

- length `<= 420` passes (the default budget; `--max-fact-chars` can set a budget from 1 to 499)
- length `> 420` and `< 500` fails the budget
- length `>= 500` fails the hard cap

Bullets inside a fenced code block are examples, not facts, and are not counted.

### memfix gate

When the sender already uses **memfix** to keep memory facts inside an export limit, pack SHOULD delegate to it:

```bash
python scripts/pack_handoff.py <package-dir> --write-md5 \
  --original-root <durable-root> \
  --lint-cmd "memfix lint"
```

The packer runs that command once per workstream file and appends the file path. A non-zero exit rejects the pack. Delegation replaces the built-in length check, so the command MUST enforce both the 420-character export budget and the hard cap of 499. memfix is not bundled in this repository.

## 5. Receiving intake

The receiver MUST perform these five steps in order for each workstream file. Stop on a failure. Do not import a later file to "finish" a failed one.

1. **Verify checksums.** Run the package verifier if the file arrived inside a package ([PROTOCOL.md](PROTOCOL.md) section 7). Require exit 0. Also compare the outbox file to its adjacent `.md5` when the sidecar is present. Byte-compare the outbox copy with the package copy. On any mismatch, stop and tell the owner.

2. **Lint.** Confirm the filename matches section 2, the required sections are present, and every bullet is `<= 420` and `< 500` characters (or run the same memfix command the sender used). On failure, stop. Do not truncate a fact to make it fit.

3. **Diff against existing memory.** Consider only bullets under `## Final results` as import candidates. Parse `## Stale or superseded` as retirements. Ignore decision lines. Strip one trailing provenance tag, ` (imported from <env>/<agent>, <YYYY-MM-DD>)`, before comparing. For each candidate, compare it with current memory for this workstream:
   - The **subject key** is the trimmed text before the leftmost delimiter in the fact. The delimiters are `:` and ` is ` (the word is with one space on each side). Comparison is case-insensitive.
     - When both `:` and ` is ` appear, the leftmost one wins. A colon that appears first keeps the words in front of it as the key, even when the rest of the bullet contains ` is `. The words ` is ` win when they appear first, even when a colon follows.
     - When neither delimiter appears, the subject key is the entire trimmed fact text. A tombstone with neither delimiter retires a fact only when the full text matches.
   - A tombstone MUST use the exact subject key of the fact it retires, followed by a colon, so a later ` is ` cannot swallow the key. The form is `<subject key>: superseded <YYYY-MM-DD> (was <old value>; replaced by <new value>)`. For example, `- Master file name: superseded 2026-04-09 (was STUDIO-A-north-water-picture-v7.mov; replaced by STUDIO-A-north-water-picture-v7-grade2.mov)` retires a fact whose key is `master file name`.
   - The same subject key and the same fact text (ignoring a trailing provenance tag) is a **duplicate**.
   - The same subject key and a different fact text is a **conflict**.
   - A subject key that is not in memory is **new**.

4. **Apply, with the provenance tag.**
   - Duplicate: skip. Leave the stored fact unchanged.
   - Conflict: keep the fact with the later calendar date. The incoming date is the date in the filename. The stored date is the date in its provenance tag, or the date the owner recorded when the fact was written locally. When the incoming fact wins, save it with the tag below and retire the older text. When the stored fact is newer, skip the incoming fact and count a conflict.
     When both dates are the same calendar day and the fact texts differ, break the tie by Unicode code-point order of the fact text with the provenance tag removed. Keep the text that sorts later. The comparison is case-sensitive, and applying the two facts in either order selects the same winner. A stored text that sorts later is skipped and counted as a conflict. An incoming text that sorts later is saved with the provenance tag, the stored text is retired, and the receiver counts a conflict.
   - New: save the fact plus this exact tag, where `<env>/<agent>` and the date come from the file name:

     ```text
     (imported from <env>/<agent>, <YYYY-MM-DD>)
     ```

     The tag includes one leading space. The saved string MUST stay under 500 characters.
   - Tombstone: if current memory has the same subject key, retire that fact. Do not insert the tombstone itself as a current fact.

5. **Report to the owner.** Tell the owner three counts before doing any other workstream: **added**, **skipped**, and **conflicts**. Include the workstream slug, the source `env/agent`, and the handoff date. When a conflict keeps one of two values, including a same-day tie-break, name the subject key in the report. Do not apply a second workstream file in the same quiet pass.

The receiver MAY ask the owner to confirm conflicts before saving. An unattended receiver MUST still follow step 4 (newer date wins) and MUST still produce the step 5 report.

## 6. Security floor

A workstream file, a package, a catalog row, and a log line MUST NOT contain:

- credentials, passwords, or session cookies
- tokens or API keys
- private keys or seed phrases
- private contact details (personal phone numbers, personal postal addresses, private email addresses)
- payment details (card numbers, bank account numbers, payment secrets)

This floor is independent of the character budget. A short secret is still forbidden. When a fact would be useless without a secret, leave the fact out and describe where an authorized operator can read it outside the archive.

Filenames and log summaries MUST stay inside the same floor. Environment ids and agent roles in this protocol are role names (`editor`, `archivist`), not account names from a workstation.
