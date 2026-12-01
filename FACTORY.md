# FACTORY.md

This file describes the factory: how to stand it up, why it is shaped this way, what it cost and
where it is weak. It is written so another team can point the same mandates at a different problem.

## 1. The design

The team is a bench plus a staffing rule. The bench is eight instruction files in `mandates/`. A
core of three seats always runs: the planner, the engineer and a verifier. The planner reads the
requirement, writes a staffing note from six signals, and adds only the seats those signals
justify, up to a ceiling the human sets. Seats are named for the life-cycle phase they own (plan,
build, verify, release), not for message traffic. The planner cuts the work into thin slices that
each run end to end, puts each on the room's task board with a done-check, and accepts only a
commit the reviewer accepted.

## 2. Seats

Band Desktop 0.5.2. Harness for every seat: Claude Code 2.1.332.
| Seat | Phase | Owns | Harness | Model | Effort | Run |
|---|---|---|---|---|---|---|
| planner | plan | Reading the requirement, staffing note, slice plan, task board, routing, accepting commits, final report | Claude Code | claude-opus-5-5 | high | yes |
| engineer | build | The code for one slice at a time, committed in the result repository | Claude Code | claude-opus-5-5 | high | yes |
| tester | verify | Checks written from the requirement, never from the code; supplied checks run one at a time | Claude Code | claude-sonnet-5-5 | medium | yes |
| reviewer | verify | Checking out the named commit, reading it against the requirement, accept or reject | Claude Code | claude-sonnet-5-5 | medium | yes |
| integrator | release | The container, run instructions, clean-machine start, final isolated check | Claude Code | claude-sonnet-5-5 | medium | yes |
| analyst | plan | Turning a large or ambiguous requirement into decisions before planning | Claude Code | claude-opus-5-5 | high | no |
| design-reviewer | verify | Every state of every screen of the interface | Claude Code | claude-sonnet-5-5 | medium | no |
| measurer | verify | A fixed workload run the same way each time; cost per correct result | Claude Code | claude-sonnet-5-5 | medium | no |

Seats are idle until a message mentions them. The planner adds a bench seat to the room when its
flow starts and removes it when the flow ends. The two seats that decide structure and write code
run the stronger model at high effort. The seats that check, read and package have a narrower job
with a clear pass or fail, so they run the cheaper model at medium effort. This is a guess, not a
measured result.

## 3. How to create the seats

Every seat uses the same command. Only the name, model, effort and instructions file change.
```sh
band agent create \
  --name planner \
  --cwd <shared-working-directory> \
  --session <session-name> \
  --transport claude-code-cli \
  --runtime-model claude-opus-5-5 \
  --runtime-effort high \
  --claude-permission-mode auto \
  --claude-context-mode local_config \
  --claude-strict-mcp-config \
  --instructions-file mandates/planner.md
```

Use the model and effort from the seats table. The instructions file is `mandates/<seat>.md`.
- `--cwd` is the same directory for every seat. Band has no shared filesystem, so the seats share
  one folder on disk. The result repository is a folder inside it.
- `--claude-permission-mode auto` lets a hands-off run proceed without a human approving each call.
- Use `--claude-context-mode local_config`. We first created the seats in the `bare` context mode,
  which isolates a seat from the launcher's Claude settings. In that mode the seats could not use
  the Claude subscription login. The first dispatch failed before any seat took a turn. We switched
  the seats to `local_config`, created a fresh room and started the judged run there. If you run on
  an API key rather than a subscription login, `bare` may work for you. We did not test that.
- Each mandate starts with `Harness`, `Model` and `Effort` lines. Keep them in step with the flags.
  Name each file after its seat as the room shows it. Create the bench seats too, so the planner
  can add them by handle.

## 4. The dispatch message

The run starts from one message to the planner and nothing after it. This is the text sent at
2:49:20 PM PST, with the workspace path replaced by `<WORKSPACE>`.

```text
You are the lead seat for our factory. Build stage 1 only. This run is hands-off: this
message is the only human input for the stage. Do not ask me anything and do not wait for
approval.

Workspace root: <WORKSPACE>
Kickoff checkout (read-only): <WORKSPACE>/sf-buildathon-2026
Track: dossier
Result repository: <WORKSPACE>/result

Seats on the bench, by exact handle: @john/planner (you), @john/engineer, @john/tester,
@john/reviewer, @john/integrator. Use these handles exactly when you mention a seat.
Seat ceiling for this run: 5. Fix-round limit: 3.

Read the full stage 1 spec at:
<WORKSPACE>/sf-buildathon-2026/challenges/dossier/spec/stage-1.md
Implement it in:
<WORKSPACE>/result/stage-1/
The folder must hold the complete source, a Dockerfile and a RUN.md, and must build and
serve from a clean container. Commit to the result repository. Never amend, rebase or squash.

Build to the spec, not to the tests. Only part of the test set is supplied. Do not open the
specs for later stages.

To check the stage, run from the kickoff checkout, one check at a time, with a new --out
directory each time:
.venv/bin/python -m harness run --track dossier --repo ../result --stage 1 --out ../checks/s1-01
The goal is the line "claimed stage: 1". Run the final check with --mode isolated. Read the
failing log and fix the implementation within the band.

Every handoff to another seat must carry the complete task and the full spec text, the
result repository path, and the checks to run.

Save wall-clock time: run independent work in parallel, such as reviewing while checks run.
Do not repeat work another seat has already verified.

Report to me when stage 1 is accepted: the accepted commit, the check output line, and any
blocker with its evidence.
```

Why it is shaped this way:

- A Band agent receives only messages that mention it. It cannot read the room or the human's
  message. So the dispatch stands alone, and every handoff after it pastes the full task and spec.
  Every mandate says so.
- The ceiling and the fix-round limit are the human's only levers, so they live in the dispatch,
  not in the mandates. That keeps the mandates generic.
- "Do not ask me anything" makes the run autonomous. A blocker goes into the report with evidence.
- The spec is named by path, not pasted. The planner reads it and pastes it into handoffs.
- Later specs stay closed until the earlier stage is final, so work accumulates as real requirements do.
- The report request names exactly what we need to submit: the accepted commit and check line.

## 5. The staffing rule and its signals

1. Start from the core of three: planner, engineer and a verifier.
2. Add a seat only when a signal fires and the seat will produce an artifact nobody else produces.
3. Split a seat when its duties conflict or its work will not fit one context.
4. Remove a seat when its flow ends. A human-set ceiling caps the count.
5. The planner writes a staffing note first.

The six signals: size; new build or amendment; layers touched; share of checks the team can run;
open choices; risk to stored data. The staffing note lists the signals read, the seats chosen, why
each was chosen and the seat count. It is written before the first handoff.

The planner reads the requirement in five steps:
1. Sort it into layers: the contract with the grader, data model, rules, interfaces, guarantees,
   economics, user interface, compatibility with earlier work.
2. List the promises that must never break.
3. List what an amendment redefines.
4. Ask which easy design a later requirement would break.
5. Mark what is pinned and what is left open to the implementer.

Step 4 matters most: it makes the engineer keep storage and structure open for parts not yet opened.

## 6. Flow

New build:
1. The human sends the dispatch. The planner reads the requirement and writes the staffing note.
2. The planner adds the seats the note names. With no analyst, the planner does the analysis.
3. The planner cuts thin slices, each with a done-check, onto the task board, in order.
4. The planner hands the engineer a slice with the full task, requirement, repository path and
   checks. The engineer commits in the result repository and reports the full commit id and results.
5. The tester and reviewer work on that commit at the same time. The tester writes checks from the
   requirement. The reviewer checks out the commit and reads it against the requirement.
6. A rejection returns to the engineer with evidence. The fix is a new commit. That is one fix
   round. After the limit the planner records a blocker. When the reviewer accepts, the planner
   marks the slice done.
7. When all slices are done, the integrator builds from nothing, follows the run instructions and
   runs the final isolated check. The planner then reports.

Amendment:
1. The planner opens the next requirement only after the earlier folder is final.
2. The finished folder is copied forward and the copy is extended. The earlier folder never changes.
3. The five-step reading is repeated, with weight on steps 3 and 4. The staffing note is
   rewritten: new build becomes amendment, and risk to stored data may fire.
4. Slices cover the new behavior and the earlier behavior that must still hold. The tester reruns
   the earlier checks. Review, fix rounds and integration are as above.

## 7. How bad work is caught

- Build and verify are separate seats. The engineer never accepts its own work.
- The tester writes checks from the requirement and never reads the implementation first.
- The reviewer checks out the named commit itself, not a description of it.
- The integrator proves a clean-machine start and runs the final check in isolated mode.
- The planner accepts only reviewer-accepted commits. A report from the engineer is not acceptance.
- Every handoff carries the whole requirement, so verifiers check against it and not a summary.
- Seats are told to build and test to the requirement, not to the checks they were shown.
- Fix rounds are capped at three. A slice that cannot pass becomes a recorded blocker.
- No amending or rebasing after handoff, so the trail from room message to commit stays intact.

## 8. Failure handling

| Failure | Response |
|---|---|
| Incomplete handoff | The receiver asks the sender for the missing content and reports a blocker if none comes. It does not guess. |
| Check fails or reviewer rejects | The report names the commit, command and reproduction. The engineer fixes and hands back a new commit through the room. |
| Fix-round limit reached | The planner stops the slice and records a blocker with evidence. |
| Seat silent | The planner repeats the handoff in full. A seat added late has none of the earlier messages. |
| Clean start fails | The integrator reports the output. The slice is not done until the start works. |
| Stage cannot be finished | The planner reports the last stage it finished, its commit and check line, and the blocker. |

The submitted run was hands-off, the default. In a driven run each seat stops at each gate.

## 9. Costs and time

| Item | Value |
|---|---|
| Stages completed | Stage 1. Stages 2 to 4 were not dispatched. |
| Harness line, stage 1 | "claimed stage: 1 on the shipped checks", "highest contiguous stage: 1". Isolated mode, run by the reviewer on a clean clone of the accepted commit. 122 of 122 shipped checks pass. |
| Accepted commit, stage 1 | `08ca579` (`08ca579a2b67dcb863b62947a07031fd563fb579`). Repository head `34e03ff` only adds one tester check. |
| Delivery time | About 69 minutes: dispatch 2:49:20 PM, final report 3:58 PM PST. |
| Seat messages | About 64: planner 25, engineer 13, reviewer 12, tester 9, integrator 5. Roughly 580 tool calls. |
| Seat commits | 21: engineer 11, tester 8, integrator 2. Planner and reviewer wrote no code. |
| Fix rounds | S1 to S4 one each, S5 two, S6 two. Limit three, never reached. |
| Model spend | Not measured. Seats ran on the owner's Claude subscription. Band showed $0.00 in the room header and its usage report gave only a machine-wide total. |
| Research spend | The live `runway.com` build used 60 of 80 units. |
| Seats used | 5 of a ceiling of 5 |

The planner's slices, all completed: S1 runtime skeleton; S2 auth; S3 dossier API, idempotency and
concurrency; S4 the support engine for when an excerpt supports a value; S5 research pipeline
through WebRouter under the 80-unit budget; S6 export and import; S7 hardening and acceptance.
Engineer commit times: S1 2:55:49, S2 2:57:07, S3 3:00:56, S4 3:06:23, S5 3:17:27, S6 3:24:41.

Other evidence from the planner's final report: the tester's host-mode harness run also passed
122 of 122. The tester wrote 465 cases from the spec and found no service failure. 142 unit tests
pass. The integrator followed `RUN.md` alone and `/health` answered in 0.4 s with 2 vCPU and 3 GiB.
The only egress was to the provider base URLs. A load test of 50 mixed requests in flight gave no
5xx, a worst latency of 0.67 s and 531 MiB.

Parallelism, measured from the first 12 minutes of the room log: of 28 half-minute windows with
activity, 10 had four or five seats working at once and 13 had one.

One review that changed something. The reviewer rejected S1 commit `74fb0be` because an unpaired
Unicode surrogate in a password or display name caused a 500. The engineer had already committed S2
(`fb936fa`) and S3 (`217c46d`) carrying the same defect, so both were rejected too. The engineer's
first fix closed one of three findings. The planner searched the code and listed what was still
open, and the fix landed in the 3:13 PM commit. S1 to S4 were accepted at `d112d9a`.

Other findings fixed through review: NaN accepted as a number, a newline in emails, an offset bug
giving wrong funding values, header text cited as evidence, a research claim citing a header line
or a cut negation, slow providers cutting gathering short, a provider-fallback regression that lost
evidence (S5, accepted at `bae89f0`), and import rejecting the service's own export (S6, accepted
at `08ca579`). The reviewer also found a defect in the tester's own checks, fixed in `d5299a9`.

What the design costs:
- Every handoff pastes the full task and spec. That is the price of agents that see only messages
  that mention them. Messages are long and token use is higher.
- Separate build and verify seats add contexts reading the same requirement. Running them together
  saves time, not tokens.
- The staffing note and slice plan take time before the first commit.

## 10. What we did not get to

- Stages 2 to 4 were not attempted. They were not dispatched and no time was left before the deadline.
- The factory was assembled on the final day. The submitted run is its first run, with no rehearsal
  and no tuning of the mandates.
- The first dispatch failed before any seat took a turn, because the seats were in `bare` context
  mode and could not use the subscription login. We switched mode and started a fresh room.
- The planner gave no time estimates.
- The seats did not keep the task board current until about 25 minutes in.
- Review ran behind the build, so one defect was rejected three times.
- The planner sent most routing messages. It is a single point of failure.
- The reviewer did not rank findings by severity until late.
- The bench seats analyst, design-reviewer and measurer were not exercised. The model and effort
  choices were not compared with alternatives. The staffing rule was not tried above a ceiling of five.
- Docker on the host ran out of network address pools. The tester wrote a shim that adds an
  explicit `--subnet` to `docker network create`, and the planner checked it changed no limits or
  tests before accepting it. No human help was needed. The shim lives in the workspace checks
  folder, not in this repository.
