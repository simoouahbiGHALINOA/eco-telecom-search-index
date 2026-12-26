"""Search network assets, incidents, and links stored in a local SQLite index."""

from __future__ import annotations

import json
import math
import re
import sqlite3
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

_TOKEN = re.compile(r"[^\W_]+", re.UNICODE)
_ENTITY_TYPES = frozenset({"asset", "incident", "link"})


@dataclass(frozen=True, slots=True)
class SearchResult:
    """A ranked record returned by :class:`TelecomSearchIndex`."""

    entity_type: str
    entity_id: str
    title: str
    summary: str
    score: float


def _text(value: str, field: str, *, optional: bool = False) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{field} must be a string")
    value = value.strip()
    if not value and not optional:
        raise ValueError(f"{field} cannot be empty")
    return value


def _text_list(values: Sequence[str], field: str) -> list[str]:
    if isinstance(values, (str, bytes)):
        raise TypeError(f"{field} must be a sequence of strings")
    result = [_text(value, field) for value in values]
    if len(set(result)) != len(result):
        raise ValueError(f"{field} must not contain duplicates")
    return result


def _tokens(value: str) -> list[str]:
    return [match.group(0).casefold() for match in _TOKEN.finditer(value)]


def _count_terms(text: str, terms: set[str]) -> int:
    return sum(token in terms for token in _tokens(text))


class TelecomSearchIndex:
    """A persistent, ranked full-text index for telecom network records.

    Records are normalized into typed SQLite tables and mirrored into an FTS5
    virtual table. Ranking combines field-weighted term coverage, FTS relevance,
    and an exact-phrase boost. Writes are immediately searchable after commit.
    """

    def __init__(self, database: str | Path) -> None:
        self.database = str(database)
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS assets (
                    asset_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    asset_type TEXT NOT NULL,
                    location TEXT NOT NULL,
                    status TEXT NOT NULL,
                    manufacturer TEXT NOT NULL,
                    tags TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS incidents (
                    incident_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    description TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    status TEXT NOT NULL,
                    asset_ids TEXT NOT NULL,
                    tags TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS links (
                    link_id TEXT PRIMARY KEY,
                    source_asset_id TEXT NOT NULL REFERENCES assets(asset_id),
                    target_asset_id TEXT NOT NULL REFERENCES assets(asset_id),
                    link_type TEXT NOT NULL,
                    capacity_mbps REAL NOT NULL CHECK (capacity_mbps > 0),
                    status TEXT NOT NULL,
                    tags TEXT NOT NULL,
                    CHECK (source_asset_id <> target_asset_id)
                );
                CREATE TABLE IF NOT EXISTS documents (
                    rowid INTEGER PRIMARY KEY,
                    entity_type TEXT NOT NULL,
                    entity_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    body TEXT NOT NULL,
                    tags TEXT NOT NULL,
                    UNIQUE (entity_type, entity_id)
                );
                CREATE VIRTUAL TABLE IF NOT EXISTS search_fts USING fts5(
                    title, body, tags,
                    content='documents',
                    content_rowid='rowid',
                    tokenize='unicode61 remove_diacritics 2'
                );
                CREATE TRIGGER IF NOT EXISTS documents_ai AFTER INSERT ON documents BEGIN
                    INSERT INTO search_fts(rowid, title, body, tags)
                    VALUES (new.rowid, new.title, new.body, new.tags);
                END;
                CREATE TRIGGER IF NOT EXISTS documents_ad AFTER DELETE ON documents BEGIN
                    INSERT INTO search_fts(search_fts, rowid, title, body, tags)
                    VALUES ('delete', old.rowid, old.title, old.body, old.tags);
                END;
                CREATE TRIGGER IF NOT EXISTS documents_au AFTER UPDATE ON documents BEGIN
                    INSERT INTO search_fts(search_fts, rowid, title, body, tags)
                    VALUES ('delete', old.rowid, old.title, old.body, old.tags);
                    INSERT INTO search_fts(rowid, title, body, tags)
                    VALUES (new.rowid, new.title, new.body, new.tags);
                END;
                """
            )

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.database, timeout=5.0)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 5000")
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    @staticmethod
    def _tags(tags: Sequence[str]) -> list[str]:
        return _text_list(tags, "tags")

    def _upsert_document(
        self,
        connection: sqlite3.Connection,
        entity_type: str,
        entity_id: str,
        title: str,
        body: str,
        tags: Sequence[str],
    ) -> None:
        connection.execute(
            """
            INSERT INTO documents(entity_type, entity_id, title, body, tags)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(entity_type, entity_id) DO UPDATE SET
                title=excluded.title, body=excluded.body, tags=excluded.tags
            """,
            (
                entity_type,
                entity_id,
                title,
                body,
                " ".join(tags + [entity_id]),
            ),
        )

    def index_asset(
        self,
        *,
        asset_id: str,
        name: str,
        asset_type: str,
        location: str,
        status: str = "active",
        manufacturer: str = "",
        tags: Sequence[str] = (),
    ) -> None:
        """Insert or replace a network asset and update its searchable document."""
        asset_id = _text(asset_id, "asset_id")
        name = _text(name, "name")
        asset_type = _text(asset_type, "asset_type")
        location = _text(location, "location")
        status = _text(status, "status")
        manufacturer = _text(manufacturer, "manufacturer", optional=True)
        tags = self._tags(tags)
        body = " ".join(
            part for part in (asset_type, location, status, manufacturer) if part
        )
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO assets(asset_id, name, asset_type, location, status, manufacturer, tags)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(asset_id) DO UPDATE SET
                    name=excluded.name, asset_type=excluded.asset_type,
                    location=excluded.location, status=excluded.status,
                    manufacturer=excluded.manufacturer, tags=excluded.tags
                """,
                (
                    asset_id,
                    name,
                    asset_type,
                    location,
                    status,
                    manufacturer,
                    json.dumps(tags, ensure_ascii=False),
                ),
            )
            self._upsert_document(
                connection, "asset", asset_id, name, body, tags + [manufacturer]
            )

    def index_incident(
        self,
        *,
        incident_id: str,
        title: str,
        description: str,
        severity: str,
        status: str,
        asset_ids: Sequence[str] = (),
        tags: Sequence[str] = (),
    ) -> None:
        """Insert or replace an incident and its associated asset references."""
        incident_id = _text(incident_id, "incident_id")
        title = _text(title, "title")
        description = _text(description, "description", optional=True)
        severity = _text(severity, "severity")
        status = _text(status, "status")
        asset_ids = _text_list(asset_ids, "asset_ids")
        tags = self._tags(tags)
        body = " ".join(
            part for part in (description, severity, status, *asset_ids) if part
        )
        with self._connect() as connection:
            for asset_id in asset_ids:
                exists = connection.execute(
                    "SELECT 1 FROM assets WHERE asset_id = ?", (asset_id,)
                ).fetchone()
                if exists is None:
                    raise ValueError(f"unknown asset_id: {asset_id}")
            connection.execute(
                """
                INSERT INTO incidents(incident_id, title, description, severity, status, asset_ids, tags)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(incident_id) DO UPDATE SET
                    title=excluded.title, description=excluded.description,
                    severity=excluded.severity, status=excluded.status,
                    asset_ids=excluded.asset_ids, tags=excluded.tags
                """,
                (
                    incident_id,
                    title,
                    description,
                    severity,
                    status,
                    json.dumps(asset_ids),
                    json.dumps(tags, ensure_ascii=False),
                ),
            )
            self._upsert_document(
                connection, "incident", incident_id, title, body, tags + asset_ids
            )

    def index_link(
        self,
        *,
        link_id: str,
        source_asset_id: str,
        target_asset_id: str,
        link_type: str,
        capacity_mbps: float,
        status: str = "active",
        tags: Sequence[str] = (),
    ) -> None:
        """Insert or replace a directed network link between existing assets."""
        link_id = _text(link_id, "link_id")
        source_asset_id = _text(source_asset_id, "source_asset_id")
        target_asset_id = _text(target_asset_id, "target_asset_id")
        if source_asset_id == target_asset_id:
            raise ValueError("a link must connect two different assets")
        link_type = _text(link_type, "link_type")
        status = _text(status, "status")
        if isinstance(capacity_mbps, bool) or not isinstance(capacity_mbps, (int, float)):
            raise TypeError("capacity_mbps must be a number")
        try:
            capacity_mbps = float(capacity_mbps)
        except OverflowError as error:
            raise ValueError("capacity_mbps must be a finite positive number") from error
        if not math.isfinite(capacity_mbps) or capacity_mbps <= 0:
            raise ValueError("capacity_mbps must be a finite positive number")
        tags = self._tags(tags)
        with self._connect() as connection:
            assets = connection.execute(
                "SELECT asset_id, name FROM assets WHERE asset_id IN (?, ?)",
                (source_asset_id, target_asset_id),
            ).fetchall()
            if len(assets) != 2:
                raise ValueError("both link endpoints must be indexed assets")
            names = {row["asset_id"]: row["name"] for row in assets}
            body = " ".join(
                (
                    link_type,
                    source_asset_id,
                    names[source_asset_id],
                    target_asset_id,
                    names[target_asset_id],
                    f"{capacity_mbps:g} Mbps",
                    status,
                )
            )
            connection.execute(
                """
                INSERT INTO links(
                    link_id, source_asset_id, target_asset_id, link_type,
                    capacity_mbps, status, tags
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(link_id) DO UPDATE SET
                    source_asset_id=excluded.source_asset_id,
                    target_asset_id=excluded.target_asset_id,
                    link_type=excluded.link_type,
                    capacity_mbps=excluded.capacity_mbps,
                    status=excluded.status, tags=excluded.tags
                """,
                (
                    link_id,
                    source_asset_id,
                    target_asset_id,
                    link_type,
                    capacity_mbps,
                    status,
                    json.dumps(tags, ensure_ascii=False),
                ),
            )
            self._upsert_document(
                connection, "link", link_id, link_type, body, tags + [link_id]
            )

    def search(
        self,
        query: str,
        *,
        entity_type: str | None = None,
        limit: int = 20,
    ) -> list[SearchResult]:
        """Search indexed records with field-weighted, deterministic ranking."""
        query = _text(query, "query")
        terms = _tokens(query)
        if not terms:
            return []
        if entity_type is not None:
            entity_type = _text(entity_type, "entity_type")
            if entity_type not in _ENTITY_TYPES:
                raise ValueError(f"entity_type must be one of {sorted(_ENTITY_TYPES)}")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            raise ValueError("limit must be an integer between 1 and 100")
        unique_terms = list(dict.fromkeys(terms))
        match = " AND ".join(f'"{term}"' for term in unique_terms)
        sql = """
            SELECT d.entity_type, d.entity_id, d.title, d.body, d.tags,
                   bm25(search_fts, 7.0, 2.0, 1.0) AS relevance
            FROM search_fts
            JOIN documents AS d ON d.rowid = search_fts.rowid
            WHERE search_fts MATCH ?
        """
        parameters: list[object] = [match]
        if entity_type is not None:
            sql += " AND d.entity_type = ?"
            parameters.append(entity_type)
        with self._connect() as connection:
            rows = connection.execute(sql, parameters).fetchall()

        normalized_query = " ".join(terms)
        ranked: list[tuple[float, sqlite3.Row]] = []
        for row in rows:
            title_tokens = _tokens(row["title"])
            body_tokens = _tokens(row["body"])
            tag_tokens = _tokens(row["tags"])
            title_set, body_set, tag_set = (
                set(title_tokens),
                set(body_tokens),
                set(tag_tokens),
            )
            covered = sum(
                term in title_set or term in body_set or term in tag_set
                for term in unique_terms
            )
            score = (
                3.0 * sum(term in title_set for term in unique_terms)
                + sum(term in body_set for term in unique_terms)
                + 0.5 * sum(term in tag_set for term in unique_terms)
                + covered / len(unique_terms)
                + max(0.0, -float(row["relevance"])) * 0.1
            )
            for tokens, bonus in (
                (title_tokens, 3.0),
                (body_tokens, 1.0),
                (tag_tokens, 0.5),
            ):
                if normalized_query in " ".join(tokens):
                    score += bonus
            ranked.append((score, row))

        ranked.sort(key=lambda item: (-item[0], item[1]["entity_type"], item[1]["entity_id"]))
        return [
            SearchResult(
                entity_type=row["entity_type"],
                entity_id=row["entity_id"],
                title=row["title"],
                summary=row["body"][:240],
                score=round(score, 6),
            )
            for score, row in ranked[:limit]
        ]


__all__ = ["SearchResult", "TelecomSearchIndex"]
