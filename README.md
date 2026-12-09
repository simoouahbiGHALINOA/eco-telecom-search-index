# ECO Telecom Search Index

A Python 3.11+ library and CLI for indexing and searching telecommunications
network assets, service incidents, and links. Records are stored in SQLite and
searched with FTS5 using deterministic, field-weighted ranking.

## Install

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
```

## Index and search

```python
from eco_telecom_search_index import TelecomSearchIndex

index = TelecomSearchIndex("network.sqlite3")
index.index_asset(
    asset_id="router-01",
    name="North Exchange Router",
    asset_type="router",
    location="North exchange",
    manufacturer="Acme",
    tags=["core", "metro"],
)
index.index_incident(
    incident_id="incident-100",
    title="Packet loss at North Exchange",
    description="Intermittent congestion on the primary route",
    severity="critical",
    status="investigating",
    asset_ids=["router-01"],
)
for result in index.search("North Exchange packet loss"):
    print(result.entity_type, result.entity_id, result.score, result.title)
```

Assets, incidents, and links have separate validated SQLite tables. Re-indexing
an ID updates the record and its FTS document in one transaction. Incidents
must refer to indexed assets; links must connect two different indexed assets.
Search accepts optional `entity_type` and a result `limit`.

The CLI searches an existing database:

```powershell
eco-telecom-search-index --database network.sqlite3 "North Exchange" --type asset
```

## Development checks

```powershell
ruff check .
python -m unittest discover -s tests -v
python -m compileall -q src tests
python -m build
```

## Architecture and hosted docs

See [`docs/architecture.md`](docs/architecture.md) for indexing and ranking
details. The project documentation is published from `docs/` through GitHub
Pages.
