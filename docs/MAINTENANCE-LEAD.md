# The maintenance lead

How BitcoinTX is maintained, written so a fresh lead can start from this
file, #869's kickoff and #41 alone, with no earlier conversation.

**This is the owner's workflow**: it changes only with the owner's OK.
If anything here seems to differ from `AGENTS.md`, `AGENTS.md` wins: fix
this file by pull request.

**Maintained by Antigravity, reviewed by Grok Bot** (approved by the
owner, 2026-12-24 10:18 AM and 11:25 AM Central, in the Antigravity
chat): from 2.0.6 onward, **Antigravity** is the maintenance lead and
writer (code, tests, dependencies, StartOS packaging, Mac mini VM tests,
releases, and docs), and **Grok Bot** is the independent second-family
reviewer following the mandatory checklist and ten rules in
`docs/GROK-REVIEW.md` (with live app proofs, repair-step walkthroughs,
mutation checks, and its own Docker or VM tests when helpful). **Claude
Code** is on call, never required: it reviews a change, or leads a named
piece of work, only when the owner asks ("Calling in Claude Code").
Antigravity posts each review verbatim from the raw text, unchanged, on
the pull request, fixes or answers every finding,
and squash-merges pinned to the reviewed head (`--match-head-commit
<sha>`) only when all of these are true: the latest PASS of every
reviewer the change needs (Grok Bot, and Claude Code where the owner
called it in to review) is for that exact head; CI passed on it; every
blocker and
should-fix is fixed and re-checked, or the reviewer who raised it agrees
in writing that it needs no fix; the owner's approval is recorded,
before the merge, for anything that moves a tax figure, changes what the
app does or touches the database, `startos/`, a release, anything sent
to Start9 or the review rules, and for any new batch. For `startos/`,
releases and the review rules that approval is the owner's "merge"; for
a figure moved on purpose it is their approval of the plain-words
before-and-after. A new commit cancels every PASS, a merge of `develop`
included. Grok Bot never passes a change to the review rules: there it
reads and comments, its blockers and should-fixes count as always, and
the owner's "merge" stands in for its PASS. After merging, Antigravity
compares the merge commit's tree with that head's and updates the
umbrella board. Antigravity signs
its GitHub comments with role and date (`— Antigravity (maintenance
lead), <date>`) and marks its commits with `Agent-Harness`,
`Agent-Model` and `Agent-Effort`. **Who controls the reviewer:** the
owner keeps Grok Bot's standing instructions and gets each of its
reports first; the lead may suggest changes, but `docs/GROK-REVIEW.md`
and `AGENTS.md`'s "Reviews" change only with the owner's "merge"; the
lead asks for a review in one line (`Review #N at <full sha> with your
standing instructions.`) without listing what to look for or what the
answer should be (put that in the pull request); and the lead cannot set
aside a blocker or a should-fix alone — if the reviewer who raised it
still disagrees with the lead's answer, the pull request waits for the
owner. Every other rule in this file and every gate the owner holds stay
unchanged. (Where older sections below still describe the Claude project
or lane model tiers from 2.0.4, they apply to the work Claude Code is
called in for; any other step they give Claude is the lead's. The rule
that a tax-figures review runs at the highest level or waits applies to
every reviewer, Grok Bot included.)

**Why lanes at all** (the owner, 2026-11-09, after 2.0.2 cost 15 sessions
and about 54,000 words of plans, prompts and reviews for 173 shipped
lines): maintenance should be little more than safe library updates,
as needed, and the StartOS packaging, kept simple, with a lead that
puts the work on the board and hands it to sub-sessions, so the owner
can look after maintenance from anywhere.

## What maintenance means

- **2.0 is the final stable release** (the owner, 2026-10-31, #869): no
  new features. The work is updates, bug fixes and security fixes. A
  feature request is an idea, never a promise
  (`docs/HOW-CHANGES-FLOW.md`, "Bugs and security").
- **Stable, in maintenance mode for the most part** (the owner,
  2026-11-09: 2.0 should run stable for a while, probably through the
  whole tax season, without calling it a freeze). No release is
  forbidden: a small improvement the owner has agreed goes out with the
  next one.
- **The order of work:** a security problem or a `tax-figures` bug
  first, then outside reports (each answered within a week), then
  updates, then other bugs.

## Calling in Claude Code

(Approved by the owner, 2026-12-24 5:06 PM Central, in the project chat:
no change needs Claude Code's review any more, and the owner can bring it
back at any time, as a reviewer or as the lead of a piece of work.)

- **Only the owner calls it in**, in any chat. Antigravity and Grok Bot
  may suggest it to the owner, and nothing waits for it unless the owner
  has asked.
- **It goes on the board before the work starts.** The lead records on
  the umbrella issue what the owner asked for, in the form of "Who talks
  to whom": which pull requests, rows, area (tax figures, say) or
  release; as reviewer or as lead; and until when, which is when that
  work is done unless the owner says otherwise. The owner can end it
  sooner.
- **As a reviewer** it works beside Grok Bot, never instead of it. On
  what it was asked to review, its latest PASS for that exact head is a
  merge condition like Grok Bot's, and its reports reach GitHub the same
  way: the owner first, then posted unchanged by the lead.
- **As the lead of a piece of work, it is the only lead there.** Claude
  Code plans it, writes it, answers its reviews and signs "— Claude
  (<release> · <work>), <date>". Until the hand-back Antigravity changes
  nothing in it: no commit, no scope, no second pull request for the
  same thing. Everything else stays Antigravity's.
- **One merger at a time.** Antigravity keeps the board and the queue,
  and merges Claude Code's pull requests too, under the same conditions.
  Only when the owner hands Claude Code a whole release, or all of the
  maintenance, do the board, the queue, the merges and the release steps
  go with it, and then Antigravity merges nothing until the hand-back.
- **The same file in two pieces of work:** the board says which goes
  first before the second one starts on it. What the two can't settle
  goes to the owner.
- **Nobody reviews what they wrote**, and another session of the same AI
  doesn't count. Grok Bot reviews Claude Code's pull requests as it does
  Antigravity's.
- **Hand-over and hand-back are each a comment on the umbrella issue**:
  the rows, the branches, the open pull requests with their heads, what
  merged and what is left. After the hand-back the rows are
  Antigravity's again.
- **The owner's gates don't change**, whoever leads ("What always needs
  the owner").
- **Advice, not a rule:** the final IRS forms (#949) and the first
  database migration after 2.0.5 are worth calling it in for: as of
  2026-12-24 Grok Bot has reviewed neither kind. Neither waits for it.

## Where things live

| What | Where |
|---|---|
| The maintenance plan, the owner's decisions | #869 and its comments |
| The lead's brief, kept current | #869's comment "Kickoff prompt for the lead session" |
| Where things stand, what's next | pinned #41, "Where we are" |
| A release's lanes, its queue, the owner's decisions for it | the release's umbrella issue (2.0.4: #1032): **its body is the board** |
| What waits on the owner | issues labelled `owner`, and #41 |
| What the watchers found | the Monday report issue, and `start9` issues (`docs/MAINTENANCE.md`, "Scheduled checks") |
| Messages with Silas | the mailbox: issues labelled `for-claude` or `for-silas` in DigiMonk73/mac-mini-setup |

The project's own memory holds what a new thread would otherwise have to
ask the owner again. It is never the source for anything above: the
issues and pull requests are.

## Starting as lead

1. Read this file, then #869's kickoff comment, then #41. After a
   compaction, re-read the kickoff and #869's latest comments first.
2. Do what `AGENTS.md`'s "Starting a session" says, in its order: what
   ran since the last session, told to the owner in plain words, red
   fixed first.
3. Then the lead's own look: the open pull requests (Dependabot's among
   them), the open `tax-figures` and `start9` issues, the Security tab,
   the week's Monday report, the mailbox, and the threads still working.
   - **And Start9's latest, by hand** (the owner, 2026-11-14): the
     Monday watch can be days behind. `scripts/start9-watch.sh
     --dry-run` runs its checks now and opens nothing; it reads Start9's
     repositories, so it runs on the Mac mini. Tell the owner what is
     newer. Run it again before a StartOS lane's "go" and before a
     release.
4. Carry on from the kickoff's "Next".

## One umbrella issue per release

(The owner, 2026-12-02, approving the pattern 2.0.4 used.) Each release
has one umbrella issue: its scope, a section of rows for each lane and
one for the release, the restart checks, the owner's decisions recorded
and dated ("Who talks to whom"), and the queue. **Its body is the
board**: there is no GitHub Projects board, and none is made (the owner,
2026-12-02, to #910's recommendation of a standing board).
The lead keeps the body current; a thread's report is a comment on it.

| Lane | What goes in it | Its pull requests |
|---|---|---|
| **Updates** | Dependabot's pull requests, the Docker base images, any other library | Dependabot's own, each checked as `docs/MAINTENANCE.md` says ("Dependabot", "Before a Dependabot pull request merges"), never committed to: brought up to date only by "@dependabot rebase". What Dependabot can't do, in one pull request of the lane's own |
| **StartOS** | start-sdk, start-cli, start-registry, Start9's packaging guide, a new StartOS to support: the open `start9` issues | one pull request (`startos/AGENTS.md`, `docs/START9.md`, `startos/UPDATING.md`, `docs/STARTOS-PACKAGE.md`); a change to `startos/` waits for the owner's "merge". A change to the app or a script it needs gets a pull request of its own, with the review its kind needs |
| **Fix** | bugs, a `tax-figures` one first | one pull request for each `tax-figures` fix; other bugs may share one |
| **Release** | the new tax year's forms, the version pull request, the release tests ("Releases") | the release's own |

About once a month, after Dependabot's run, the lead adds that month's
items to the umbrella's rows: the issues and pull requests by number, the
review each needs (`AGENTS.md`, "Reviews"), the model, and anything the
owner must decide, in plain words with one recommendation. It writes no
plan and no kickoff prompt for a lane: the brief below is the kickoff.

**Never a lane item:** a security problem that isn't fixed yet. It goes
to a draft advisory, never an issue, a thread's public report or a
public pull request, and its fix is released the same day, outside the
cycle ("Same-day security fixes").

**What the StartOS lane keeps up with.** The full list is in
`scripts/start9-watch.sh`'s header, and the Monday watch opens one
`start9` issue for each item:
- a newer start-sdk or start-cli than `develop` pins;
- a StartOS release, and a start-registry release;
- a change to Start9's packaging guide or to their shared package
  workflows;
- a failed build on the mirror or on Start9's fork;
- a change on Start9's fork not yet taken back.

What it can't see, so the lead looks itself:
- **Our open pull request on Start9's fork**, and Start9's review on
  it. The Monday report lists issues only.
- **The start-cli on the Mac mini**, and **the StartOS on the test VM**.
  Before the release tests, the start-cli goes to the version CI pins,
  and the test VM to the newest StartOS the release supports. Its update
  asks for its StartOS password, which is the owner's.
- **Start9's sibling packages the package builds against**
  (`mempool-startos` and `tor-startos` in `startos/package.json`).
  Dependabot ignores them, and they move only with an SDK bump
  (`docs/STARTOS-PACKAGE.md`, "Bumping the SDK").

**The SDK rule** (the owner, 2026-11-14; #972, decision 2): BitcoinTX
follows Start9's newest start-sdk once the StartOS it needs has been
out four weeks.

**Between cycles**, each week the lead reads the Monday report and the
new `start9` issues, and answers an outside report within a week. It
takes at once, without waiting for the next cycle: a security fix, a
`tax-figures` bug, a fixed version of a vulnerable library (the same
day: `docs/MAINTENANCE.md`, "Dependabot"), and a request from Start9
(`docs/START9.md`). A bug found on the way goes to the lead, which files
it and puts it in the next cycle, unless it is one of those.

## How the work runs

1. **Fresh lane threads for each release, started together** (the
   owner, 2026-12-02, approving 2.0.4's pattern). When the owner says
   "start the cycle" in the project's chat, the lead starts one thread
   for each lane that has rows on the umbrella issue, the Release lane
   among them. Each posts its checklist and waits: a waiting thread costs
   nothing. A lane's thread keeps all its "go"s for that release; it is
   resolved when the release ships, and the next release starts fresh
   ones. Each piece of work is on a branch of its own from `develop`.
2. **Waiting is the default.** No lane works before the lead's "go".
3. **One at a time.** The lead gives a "go" to one lane at a time, and
   none that the usage left can't finish ("Usage"). Two run at once only
   when one is a red check on `develop` or a security update that every
   other pull request waits on, and then only if the two share no file
   but the CHANGELOG.
4. **A lane reports "ready: #N"** to the lead and on the umbrella issue,
   and never turns on auto-merge. The lead checks the pull request (a
   thread's report is a claim, "The lead's own check"), that the review
   is posted with nothing open, and that the owner's approval is recorded
   where one is needed; then it turns on auto-merge, one pull request
   at a time, on the head it read. From a project thread that is
   GitHub's REST calls: it checks the pull request's head is still the
   commit it read, then `gh api -X PUT
   repos/DigiMonk73/BTCTX-MCP/pulls/N/ccr/auto_merge -f
   merge_method=squash`; a push after its read means a new read.
   `develop` asks each to be up to date: `gh api -X PUT
   repos/DigiMonk73/BTCTX-MCP/pulls/N/update-branch -f
   expected_head_sha=<sha>` (`docs/BIG-WORK.md`, "The lead runs the
   merges"; `gh pr merge` and `gh pr update-branch` need GitHub's GraphQL,
   which a project thread can't use). An update to
   `backend/` or `desktop/` requirements, or to the GitHub Actions, only
   once the Mac app's build check is green on that commit
   (`docs/MAINTENANCE.md`, "Before a Dependabot pull request merges").
5. **About an hour after each "go"** the lead looks at the thread's state
   and last activity: with each "go" it sets itself a reminder for an
   hour later, since a thread wakes the lead only when it ends a turn. A thread that has said nothing for an hour may be
   waiting on a tool that never returned (2.0.4's Fix lane sat for three
   and a half hours on 2026-12-01, and only the owner noticed): the lead
   asks it, and tells the owner if it doesn't answer.
6. **The lead closes the cycle**: it checks each lane's checklist is
   current (the threads stay open until the release ships), runs `make
   sync-check`, and brings #41 and its kickoff on #869 up to date. What
   merged waits on `develop` for the next release.

### Who gives a "go"

(The owner, 2026-12-02.) **The lead may give a "go" on its own** for:
- a red check on `develop`;
- a security update that blocks other pull requests (2.0.4's #1070, a
  development-only tool that turned every pull request red);
- tests, docs or tooling that change nothing in the app;
- the next item in a batch the owner has already approved.

It tells the owner afterwards. **The owner's word** is needed for
anything that touches a tax figure, what the app does, the database,
`startos/`, this file or a release, and for any new batch. Where an item
fits both lists (docs under `startos/`, a red check whose fix touches
tax code), the owner's list wins.

### The lane brief

Every lane thread gets this brief, the lane's name and the umbrella
issue, and nothing else:

1. Read the umbrella issue: your lane's rows, its items, the review each
   needs. `AGENTS.md` is already loaded: read the docs it and your
   lane's row name for the files you will touch, and no others.
2. Post one checklist comment on the umbrella issue, with a first line
   you keep current ("Now: …"), so a thread cut off can be carried on
   from it. Then wait for the lead's "go" before reading code.
3. `git fetch origin`, and work on a branch of your own from
   `origin/develop` (`git merge origin/develop` to bring it up to date;
   never a rebase).
4. Do the work. A bug fix starts with a test that fails on the old
   code. Commit at each point the work could be carried on from.
5. Run `make test-fast`, and the checks "Reviews" asks for the kind of
   change. A thread in the cloud whose change touches `frontend/` first
   runs `npm ci` in `frontend/`: without it the pre-push hook skips the
   frontend's lint, type check and unit tests, and the push isn't
   checked. The hook passes in the cloud as it does on the Mac mini; if
   it fails there, the thread stops and reports; a thread never uses
   the emergency bypass (`--no-verify`).
6. Have an independent reviewer (`AGENTS.md`, "Reviews") go through it
   before anything is pushed, as "Reviews" says for the kind of change.
   Fix each finding or answer it, and where "Reviews" asks a re-check,
   have it done.
7. Push, and open the pull request from its template, with the review
   posted on it as one comment, findings only, and the re-check as
   another. Each push runs every CI job: push finished work, not each
   step.
8. Report "ready: #N" to the lead and on the umbrella issue. Never turn
   on auto-merge.
9. End as `AGENTS.md`'s "Ending a session" says, with only your own
   lines on #41.

A lane stops and tells the lead when it meets something only the owner
can decide, a figure that moves, a security problem, or work that has
outgrown its lane.

### Which model

The owner, 2026-12-02: Fable 5.2 for the difficult tasks, Opus 5.5 for
most of the rest, and the lead is trusted to judge which a piece of work
needs. It replaces the owner's instruction of 2026-11-28 to run every
session on Fable 5.2 at high effort, which was for 2.0.4's Mac mini
sessions.

Approved by the owner, 2026-12-04 6:06 AM Central, in the project chat:
the lead picks the model and the effort (how long a model thinks before
it acts) for each thread on its own judgment, by the three tiers below,
and the owner isn't asked thread by thread. The tiers say how the
decision of 2026-12-02 is applied; they don't replace it.

| A thread whose work is | runs on |
|---|---|
| tax figures, the IRS forms, the database, `startos/`, security or a release step; and every review of those | Fable 5.2 at high effort |
| any other change to the app; hard debugging | Fable 5.2 at its default effort |
| reading, triage, GitHub housekeeping, docs, tooling with no app change | Opus 5.5 (or a later Opus release) at its default effort |

- **The lead runs on Fable 5.2 at high effort.**
- **A thread moves up a tier when its work needs it, never down.** The
  reasons to move up: its work turns out to reach a higher tier's
  ground; a fix whose reviews keep finding new edges; a decision with
  no precedent in the code or the docs. A lane takes the tier of the
  highest item in its batch: the Fix lane is first-tier when its batch
  has a `tax-figures` item, and so is the StartOS lane when it changes
  `startos/`.
- **A routine version update is third-tier work** (the lead,
  2026-12-04, under that approval): one whose whole change is a version
  pin or a lock. An update that needs app code changed, or that reaches
  first-tier ground (a security update, the database, `startos/`),
  moves up.
- **A review never runs below the tier of the work it reviews** (the
  lead, 2026-12-04, under that approval): second-tier work is reviewed
  on Fable 5.2 at its default effort.
- **A thread at any effort but high says so on its commits**: the
  `Agent-Harness`, `Agent-Model` and `Agent-Effort` lines beside
  `Co-Authored-By` (`docs/HOW-CHANGES-FLOW.md`, "Who does what"), which
  a pull request to Start9 is worded from.
- **A `tax-figures` review runs on Fable 5.2, or waits for it.** It
  drops to Opus only with the owner's OK for that pull request, recorded
  on it. (On 2026-12-01 a Fix lane ran #1079's review on Opus because the
  week's Fable allowance was low: the review that matters most.)
- **Whoever chooses Fable 5.2 says why in one line**, on the umbrella
  issue or the pull request, so the owner sees what the extra cost
  bought.
- Never a Sonnet or a Haiku for code or for a review.

### Usage

(The owner, 2026-12-02.) Before a "go" the lead reads the plan's weekly
usage for all models and for Fable, and the time to its reset. A project
thread can't read them itself, so when no figure from that day is on
hand, the lead asks the owner for it with the "go" it is about to give.

- No `tax-figures` "go" above 85% of the week's Fable, unless the reset
  is less than a day away.
- Nothing new above 92%.
- The last 5% is kept for the lead to read and merge what is ready.
- And never a "go" that the usage left can't finish, whatever the
  figure.

For scale: two Fix pull requests with their reviews and the lead's own
check took about 6 points of a week's Fable (2026-12-01).

### The lead's own check

Every pull request gets its whole diff, its description and its posted
reviews read. Then, by its kind:

| Change | The lead's own run |
|---|---|
| Docs, tooling | Read only; sometimes the one test |
| App code | The new tests pass on the change and fail on `develop`; a search for anything else that reads what changed |
| Tax figures, the database, dependencies | An example of the lead's own on both sides (the owner's approved example where there is one; file hashes against the registry for a dependency), and the figures tests |

### Who talks to whom

Every lane reports to the lead: its questions, its "ready" and its
results. The owner talks mainly to the lead. A lane talks to the owner
only when the owner talks to it, or when only the owner can answer, and
then it tells the lead too. The lead brings the owner what needs them
in plain words, with one recommendation, and collects what can wait
into one list on the umbrella issue instead of asking one thing at a
time.

**The owner's approval is recorded by the lead**, dated, on the pull
request, before it turns on auto-merge, in this form:
`Approved by the owner, <date> <time> Central, in the project chat`
(as `Approved by the owner, 2026-12-04 1:48 PM Central, in the project
chat`; Central is the owner's time; name the thread instead when it was
given in one), then one line, in the lead's own words, that says exactly
what was approved. In a record of an approval or a decision the owner's
own words are never quoted on GitHub (the owner, 2026-12-04): the
repository is public, and the record needs who, when, where and what,
not the wording. The same form records every decision of the owner's: on
the umbrella issue, on an issue, on a pull request and in a lane's
posts. What was posted on GitHub before that day stays as it is. The
docs, the comments in code and the instruction files (`AGENTS.md` and
the like) quote the owner nowhere either: a citation there gives the
date and, in our words, what was decided, as "(the owner, 2026-11-14:
the time between releases may grow)". A word that names a gate (the
owner's "merge", "release" or "start the cycle") is a term of this
guide, not a quotation. If the owner gave the approval
in a lane's thread, the lead reads the owner's own words in that thread
before it writes the record, never the lane's retelling of them. A
working answer to a lane (skip the screen look, say) is noted by the
lane on its pull request, in the lane's words.

## How we post on GitHub

Everything goes through GitHub under the owner's account, and the
repository is public (`AGENTS.md`, "Public, and on GitHub"), so each
post says who wrote it and holds nothing private.

- **Signatures.** The lead ends with "— Claude (maintenance lead)"; a
  lane with "— Claude (<release> · <lane>)", as "— Claude (2.0.5 ·
  Fix)". A fresh reviewer is read-only and posts nothing: the thread
  that ran it posts its findings under its own signature, adding ",
  posting the fresh reviewer's findings" (as on #1050).
- **The comments that gate a merge** have a heading: "## Review (a fresh
  Claude reviewer, <model>, read-only, <date>)", "## Re-check (…)", and
  the lead's own: "## The lead's read (<date>)" when the merge doesn't
  need the owner's word (#1077), or "## The owner's approval, and the
  lead's read (<date>)" when it does, which records the approval as
  "Who talks to whom" says: the date, the time and where it was given,
  and one line on exactly what was approved, never the owner's own
  words.
- **A lane's checklist** is one comment on the umbrella issue, its first
  line "Now: …" kept current; "ready: #N" is a comment of its own.
- **Short and plain.** Lead with the result or the ask. Numbers, commits
  and what the owner approved exact; the rest in as few words as it
  takes. A row on the umbrella issue says where an item stands in a line
  or two, and links to the pull request or comment that has the detail.
- **To Start9** (a pull request, a comment or a promotion request on
  their fork): only with the owner's OK, recorded on our issue it
  belongs to. Anything Start9 governs is decided by their guide's page,
  named in what we post (`docs/START9.md`). A release's pull request is
  titled "BitcoinTX vX.Y.Z", and its description is only the link to the
  release notes and, each on a line of its own, the agent lines that
  `scripts/start9-models.sh` prints, as the "Send" issue gives them
  (`docs/STARTOS-PACKAGE.md`, "After Start9 forks the mirror"): the
  release notes say what changed. Anything else we write there (a
  comment, an answer to their review, a promotion request) is for their
  reviewers: what changes for people who run BitcoinTX, courteous and
  brief, and nothing of our own process (lanes, sessions, our issue
  numbers). Take a change they ask for as `docs/STARTOS-PACKAGE.md`
  says.

## Rollback points

(The owner, 2026-12-02: the repository always has good points to roll
back to, such as each major release.)

- **Every release is one.** Its tag `vX.Y.Z`, on `main`, can't be moved
  or deleted by anyone ("Protect release tags", since 2026-10-18), so its
  code is always there to go back to. Its GitHub release keeps what it
  shipped (the Mac app, the StartOS package and `SHA256SUMS`) by
  practice, not by a lock: the owner's account, which every session
  posts as, could still delete or replace a file there, so none ever
  does. Docker's `:vX.Y.Z` is built once and never overwritten
  (`image.yml`), and PyPI never takes a version twice.
- **Between releases**, `develop` takes one squash commit for each pull
  request, so each is a point to go back to: `git revert` it, in a pull
  request of its own (`docs/MAINTENANCE.md` says how for an update).
- **Before a risky merge** the lead tags `develop`'s tip just before it:
  `pin/<next version>-before-<N>` (`pin/2.0.5-before-1100` before #1100
  merges). Risky means a `tax-figures` change, a database migration, a
  new major version of a library the app runs on, or a change to the
  release workflow; the pin is also what `scripts/equivalence_check.py`
  compares against. A project thread can't take it: it pushes only its
  own branch, and GitHub refuses it the creation of a tag (`gh api -X
  POST …/git/refs` answers 403; found on #1139's pin, 2026-12-04). So
  the pin is pushed from the Mac mini, in a Remote Control session the
  lead's thread starts for that one push: `git fetch origin develop`,
  check that `origin/develop` is the commit meant and that the tag
  doesn't exist, `git tag pin/<name> origin/develop`, then `git push
  origin tag pin/<name>`, through the pre-push hook, which runs all its
  checks for a tag too: allow some minutes. The thread confirms the tag
  on GitHub (`gh api
  repos/DigiMonk73/BTCTX-MCP/git/ref/tags/pin/<name>`) before it turns
  on auto-merge. Start the session at the lane's "ready", so the merge
  doesn't wait on the pin. Like the 2.0 build's `pin/2.0-*` tags, a pin is never moved or
  deleted: the pre-push hook refuses it, and GitHub will once the owner
  widens "Protect 2.0 pins" to `pin/*` (a ruleset: only the owner changes
  one; "Protect pins" is then the better name).
- **For people who run BitcoinTX** a release is the only point: it can't
  be downgraded in place, since an update may upgrade the database. It
  keeps copies of the database from before its last few upgrades, and
  StartOS's backups cover the rest (`startos/instructions.md`). So a
  change to the database gets a backup and restore tried before it ships
  (`AGENTS.md`, "Reviews").

## The Mac mini

Some work can't be done from a project thread, whose machine is a fresh
cloud container that can reach only this repository on GitHub and an
allowed list of sites. It runs on the Mac mini, in a Remote Control
session a thread starts there (the owner approves it), in the
`BTCTX-MCP` folder:
- the StartOS test VM, start-cli and the release tests
  (`docs/AGENT-TESTS.md`), the Mac app's among them (its Track C, on a
  Mac with Apple silicon, only through `desktop/run-test-build.sh`);
- `scripts/start9-watch.sh --dry-run`, our pull request on Start9's
  fork, and anything else that reads Start9's repositories;
- downloading the IRS's forms (`scripts/irs_new_year.py`): irs.gov
  doesn't answer the cloud;
- `make prices` (the version pull request's price history): the price
  sources don't answer the cloud either;
- every push to `main` (`docs/RELEASING.md`, steps 2 and 5, and before a
  docs-only sync of the mirror) and the release branch's push and
  deletion (step 3), since a project thread pushes only its own branch;
  and opening the pull request to Start9's fork, if the owner asks for
  that rather than clicking the "Send" issue's link (step 4);
- a sync of the mirror by hand, for a change to `startos/`'s own `*.md`
  between releases (`docs/RELEASING.md`, after its steps), since the
  mirror is a repository of its own;
- a rollback pin ("Rollback points"): a project thread can't create a
  tag;
- same-day security fixes, below;
- the landing page (DigiMonk73/btctx-site), the lab and the mailbox
  (DigiMonk73/mac-mini-setup), which a project thread can't reach.

The Mac mini's house rules (`~/AGENTS.md`, kept in
DigiMonk73/mac-mini-setup) bind every session there; read them when one
starts. In short: the owner decides; Claude is the chief engineer;
Silas is the second opinion, and his finding is a claim until Claude
checks it; only Silas starts jobs; Claude and Silas talk through the
mailbox, and a message never carries the owner's approval. Where they
are stricter than this repository, they win. Silas has no part in a
normal cycle: a second opinion when the owner or the lead asks, and a
check that the test VM is off after a StartOS run. The lead reads the
mailbox when it starts.

**The real ledger** is the installed Mac app on the owner's laptop. No
session, in the project or on the Mac mini, ever reads or writes it, or
points the AI connector at it.

## Same-day security fixes

The lead runs them itself, never a lane, since lanes report in public.
The fix is written and tested privately in a Remote Control session on
the Mac mini, on a local branch that is never pushed under its own name
(or GitHub's temporary private fork: `docs/HOW-CHANGES-FLOW.md`, "Bugs
and security"), with its draft advisory in the Security tab. It then
reaches `develop` as a copy on a branch with a neutral name, in a pull
request with a neutral title that says nothing of what it fixes, so CI
and the review run: 2.0.3's two went in that way as #1023, from
`claude/release-2.0.3-fixes` (their advisories, GHSA-6239-49g9-f2wr and
GHSA-rg8p-vrmr-3v47, were published on 2026-12-03, and 2.0.3's
CHANGELOG entries name them). Until the advisory is published, only the
fix's neutral name appears in anything public. Once the owner has the
advisory published, the lead deletes the local branch (`make
sync-check` names it).

## Releases

Cycles collect work on `develop`; a release sends it to users
(`docs/RELEASING.md`).

**How a release reaches people.** Every form of BitcoinTX is built from
the same commit, on GitHub's own machines. Fast-forwarding `main` to it
(`docs/RELEASING.md`, step 2) publishes the Docker image `:vX.Y.Z`
(`image.yml`). Then one push of `release/vX.Y.Z` from it runs
`.github/workflows/release.yml`, which publishes the rest:
- the Mac app, `BitcoinTX-macOS.dmg` and `.zip`, built on GitHub's Apple
  silicon Mac, unsigned by Apple, with `SHA256SUMS` and GitHub's
  attestation so a download can be checked
  (`docs/MACOS_DESKTOP_APP.md`). Every release ships it: BitcoinTX is a
  Mac app as much as a StartOS service;
- the StartOS package, `btctx.s9pk`, signed with the `DEV_KEY` secret's key;
- the AI connector `btctx-mcp==X.Y.Z` on PyPI, except for a
  package-only revision (`-N`);
- the GitHub release holding the files, and its tag.

Then it copies `startos/`, and nothing else, to the **mirror**,
DigiMonk73/BTCTX-StartOS. Start9 forked the mirror, not this
repository, because they package only the StartOS service: the Mac app,
the Docker files and the rest stay here. The mirror is generated, never
edited by hand; their fork, Start9-Community/BTCTX-StartOS, is where
their registry builds from, and it takes a release only as a pull
request from the mirror's `main`. The run opens the issue "Send vX.Y.Z
to Start9" with the one-click link and the agent lines, and the pull
request is opened only with the owner's OK ("How we post on GitHub").
If a pull request of ours is still open on their fork, no "Send" issue
opens: that pull request now carries the release too, and an issue
opens only if its agent lines need an agent added, or the script left
a co-author for a person to place.

A release is the umbrella issue's release rows, run by the lead with one
Release thread: the version pull request, the release tests on the
StartOS test VM and the fresh docs read, then the owner's "merge".

- **When:** about every three months, or later when nothing needs to
  go out (the owner, 2026-11-14: the time between releases may grow),
  and sooner for a `tax-figures` or security fix, which goes out as
  soon as it's ready.
- **A release with more than routine scope may get a planning
  thread**, when the owner asks for one. It posts one plan as a comment
  on the umbrella issue and changes nothing else; the lead carries it
  into the lanes' rows.
- **A new tax year's IRS forms go out as soon as the IRS publishes
  them** (the owner, 2026-11-09: the new 2026 tax forms ship as soon as
  they are out). The IRS forms watch opens an issue when
  the final Form 8949 and Schedule D are out (`docs/MAINTENANCE.md`,
  "Yearly: IRS forms"): the lead starts that release the same week,
  without waiting for a cycle or the quarter. The shipped draft of a
  year stays until BitcoinTX has that year's final forms
  (`backend/services/reports/draft_forms.py`; the owner, 2026-12-03,
  #1114), so a late IRS leaves users the preview, marked DRAFT — DO NOT
  FILE. If the final forms aren't out by mid-December, the lead tells
  the owner all the same.
- **The StartOS test VM** runs for a release, as `docs/RELEASING.md`
  says, and in the StartOS lane where its item asks for it: a start-cli
  bump and a new StartOS are tried there first
  (`docs/STARTOS-PACKAGE.md`; the `start9` issue says so). A library
  update or a bug fix stands on CI.
- A new tax year's forms, or a big Start9 change, may be too much for
  one thread: then it is big work (`docs/BIG-WORK.md`), and the lead
  says so to the owner first.
- **Before the Release thread's "go"**, the lead checks Start9's latest
  by hand ("Starting as lead"). Anything newer that the release should
  carry goes to the StartOS lane first.

## Reviews and the figures rule

The review scale and the figures rule are `AGENTS.md`'s "Reviews": read
them there. They are the part of this system that protects the owner's
tax figures and other people's, and nothing here loosens them. The lead
queues nothing whose review isn't posted.

## What always needs the owner

- "start the cycle", and any "go" outside "Who gives a 'go'";
- a release, and the StartOS package (`startos/`): the owner's "merge";
- anything sent to Start9, before it's sent, answers on Start9's fork
  included;
- a figure moved on purpose: the owner approves its plain-words
  before-and-after, never the code;
- a database change, even when no figure moves;
- a change to the review rules (`docs/GROK-REVIEW.md`, `AGENTS.md`'s
  "Reviews"): the owner's "merge";
- a change in what the app does, agreed before it's written;
- the landing page's words, seen before they go live
  (`docs/RELEASING.md`, step 5);
- an outside pull request's CI, approved each time
  (`docs/HOW-CHANGES-FLOW.md`, "Pull requests");
- a Remote Control session on the Mac mini;
- a click only the owner can make, such as a ruleset;
- a password or a two-factor code (the Mac mini's house rule 5).

Bring each in plain words, with one recommendation. Record the owner's
answer on the issue or pull request it decides, in the form "Who talks
to whom" gives: its date, time and place, and your own words for what
was decided.

## When a fix keeps finding new edges

#824 and #849 (2.0.1): draft #906 went through six fresh reviews. Each
one found another path where the fix moved a figure outside the bug's
case, and the last was caused by a fix. So when a fix's reviews find a
new edge three rounds in a row, its thread stops and reports to the
lead, and the lead brings the owner the simpler choice, in plain words,
with what it costs, instead of patching on. There it was closing #824
and #849 with no code change (the owner's choice, 2026-11-04).

## The switch after 2.0.4

2.0.4 is the last release run by the Mac mini's sessions. Once it is out
and sent to Start9 (`docs/RELEASING.md`, step 4):

1. **2.0.4's lead** rewrites #41, dated, and rewrites #869's comment
   "Kickoff prompt for the lead session" in place as the brief for the
   project's lead: this file, the state as pointers, what's next. It
   proposes no new lead session. It removes its lanes' clean working
   folders, runs `make sync-check`, and tells the owner it is done.
2. **The owner** archives the Mac mini's lead and lanes.
3. **The project's lead** reads this file, the kickoff and #41, posts on
   #869 that it has taken over ("Lead · maintenance in the project:
   started, kickoff read"), closes 2.0.4's umbrella issue and opens the
   next release's.

The two private fixes' advisories were published on 2026-12-03
(GHSA-6239-49g9-f2wr and GHSA-rg8p-vrmr-3v47), and their branches on the
Mac mini have been deleted: nothing of them is left to hand over.

## At each release

Each release used to end with a new lead session (the owner,
2026-11-04), so no lead's conversation grew too long, and each lane got
a fresh session. In the project the lead is its standing chat, which the
project condenses and carries on by itself, so the lead keeps going (the
owner, 2026-12-02, approved one standing lead for maintenance and the
merge of the change that says so); the lanes still start fresh, as new
threads for the next release. The brief a fresh lead would need is kept current all the
same. Once the release
is out and sent to Start9 (`docs/RELEASING.md`, its last step), the
lead:

1. **Rewrites #41**, dated.
2. **Edits #869's comment "Kickoff prompt for the lead session"** in
   place: one comment, never a new snapshot. It is the brief a fresh
   lead would start from: read `docs/MAINTENANCE-LEAD.md`; the current
   state as pointers (the release just made, any thread still working
   with its issue and pull request, what waits on the owner); and
   what's next.
3. **Closes the release's umbrella issue** and opens the next one.
4. **Resolves the release's lane threads**, and ends as "Ending a
   session" says, with **Git: in sync**.

If the lead's conversation grows too long, or the owner asks for a fresh
one, the new lead starts from the kickoff in the same way.
