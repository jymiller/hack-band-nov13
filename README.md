# hack-band-nov13

<p align="center">
  <a href="https://hackersquad.io/events/band-dark-factory-buildathon-san-francisco"><img src="https://images.lumacdn.com/uploads/pg/f5dd920f-e606-4699-be11-4aeb3171ed74.png" alt="BAND Dark Factory Buildathon: San Francisco &amp; Remote" width="640"></a>
</p>
<p align="center">
  <a href="https://hackersquad.io"><img src="https://hackersquad.io/icon-192x192.png" alt="HackerSquad" height="56"></a>
  &nbsp;&nbsp;
  <a href="https://www.band.ai"><img src="https://upcdn.io/kW15biq/raw/company-logos/bandhq_logo.jpeg" alt="BAND" height="56"></a>
  &nbsp;&nbsp;
  <a href="https://milbird.com"><img src="https://milbird.com/favicon.svg" alt="Milbird" height="56"></a>
  &nbsp;&nbsp;
  <a href="https://www.nimbleway.com"><img src="https://cdn.prod.website-files.com/699c65d475d592ff4cf972a8/69a6e7d7b99b10c3a2130733_Group%202147257030%20(3).png" alt="Nimble" height="56"></a>
</p>

Entry to the **BAND Dark Factory Buildathon: San Francisco & Remote**, powered by HackerSquad.
Kickoff was Friday 13 November 2026 at the AWS Builder Loft, San Francisco.
Submissions were due **Monday 30 November 2026, 5:00 PM PST**.

## What this repository is

This is a software factory and what it built. The factory is a set of coding-agent seats in
Band Desktop. The seats built Dossier, a company-research service, from four staged specs.
The human wrote only this README and `FACTORY.md`. Every line of service code under `stage-N/`
was written by the seats, in one Band room, from one dispatch message.

The design idea: the team is a bench plus a staffing rule. Seats are named for the phase of the
life cycle they own (plan, build, verify, release), not for message traffic. The planner decides
how many seats a job needs and adds only those. `FACTORY.md` has the full account.

## Team and track

- Team: John Miller, solo, Milbird
- Track: `dossier`
- Repository: https://github.com/jymiller/hack-band-nov13
- Seats: Band Desktop 0.5.2 running Claude Code 2.1.332
- Seats used: 5 (planner, engineer, tester, reviewer, integrator)

## How to read this repository

| Path | What it is |
|---|---|
| `README.md` | This file. |
| `FACTORY.md` | The factory: seats, how to stand it up, the dispatch message, the staffing rule, how bad work is caught, costs, failure handling and what we did not get to. Start here. |
| `mandates/` | One instruction file per seat, eight in all. Each starts with the harness, model and effort the seat runs. Five were used in the submitted run: `planner.md`, `engineer.md`, `tester.md`, `reviewer.md`, `integrator.md`. Three were left on the bench: `analyst.md`, `design-reviewer.md`, `measurer.md`. |
| `room.json` | The room, downloaded from Band after the run, unchanged. It holds every message and tool call. |
| `dossier-runway.com.json` | The response for `runway.com` from stage 1, built against the live web. Not edited by hand. |
| `stage-1/` | The completed stage: a full service with its own `Dockerfile`, `RUN.md` and source. Later stages would each be a copy of the one before, extended. |

Only stage 1 was completed, so only `stage-1/` is included. See Results below.

## How to run stage 1

Follow [`stage-1/RUN.md`](stage-1/RUN.md). It builds the container from the `Dockerfile` and
starts the service. It needs Docker and nothing else on the host.

## Results

One dispatch at 2:49 PM PST on 30 November 2026 asked for stage 1 only. It was the only human
message in the room. The planner's final report arrived at 3:58 PM.

- Stages completed: stage 1. Stages 2 to 4 were not attempted: they were not dispatched and no
  time was left before the deadline.
- Harness result for stage 1, isolated mode, run by the reviewer on a clean clone of the accepted
  commit: "claimed stage: 1 on the shipped checks" and "highest contiguous stage: 1". 122 of 122
  shipped checks pass. The stage 2 suite fails, as it should for a stage 1 folder.
- Accepted commit for stage 1: `08ca579` (full id `08ca579a2b67dcb863b62947a07031fd563fb579`).
  The repository head is `34e03ff`, which only adds one tester check under `stage-1/tests/spec`.
- Delivery time, first to last seat message: about 69 minutes.
- Seat messages: about 64 in the room (planner 25, engineer 13, reviewer 12, tester 9,
  integrator 5), over roughly 580 tool calls. Seat commits: 21 (engineer 11, tester 8,
  integrator 2).
- Fix rounds: every slice from S1 to S6 had at least one reviewer rejection that changed the work.
  S1 to S4 took one round each, S5 and S6 two each. The limit was three per slice and was never
  reached.
- Model spend: not measured. The seats ran on the owner's Claude subscription through Claude Code.
  Band's room header showed $0.00 and its usage report gave only a machine-wide total.
- `dossier-runway.com.json` is the stage 1 response for `runway.com` built against the live web:
  state ready, all six fields known, 60 of 80 research units spent.
- This was the factory's first run, with no rehearsal. See `FACTORY.md`.

- Video: see the project page on HackerSquad.
- Presentation: https://claude.ai/artifact/Wo7oyzpd6nMVKzpHUsKAFz

## Links

### The event, the organizer and the team

| | Who | Role | Links |
|---|---|---|---|
| <img src="https://upcdn.io/kW15biq/raw/company-logos/bandhq_logo.jpeg" alt="" height="28"> | BAND Dark Factory Buildathon | The event, 13 to 30 November 2026 | [Event page](https://hackersquad.io/events/band-dark-factory-buildathon-san-francisco) · [Builder Guide](https://hackersquad.io/events/band-dark-factory-buildathon-san-francisco/resources) · [Luma](https://luma.com/band-ai-hacks-nov13-2026) · [Kickoff repository](https://github.com/band-ai/sf-buildathon-2026) |
| <img src="https://hackersquad.io/icon-192x192.png" alt="" height="28"> | HackerSquad | Organizer and submission platform | [hackersquad.io](https://hackersquad.io) · [All events](https://hackersquad.io/events) · [About](https://hackersquad.io/about) · [Project help](https://hackersquad.io/builders/help) |
| <img src="https://upcdn.io/kW15biq/raw/company-logos/bandhq_logo.jpeg" alt="" height="28"> | BAND | Diamond partner; Band Desktop is the factory floor | [band.ai](https://www.band.ai) · [Band Desktop docs](https://docs.band.ai/band-desktop) · [Console](https://app.band.ai/) · [Discord](https://discord.com/invite/5YkNXmYfjk) |
| <img src="https://milbird.com/favicon.svg" alt="" height="28"> | Milbird | The team: John Miller, solo | [milbird.com](https://milbird.com) · [This repository](https://github.com/jymiller/hack-band-nov13) · [Presentation](https://claude.ai/artifact/Wo7oyzpd6nMVKzpHUsKAFz) |
| <img src="https://cdn.prod.website-files.com/699c65d475d592ff4cf972a8/69a6e7d7b99b10c3a2130733_Group%202147257030%20(3).png" alt="" height="28"> | Nimble | Gold partner; web research through WebRouter | [nimbleway.com](https://www.nimbleway.com/) · [Docs](https://docs.nimbleway.com/) · [WebRouter](https://pypi.org/project/webrouter/) |
| | Cognee | Silver partner; optional, not used in this entry | [cognee.ai](https://www.cognee.ai) · [Docs](https://docs.cognee.ai/) |

Logos belong to their owners and are loaded from each organisation's own site.

### HackerSquad (organizer)

- [Event page](https://hackersquad.io/events/band-dark-factory-buildathon-san-francisco): speakers, sponsors and prize categories
- [Builder Guide: Start here](https://hackersquad.io/events/band-dark-factory-buildathon-san-francisco/resources): the challenge and setup steps
- [Builder Guide: Rules](https://hackersquad.io/events/band-dark-factory-buildathon-san-francisco/resources?tab=rules)
- [Builder Guide: Submission & judging](https://hackersquad.io/events/band-dark-factory-buildathon-san-francisco/resources?tab=submission): deadline, deliverables and rubric
- [Project help](https://hackersquad.io/builders/help): how the HackerSquad project form and "Submit for judging" work
- [Panel listing](https://hackersquad.io/events/ai-software-factories-in-the-enterprise-panel-discussion-with-band): "AI Software Factories in the Enterprise", 13 November, 5:30–8:00 PM PST
- [HackerSquad home](https://hackersquad.io)

### Event logistics

- [Luma event page](https://luma.com/band-ai-hacks-nov13-2026): tickets and host messages
- [AWS Builder Loft registration](https://events.builder.aws.com/M3KbYk): required for in-person entry

### Rules and kickoff package (BAND)

- [Participant guide](https://github.com/band-ai/sf-buildathon-2026/blob/main/docs/participant-guide.md): the authoritative rules, gates, rubric and submission steps
- [Kickoff repository](https://github.com/band-ai/sf-buildathon-2026): harness, specs and practice track
- [Dossier specs](https://github.com/band-ai/sf-buildathon-2026/tree/main/challenges/dossier/spec)
- [Mock web](https://github.com/band-ai/sf-buildathon-2026/blob/main/challenges/dossier/web/README.md): the local stand-in for the providers
- [Toy practice track](https://github.com/band-ai/sf-buildathon-2026/tree/main/challenges/toy): unscored, with sample mandates
- [Harness](https://github.com/band-ai/sf-buildathon-2026/tree/main/harness): `python -m harness`

### BAND

- [Band Desktop install and docs](https://docs.band.ai/band-desktop)
- [Band Desktop overview](https://www.band.ai/use-cases/band-desktop)
- [BAND console and account](https://app.band.ai/): where the room export is downloaded
- [BAND documentation](https://docs.band.ai/) ([index for agents](https://docs.band.ai/llms.txt))
- [Hacker guide](https://www.band.ai/hacker-guide)
- [BAND Discord](https://discord.com/invite/5YkNXmYfjk): Band Desktop and harness questions
- [Recap of the earlier Dark Factory hackathon](https://www.band.ai/blog/agentic-software-development-hackathons-recap): winners and what worked

### Nimble (web research provider)

- [WebRouter on PyPI](https://pypi.org/project/webrouter/) and [source](https://github.com/Nimbleway/webrouter): every provider call goes through this package
- [Nimble documentation](https://docs.nimbleway.com/)
- [Nimble](https://www.nimbleway.com/): account and API key

### Cognee (optional, unscored)

- [Cognee memory for BAND agents](https://www.cognee.ai/cognee-memory-for-band-agents)
- [BAND's post on agent memory](https://www.band.ai/blog/agents-that-talk-now-remember)
- [Cognee integrations repository](https://github.com/topoteretes/cognee-integrations)
- [Cognee documentation](https://docs.cognee.ai/)
