# homeflix — agent session protocol

Read this file before non-trivial work. Project knowledge lives in ordinary folders at the
repository root so people can browse it; `.bc-agent/` holds agent mechanics only.

## Where things go

Paths are relative to the repository root. Skills look a role up in this table instead of
assuming a path, so change a path here when the project keeps something elsewhere.

| Role | Path | Notes |
| --- | --- | --- |
| work-shelved | `work/1-shelved/` | decided work set aside by the owner, outside routine planning |
| work-drafts | `work/1-drafts/` | decided work that is not ready to start |
| work-ready | `work/1-ready/` | fully planned work an agent can start when its blockers are done |
| work-active | `work/2-active/` | work in progress; several items may be active |
| work-done | `work/3-done/` | finished work, always inside a `<year>-<month>/` folder such as `2026-03/` |
| work-dropped | `work/4-dropped/` | abandoned work and rejected requests, with the reason |
| ideas | `work/0-ideas.md` | undecided ideas and observations, one line each |
| work-index | `work/README.md` | generated table of open items; run `python3 .bc-agent/scripts/work_index.py` |
| decisions | `docs/decisions/` | one numbered decision record per file, named `adr-NNNN-<slug>.md` |
| research | `docs/research/` | one `<date>-<slug>/` folder per investigation |
| glossary | `CONTEXT.md` | canonical names for the project's domain concepts; the project's existing glossary, kept instead of `glossary.md` |
| requirements | `docs/PRD.md` | product-level spec, created on first need; a feature's requirements live in its work item |
| architecture | `ARCHITECTURE.md` | created on first need |
| project-skills | `.agents/skills/` | created on first need; one `local-<name>/` folder per skill, with a README naming shared copies and how to refresh them |
| project-agents | `.agents/agents/` | created on first need; one `local-<name>.md` file per agent, beside `.agents/skills/` |
| components | `docs/components/` | verified state of real systems, hosts, tools and services; per-domain pages (hardware, storage, media server, acquisition, networking, deployment); a new service page may start from `templates/service.md` |

When a skill names a default path for one of these roles (for example `docs/adr/`,
`.bc-agent/project/overview.md` or `.bc-agent/out-of-scope/`), use this table's path for that
role instead. Why: shared skills are written for several layouts, and this table is the
project's own answer.

## Work items

A work item is one feature or plan. Template: [templates/work-item.md](templates/work-item.md).

- **The folder is the status.** Move an item between stage folders with `git mv`, in the
  same commit as the work that changes its state. Why: the tree then always shows what is
  shelved, planned, active, done and dropped, with nothing else to keep in step.
- **Only the owner can set drafts aside.** On an explicit instruction to shelve one draft
  or a specified set, move only those unclaimed drafts to work-shelved (`work/1-shelved/`).
  Refuse every other source, including ready and active. Suggest, never infer from age,
  stage, blockers, deferral, waits or replanning. Shelved items still reserve their numbers
  and block dependants but are outside order, planning and drain, even on an empty queue.
  Listing, discussion and references change nothing. Restore only on an owner request to
  restore or plan that specific item: return it to drafts, then only for a plan request
  follow normal planning and review. Restore never clears a hold or authorizes a build.
  Why: a blocked or aging draft may still belong in the owner’s next planning batch.
- **Before each move to or from the shelf, stop without writes on any failed check:**
  - Run `grep -qF '1-shelved' .bc-agent/scripts/work_index.py`. Upgrade first if it fails.
  - To shelve, read `git show HEAD:.bc-agent/shelf-readers.md`, never the working copy or
    deployments. Require `Shelf readers verified: v3` (the post-move version, even on first
    use), a verification date and either an explicit inventory finding no readers or deployed
    reader versions with fixture evidence for each of legacy, populated and restored-history
    payloads. Missing, blank or mismatched is a stop. Why: a reader may reject the new state.
  - Refresh after offline work. Check the current checkout, not a cached index: verify one
    identity, expected path, unchanged scope, blockers and ownership. Reconcile stale order
    or partial moves against history first; report ambiguity, never merge or overwrite copies.
  - Require no `Held by:` line, planning worktree, live session on the item or outstanding
    `refs/heads/bc-drain-claims/item-<slug>` where remote claims apply (slug includes number).
    Only if sessions cannot be listed, substitute clean Git evidence for that check: no
    competing worktree, branch or activation commit. Even a parked draft can retain a claim
    through batch push. Never clear one. Stop on stale or uncertain ownership until the
    responsible driver confirms release and all checks pass again.
    Why: moving a claimed draft can leave another driver working from a stale copy.
- **Move the file or entire folder with its history**, preserving name, contents and holds.
  Fix live links. Remove only its own `work/order.md` entry on shelving; on return run
  `python3 .bc-agent/scripts/work_index.py --place`. Regenerate the index, run `--check`
  and publish move, links, order and index together.
  Why: shelving changes where the same item lives, not its identity or history.
- **No `Status:` line in an item.** Why: a written status can disagree with the folder.
- **Finished items go into `work/3-done/<year>-<month>/`** (for example `work/3-done/2026-03/`);
  create the month folder when it is missing, and never put an item directly in `3-done/`.
  Why: one rule from the first item on means the folder never needs reorganizing.
- **Dropped work and rejected requests go to `work/4-dropped/`**, with the reason under
  `## Outcome`. Why: a recorded "no, because" stops the same idea being re-argued.
  Asked to delete an item instead, move it anyway and write what you know, even if that is
  only "Dropped <date>; no reason given". Why: a deleted item frees its number for reuse, so
  older references to that number would point at a different item.
- **Names are `<number>-<slug>`**, with three or more digits (for example `012-search-ranking`
  and `1000-save-ranking`). Pad shorter numbers with leading zeroes. The next number is the
  highest number in any status folder, including the month folders under `3-done/` and
  `4-dropped/`, plus one. Why: a short number is easy to cite and survives a rename of the slug.
- **Only the main checkout creates numbered items.** Working in a git worktree, add a line
  to `work/0-ideas.md` instead. Why: two worktrees cannot see each other's numbers and
  would pick the same one.
- When a merge brings two items with the same number, use `git mv` to give the item that
  landed later the next free number, then fix its `work/order.md` entry and links to it.
  `work_index.py --check` rejects duplicate numbers across all open and closed folders.
- After any merge touching `work/`, even without conflicts, regenerate from the merged item tree
  with `python3 .bc-agent/scripts/work_index.py` and run it with `--check` before committing.
  If `work/README.md` conflicts inside the generated markers, take either side of that block and
  rerun the script instead of editing it by hand. Why: even a clean merge can leave the table stale.
- **A small item is one file; a large one is a folder** `<number>-<slug>/` holding `plan.md` (its
  `## Steps` are the slices) and `requirements.md`, plus any evidence worth keeping. The folder
  moves as a whole. Why: everything about a feature stays in one place through its whole
  life, and the steps already are the slice map, so separate slice files would drift.
- **Several items may be active at once.**
- **Every open item has a `Blocked by:` line.** It names the items that must finish first, or
  `nothing`. `python3 .bc-agent/scripts/work_index.py` checks the names, rejects self-blocks, cycles and dropped
  blockers, and writes the generated table in [work/README.md](../work/README.md): active items
  first, then ready ones, those unblocking the most work leading. Run it after changing an item.
  Why: the order is derived from what each item waits for, so it cannot drift from a hand-kept list.
- **The owner may rank open items in `work/order.md`**, a numbered list of item names, top
  first (`1. 012-search-ranking`), written by the owner's dashboard. Within each tier of the
  table, listed items come first, in list order, unless an item waits on another; run
  `python3 .bc-agent/scripts/work_index.py` after changing it. Why: the owner's priority beats
  the computed tiebreaks, but never what an item waits for.
- **An item may name its kind on a `Kind:` line** (security, bug, build, architecture,
  performance, tests, feature, docs, ...): what the item is, while `Source:` says who filed it.
  The owner's dashboard shows it. Why: placement in `work/order.md` follows the kind.
- **Never reorder `work/order.md`; place what you add.** When it exists, a new item whose kind is on the `Top kinds:` line below goes directly below the run of
  top-kind items at the top of the list (at the top when there is none; several new ones oldest
  first); any other new item goes directly above the first listed item that waits on it, or at
  the bottom. An item never goes above an item it waits on. No other line moves. Create the item
  file first, run `work_index.py --check` before touching `order.md`, and add the line exactly
  where it says. Why: once the line is listed, `--check` can no longer tell that a new item
  jumped ahead of one the owner placed.
  Before adding a `Blocked by:` line that names an item listed below this one, check with the
  owner. `work_index.py --check` fails while the file leaves out an open item or lists an item
  above one it waits on, and says where the item goes. Why: the owner sets this order on their
  dashboard; an unplaced item or a new blocker silently pushed the owner's items to the bottom.
- **A building block gets its own item.** When two items would wait on one step of a third,
  that step becomes its own item, and both name it. Why: an item can only wait on a whole item,
  and a shared building block buried in a large item hides what is ready.
- **Before creating an item, look for overlap.** Search the open items and `work/0-ideas.md`.
  Fold the work into an existing item rather than starting a parallel one, and delete the idea
  lines the new item absorbs. Why: duplicated items drift apart and split one decision across two places.
- **Every planned item is planned before it starts.** `bc-plan-to-pipeline` writes a
  `Planned: bc-plan-to-pipeline <date>` line under `Source:` once the item has its requirements
  and sliced `## Steps`. Before an item without that line moves from `1-planned/` to
  `2-active/`, by hand, on "carry on" or by a drain, run `bc-plan-to-pipeline` on it from a
  settled source, in the same reply: it fills the item in place and asks only what is still open.
  When the owner said they are away (or the run is a drain) and a question stays open, file it
  where the owner sees questions (this project's or this machine's instructions name the place),
  never in chat, leave the item in `1-planned/`, then move the next planned item to `2-active/`
  and start it in the same run. Planning an item is part of carrying on, not a reason to stop:
  never end a reply that only says an item needs planning, a question needs filing or an item
  needs starting; do that work first. `work_index.py --check` warns about each planned item
  without the line.
  Why: an item filed without planning starts with unstated requirements and no slices, and the
  work drifts from what the owner decided.
- **One item, one deliverable.** Split an item that holds several deliverables that could ship
  and be used separately. Why: a large item's later parts block nothing but still hide behind its first.
- **GitHub issues are optional.** When one exists, record its number on the item's `Issue:`
  line. Why: the folders are the source of truth; an issue is a pointer to them.
- **Undecided ideas and observations** are one line each in `work/0-ideas.md`. An idea
  becomes a numbered item in `work/1-planned/` once someone decides to do it.
- **Open questions live in work items.** An unanswered question that blocks a piece of work
  is a step in that work item. A standalone question that someone must investigate is a
  planned work item whose answer lands in `docs/research/`. One not worth an item yet is a
  line in `work/0-ideas.md`. Why: `work/` stays the single place that shows what is pending.

- **`Stage:` is a scheduling horizon, not a status.** Every open item has a `Stage:` line under
  `Done when:` naming one of the stages below. The folder stays the item's status; the stage
  only orders items in the generated index after owner order and what an item unblocks.

Stages: now, next, later, unscheduled

Top kinds: security, bug, build, architecture

## Keep it current

| When you… | Do this |
| --- | --- |
| Start non-trivial work | Read the items in `work/2-active/`, then pick context with [map.md](map.md). |
| Begin agreed work | Create the item from the template, or `git mv` it from `1-planned/` to `2-active/`, then run `python3 .bc-agent/scripts/work_index.py`. A planned item without a `Planned:` line is planned first (see Work items). |
| Finish a step | Check its box in the item, then run `python3 .bc-agent/scripts/work_index.py`. |
| Finish or drop an item | Fill `## Outcome`, then `git mv` it to its done month folder or to `4-dropped/`, then run `python3 .bc-agent/scripts/work_index.py`. |
| Make an architectural or hard-to-reverse choice | Add a numbered record under `docs/decisions/` from [templates/adr.md](templates/adr.md). |
| Investigate something at length | Write it up in a dated folder under `docs/research/`. |
| Check the state of a real system | Update its page under `docs/components/` from [templates/component.md](templates/component.md). |
| Record a finding | Write it under `docs/research/` from [templates/finding.md](templates/finding.md). |
| Sharpen domain vocabulary | Update `CONTEXT.md`. |
| Learn a recurring command | Add it to [references/commands.md](references/commands.md). |
| Learn a durable fact with no better home | Append one to three lines to [log.md](log.md). |
| Find a page that is wrong | Fix it in the same commit. Never leave a stale claim. |

## Discipline

- Do not invent facts. Mark anything unverified as unverified.
- Inspect `git status` first, stage only your own changes, and commit before finishing.
- Validation commands: [conventions/validation.md](conventions/validation.md). Git and
  publishing: [conventions/git-and-commit-policy.md](conventions/git-and-commit-policy.md).

## Project rules

Carried from the earlier wiki instructions; they still hold.

- **Keep it live.** Update the record in the same turn as the work, not later. A homelab fact
  you remember but do not write down (container versions, drive paths, port mappings, which
  service owns which subdomain, why one tool was chosen over another) is a fact the next agent
  re-derives wrong.
- **Search before reading.** Distill the task to 2–4 keywords and run
  `python3 "$AGENT_CONCEPTS/concepts/bc-wiki-maintain/body/wiki_search.py" --limit 15 "$PWD" <keywords>`;
  open the returned pages and verify the answer in their text. Empty output means reformulate
  once with different keywords. Re-verify anything load-bearing that looks stale (a container
  updated, a drive remounted, an IP changed).
- **Stand up or change a service:** update its page under `docs/components/` (image tag,
  ports, volumes, depends-on, healthcheck status) and log it.
- **Recurring paths and gotchas** go in [references/paths.md](references/paths.md) and
  [references/gotchas.md](references/gotchas.md).
- **Decision records** carry `Date:` and a `## Status` of
  `Proposed | Accepted | Superseded by ADR-XXXX | Rejected`. Reversing one: set the old record
  `Status: Superseded by ADR-XXXX`, link forward, and update dependent pages. The homeflix
  forks that deserve a record: host OS and container runtime, filesystem/RAID strategy, media
  server, acquisition stack shape, remote-access method, and the media naming scheme.
- **Long research** (hardware comparisons, media server choice, indexers) goes in
  `docs/research/`; summarize the durable conclusion into the relevant `docs/components/`
  page and record the choice as a decision. Scratch goes in `.bc-agent/scratch/`.
- **A step fails or is skipped:** say so in the work item and the log. The record reflects
  what happened, not what was hoped.
- **Blocked** (waiting on hardware, a download, a DNS change): record the blocker as a step
  in the work item.
- **No secrets** anywhere in the record: no passwords, API keys, tokens, indexer credentials
  or real `.env` values. Reference where a secret lives, not the secret. See
  [conventions/secrets.md](conventions/secrets.md).
- **No hardcoded absolute or home-directory paths.** The repository is public and must work on
  any host; every deployment path is an `.env` variable.
- **No operator-private detail:** no specific mount paths, disk-encryption status, backup roles,
  LAN addressing or household device inventory. Record the reference build and the reasoning,
  not one person's house.
- **Scope.** The record may hold homeflix architecture and design notes, verified
  hardware/OS/network facts, per-service config notes, decisions, recurring commands, paths and
  gotchas, and media-naming conventions. It must not hold personal (non-homeflix) wiki content,
  secrets, or long raw logs. Keep everything project-local; never push homeflix context into
  the personal wiki.
- **Two doors.** `docs/` (quickstart, first use, hardware, configuration) is for running
  homeflix; nothing in `.bc-agent/` is required reading to deploy.
- **Health check** (periodically, not every turn): broken links, work items in the wrong
  stage folder, decisions that should be superseded, component pages whose image tags or ports
  have drifted from what is running, orphan pages, contradictions. Fix what is safe; note the
  rest in `work/0-ideas.md`.
- **Git:** confirm with the maintainer before pushing.
