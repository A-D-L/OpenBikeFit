---
name: bike-fitting
description: Bike fitting knowledge for OpenBikeFit. Use when adding or changing fit profiles (approaches / schools of thought), target ranges, the symptom questionnaire, the advice rules (domain/advice.py), red flags or any text that tells a rider what to adjust.
---

# Bike fitting in OpenBikeFit

The reference is [docs/BIKEFITTING.md](../../../docs/BIKEFITTING.md) (literature synthesis, French). Read the section you touch before changing code or numbers.

## Where things live

| What | File |
| --- | --- |
| Approaches (schools) and target ranges | `engine/src/openbikefit/adapters/profiles/default_profiles.json` (`approach` block) |
| Approach model (evidence, basis, order, needs) | `engine/src/openbikefit/domain/fit.py` |
| Questionnaire values (zones, triggers, red flags) | `engine/src/openbikefit/domain/symptoms.py` |
| Knowledge base and reasoning | `engine/src/openbikefit/domain/advice.py` (`KNOWLEDGE`, `MOVES`, `advise`) |
| What an AI agent reads (MCP) | `engine/src/openbikefit/adapters/mcp/` (`server.py` instructions, `knowledge.py`), docs/AGENT.md |
| Interface texts | `apps/desktop/src/i18n/fr.json` → `fit.*` (a test checks every code has a text) |

## Rules that must not be broken

1. **Measurement decides the direction, the symptom chooses what to check.** A symptom never makes the engine raise or lower the saddle against the measured knee angle. Saddle moves that conflict and are not measured are dropped.
2. **Red flag → no position advice at all.** Only the referral text.
3. **One change at a time**, usual step sizes (`MOVES`), saddle height at most 10 mm per session, then a new recording.
4. **Never diagnose.** Causes are hypotheses: supported, not supported, contradicted or not checkable. The MCP server sends the safety rules to every agent; the interface itself gives no symptom-based advice (issue #71).
5. **Every rule carries its evidence level**: `S` study, `CR` clinical review or consensus, `PL` practitioner lore. Do not upgrade a level without a verified source; write the source in the profile's `sources` or in BIKEFITTING.md.
6. **Static vs dynamic.** Video measures while pedalling (dynamic). Static targets (Holmes 25-35°) must be converted (`basis: static_converted`, `static_offset_deg`) and shown as approximate.
7. **Below the quality threshold, nothing is checked** (`Measurement.reliable`), so no saddle direction is proposed.
8. **Agents never get video.** The MCP server shares numbers, the questionnaire and the advice only: no video, image or file path. A new MCP tool goes into `TOOLS` in `tests/integration/test_mcp.py`.

9. **Measures without a target stay without one** (`MEASURES_WITHOUT_TARGET`, BIKEFITTING.md §6): no colour, no verdict, no advice, until a study and a marker ground truth back a range.

## Adding a cause or a school

- New cause: add a `Cause` to the zone in `KNOWLEDGE`, with `supports` / `contradicts` checks on metrics the analysis produces, its `needs_view` when the side video cannot see it, and its evidence. Its code must read well on its own: the agent gets it as is. Add a unit test in `engine/tests/unit/test_advice.py`.
- New school: add a profile with an `approach` block (school, philosophy in French, evidence, basis, order of areas, needs). Explain where it differs in BIKEFITTING.md §2.
- Open conflicts (saddle tilt for low back; stance width for ITB): do not encode a rule before the user decides (CLAUDE.md, open decisions).
