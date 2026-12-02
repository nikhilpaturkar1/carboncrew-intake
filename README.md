# CarbonCrew Intake Coordinator (`my_first_flow`)

First agent in the CarbonCrew pipeline. It takes an organization's answers to the
intake interview and returns **one validated `IntakeOutput` JSON object**: an
Organization Profile, the Scope 1 & 2 emission sources it actually has, a Data
Requirements List for the Data Collector (documents, unit and scope per source),
open questions for every unknown, and `ready_for_collection`.

It does **not** calculate emissions. Scope 3 is out of scope and is never requested.

## Decisions (spec round, recorded)

| Question | Answer |
|---|---|
| What the flow does | CarbonCrew Intake Coordinator (spec pasted by the user, implemented as written except where noted below) |
| How the interview gets its answers | **Answers as input.** The spec's `human_input=True` only works in a local terminal, so the flow takes the answers as inputs and returns `open_questions`; answer them in a re-run via `follow_up_answers`. |
| LLM | **`anthropic/claude-sonnet-5-5`** (set as `MODEL`) |
| Apps / integrations | **None.** The JSON is returned only as the flow/API result (spec v0) |
| Test writes | **None (dry run).** The flow has no side effects |

## Inputs

| Input | Required | Default | Description |
|---|---|---|---|
| `intake_answers` | yes | none | The org's answers to the interview fields: legal name, country, region, reporting period, sector, employees, sites, heating per site, other on-site fuel, vehicles (count + fuel), purchased electricity (+ green tariff), steam/cooling, which bills/records exist. Free text or Q&A. |
| `follow_up_answers` | no | `""` | Answers to a previous run's `open_questions`; they override `intake_answers`. |
| `reporting_period` | no | `""` | Override: `YYYY` or `YYYY-MM-DD/YYYY-MM-DD`. Empty means it's read from the answers. |

Test values live in `TEST_INPUTS` in `src/my_first_flow/main.py` (a two-site UK bakery with gas, a heat pump, diesel vans, an EV, a green tariff, an unsure generator, and Scope 3 distractors).

## How it works

```
validate_inputs (code)  ->  run_intake (IntakeCrew: 1 agent)  ->  finalize (code)  ->  IntakeOutput JSON
```

- **Agent judges:** which sources exist, which documents to ask for, what is unknown.
- **Code decides** (`rules.py`), so these rules always hold whatever the model says:
  - only the Scope 1/2 category catalog is allowed, and anything else (Scope 3) is dropped;
  - scope is fixed by category, and requirement scope matches source scope;
  - `expected_unit` must be valid for the category (electricity/heat → kWh, liquid fuel → liters, vehicles liters/km), and invalid units are replaced;
  - requirements exist only for confirmed sources, and unconfirmed sources become open questions (never silently dropped);
  - `ready_for_collection` is computed: legal name, country, region and period are known, every present source has a required requirement, and there are no open questions.
- **Guardrail** (`intake_guardrail`) sends the agent back (max 2 retries) for an uncatalogued category, a present source without a requirement, a dangling `source_id`, or duplicate ids.
- **`RepairingConverter`** repairs fenced, truncated or trailing-comma JSON locally (json_repair) before falling back to crewai's LLM re-format, so it doesn't raise.
- Every LLM is built in `llms.py` from `INTAKE_MODEL` or `MODEL`, with `timeout` (`LLM_TIMEOUT_SECONDS`, default 120) and `max_retries`.

## Models

| Agent | Model | Env override |
|---|---|---|
| Intake Coordinator | `anthropic/claude-sonnet-5-5` | `INTAKE_MODEL` |

## Run locally

```bash
cp .env.example .env   # then set ANTHROPIC_API_KEY (or export it in the shell)
crewai install
crewai run             # runs TEST_INPUTS and prints the IntakeOutput JSON
uv run kickoff '{"intake_answers": "...", "reporting_period": "2025"}'
uv run pytest -q       # offline tests (stub LLM, no key)
crewai flow plot
```

## Evaluate

```bash
crewai eval            # traces a run, grades it against eval.jsonc on CrewAI AMP
```

`eval.jsonc` holds this project's criteria. Don't loosen them to make a run pass.

## Deploy (CrewAI AMP)

```bash
crewai login
crewai deploy validate
crewai deploy create -y      # first time; later: crewai deploy push
crewai deploy status
```

Kick off the deployment with `POST /kickoff {"inputs": {...}}` and poll `GET /status/{kickoff_id}`. The bearer token is on the deployment's Status tab, so keep it out of `.env`.

## Extending

- Add the Data Collector as a second crew/step that consumes `intake_output.data_requirements`.
- Add the spec's `region_factor_lookup` tool before `ready_for_collection` is set.
- Hand the JSON off through an AMP integration (Sheets/Notion/Slack) in a code step that returns the IDs it wrote and raises if one is missing.
