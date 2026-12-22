# Architecture: Telecom Search Index

## Components

- `TelecomSearchIndex` owns the SQLite schema and indexing/search API.
- `assets`, `incidents`, and `links` hold typed operational records.
- `documents` stores normalized searchable text. SQLite triggers keep the
  external-content FTS5 index synchronized with each document insert, update,
  or delete.
- `SearchResult` is the immutable public representation returned to callers.

## Data flow and constraints

Indexing validates identifiers and required text before writing. Incident
asset references must exist. A link must reference two distinct, indexed
assets and have a finite positive capacity. Each upsert writes its typed row
and search document in the same SQLite transaction. SQLite foreign keys are
enabled on every connection.

FTS5 retrieves candidates from titles, descriptive text, and tags. Ranking
rewards title matches most, then descriptive text and tags, adds query-term
coverage and phrase boosts, and uses FTS relevance as a secondary signal.
Final tie-breaking by record type and ID makes result order reproducible.

## Operational boundaries

The database is local and can be copied or backed up using SQLite tools. The
package does not discover network topology, synchronize external systems, or
provide an HTTP service. Applications own ingestion cadence, authorization,
and backup policy.
