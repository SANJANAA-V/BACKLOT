# BACKLOT

The intelligence layer behind product returns and recovery.

![tests](https://github.com/SANJANAA-V/BACKLOT/actions/workflows/tests.yml/badge.svg)

BACKLOT is an event-driven system that reconstructs an e-commerce return's journey from independent services, finds inconsistencies in the evidence, and recommends a product-recovery action for a human reviewer. It never accuses anyone of fraud and never makes a final decision on its own.

Live demo: [https://backlot.streamlit.app/](https://backlot.streamlit.app/)

All data is synthetic, and image analysis in the demo is simulated.

## Why this exists

Return evidence lives in separate systems: orders, pickup scans, parcel weight, photos, warehouse inspection. It is often incomplete, duplicated, late or contradictory. A reviewer needs the evidence assembled, discrepancies explained with caveats, and an auditable recommendation. BACKLOT does that assembly.

## Highlights

- Verified run: 1,740 events (including 20 deliberate duplicates) were replayed through a Redpanda (Kafka-compatible) broker, twice. The Postgres idempotency ledger held at 1,720 DONE rows with no duplicates, and the 20 duplicate deliveries were detected and ignored.
- Per-return ordering through partitioning by return_id, idempotent consumers, bounded retries with exponential backoff and a dead-letter topic.
- Reconciliation engine that detects missing, duplicate, delayed and out-of-sequence events, weight and identifier mismatches, and condition conflicts. Every finding carries severity, confidence and the IDs of the events behind it.
- Redis cache for each return's reconciliation snapshot, refreshed by the evidence worker on every new event, with automatic fallback to Postgres if Redis is slow or down.
- Risk score (scikit-learn) benchmarked against a rule-based baseline, with leakage controls and a shuffled-label sanity test.
- Policy RAG over versioned sample policies, plus an evidence-grounded investigation report. The demo uses a deterministic report generator; an optional Anthropic API adapter is included (tested with mocks) and its output is validated against the evidence before use.
- Decision engine (RESALE, REFURBISH, REPAIR, LIQUIDATE, RECYCLE, HUMAN_REVIEW) with a rule trace, a Streamlit review UI and an append-only audit history.
- 120 automated tests run on every push through GitHub Actions.

## Architecture

Source services POST a ReturnEvent to the gateway, which returns 422 if invalid, 503 if the bus is down, and 202 if accepted. The event is published to the return-events topic keyed by return_id. The evidence worker consumes it: check the ledger for duplicates, store the event, recompute the return's reconciliation snapshot, and refresh the Redis cache. Failures retry with exponential backoff and then go to return-events.dlq. Offsets are committed after processing. Calling POST /returns/{id}/investigate runs reconciliation, risk, vision, decision and the report, writing an audit entry at each step. Diagrams are in diagrams/ and docs/event-flow.md.

## Design decisions

- Partition by return_id: all events for one return land on the same partition, so they are processed in order.
- Commit offsets after processing: a crash causes redelivery, never loss, so consumers must be idempotent. The Postgres ledger enforces that.
- Dead-letter topic: a poison message must not block the partition, so after bounded retries it is parked for inspection.
- Redis cache with Postgres fallback: reads are fast, and a cache outage degrades speed, not correctness. The API fills the cache only if the key is absent, so a slow reader can never overwrite a newer snapshot written by the worker.
- Optional LLM output is validated against the evidence and falls back to a deterministic report, so the system works without an API key or during an API outage.
- A human always makes the final decision, and decisions stay auditable.

## Tech stack

Python, FastAPI, Pydantic, SQLAlchemy, PostgreSQL, Redpanda (Kafka-compatible, via confluent-kafka), Redis, scikit-learn, httpx, Streamlit, Docker Compose, GitHub Actions.

## Quick start (no Docker, no API keys)

- `pip install -r requirements.txt`
- `make train` trains the risk model and writes docs/evaluation.md
- `make test` runs the test suite
- `make demo` launches the Streamlit demo with 10 synthetic cases

The demo uses an in-memory database and does not need Kafka, Postgres or Redis.

## Full stack with Docker Compose

- `cp .env.example .env` (optionally set ANTHROPIC_API_KEY to enable LLM reports)
- `make up` starts Redpanda, Postgres, Redis, gateway, evidence worker, API and UI
- `python -m scripts.generate_data`
- `python -m scripts.replay_events --gateway http://localhost:8000`

UI is at http://localhost:8501, API docs at http://localhost:8001/docs, gateway docs at http://localhost:8000/docs.

## Demo walkthrough

Run `make demo` and open R-00002 (wrong product), then click Run investigation. You get an IDENTIFIER_MISMATCH finding (HIGH severity, MEDIUM confidence), a flagged risk score and a HUMAN_REVIEW recommendation. Open the tabs for Timeline and evidence graph, Findings, Image evidence, Policies, Report, Decision with rule trace, and Audit, then record a reviewer decision. Compare with R-00001 (normal return), which gets a resale or refurbish recommendation with no review needed.

## Sample output

For R-00007 (conflicting condition), the system recommends HUMAN_REVIEW with human review required. The top finding is CONDITION_CONFLICT (HIGH severity, MEDIUM confidence): the customer reported "unopened" but the warehouse observed "used_with_damage". The image comparison also notes damage visible in the warehouse photo but not in the customer photo.

## API

GET /returns, GET /returns/{id}/reconciliation (add ?live=true to bypass the cache), GET /returns/{id}/risk, POST /risk/score, POST /returns/{id}/investigate, GET /returns/{id}/investigation, GET /returns/{id}/audit, POST /returns/{id}/review.

## ML methodology

One row per return, stratified 60/20/20 split, scaler inside the pipeline, model and threshold chosen on validation only, test set scored once, balanced class weights. Reported metrics are precision, recall, F1, PR-AUC and a confusion matrix. Full details are in docs/ml-methodology.md and docs/evaluation.md.

## Reliability

Idempotent consumers, bounded retries, a dead-letter topic, redelivery after crashes, and graceful degradation when vision, the LLM or Redis is unavailable. See docs/failure-handling.md.

## Scope and next steps

BACKLOT is a learning and portfolio project built on synthetic data, so its metrics describe the simulation and not real-world performance. Image analysis in the demo is simulated. The live Anthropic adapter has been tested with mocks only; it has not been run against the live API. Natural next steps: real image evaluation, authentication and rate limiting, a DLQ replay tool, event-driven investigation chaining, load testing and calibrated models on real labelled data.

## Tests

`make test` runs 120 tests covering schemas, duplicates, idempotency, out-of-order events, reconciliation, caching, risk inference, RAG, LLM validation and fallback, decision rules, API endpoints, retries and DLQ, vision failures, and the Streamlit app. One real-Kafka integration test runs only when BACKLOT_KAFKA_IT=1 and a broker is available.
License: MIT.
