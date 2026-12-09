import tempfile
import unittest
from pathlib import Path

from eco_telecom_search_index import SearchResult, TelecomSearchIndex


class TelecomSearchIndexTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.database = Path(self.temporary_directory.name) / "network.sqlite3"
        self.index = TelecomSearchIndex(self.database)
        self.index.index_asset(
            asset_id="router-01",
            name="North Exchange Router",
            asset_type="router",
            location="North exchange",
            manufacturer="Acme",
            tags=["core", "metro"],
        )
        self.index.index_asset(
            asset_id="fiber-02",
            name="Metro Fiber Segment",
            asset_type="fiber",
            location="North to Central",
            tags=["backhaul"],
        )
        self.index.index_incident(
            incident_id="inc-100",
            title="Packet loss at North Exchange",
            description="Intermittent congestion on the primary route",
            severity="critical",
            status="investigating",
            asset_ids=["router-01", "fiber-02"],
            tags=["packet-loss"],
        )
        self.index.index_link(
            link_id="link-01",
            source_asset_id="router-01",
            target_asset_id="fiber-02",
            link_type="fiber uplink",
            capacity_mbps=10000,
        )

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def test_search_ranks_title_and_exact_phrase_matches(self) -> None:
        results = self.index.search("North Exchange")

        self.assertTrue(all(isinstance(result, SearchResult) for result in results))
        self.assertEqual("asset", results[0].entity_type)
        self.assertEqual("router-01", results[0].entity_id)
        self.assertGreater(results[0].score, results[-1].score)
        self.assertIn("incident", {result.entity_type for result in results})
        self.assertIn("link", {result.entity_type for result in results})

    def test_filters_by_record_type_and_related_asset(self) -> None:
        incidents = self.index.search("router-01", entity_type="incident")
        links = self.index.search("router-01", entity_type="link")

        self.assertEqual(["inc-100"], [result.entity_id for result in incidents])
        self.assertEqual(["link-01"], [result.entity_id for result in links])
        self.assertEqual(
            ["router-01"],
            [result.entity_id for result in self.index.search("router-01", entity_type="asset")],
        )

    def test_index_persists_and_upsert_removes_old_terms(self) -> None:
        self.index.index_asset(
            asset_id="router-01",
            name="South Exchange Router",
            asset_type="router",
            location="South exchange",
        )
        reopened = TelecomSearchIndex(self.database)

        self.assertEqual([], reopened.search("North Exchange", entity_type="asset"))
        self.assertEqual(
            ["router-01"],
            [result.entity_id for result in reopened.search("South Exchange", entity_type="asset")],
        )

    def test_rejects_invalid_relationships_and_search_limits(self) -> None:
        with self.assertRaisesRegex(ValueError, "unknown asset_id"):
            self.index.index_incident(
                incident_id="bad-incident",
                title="Unknown asset",
                description="",
                severity="low",
                status="open",
                asset_ids=["missing"],
            )
        with self.assertRaisesRegex(ValueError, "different assets"):
            self.index.index_link(
                link_id="self-link",
                source_asset_id="router-01",
                target_asset_id="router-01",
                link_type="fiber",
                capacity_mbps=100,
            )
        with self.assertRaisesRegex(ValueError, "finite positive"):
            self.index.index_link(
                link_id="invalid-capacity",
                source_asset_id="router-01",
                target_asset_id="fiber-02",
                link_type="fiber",
                capacity_mbps=float("inf"),
            )
        with self.assertRaisesRegex(ValueError, "entity_type"):
            self.index.search("router", entity_type="customer")
        with self.assertRaisesRegex(ValueError, "limit"):
            self.index.search("router", limit=0)


if __name__ == "__main__":
    unittest.main()
