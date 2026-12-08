# Architecture

## Purpose

A local inverted-index search engine with ranking, indexing, and exact-match verification.

## Domain

The service is scoped to telecommunications operations circuits and service-event records.

## Persistence

Records use SQLite and immutable digest-linked event rows. Verification recomputes every digest in sequence order.

## Boundaries

External systems, identity providers, distributed transactions, and cloud hosting are intentionally not included.
