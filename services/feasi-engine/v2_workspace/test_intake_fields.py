"""Synthetic sidecar integration, including a third industry installed in a temp dir."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from . import intake_fields, packs
from .intake import parse_source


class IntakeProfileTests(unittest.TestCase):
    def test_new_pack_with_literal_aliases_and_units(self):
        # A tiny warehouse pack uses the same calculation as a production park,
        # but has its own field, labels, quantity units and extraction policy.
        pack = packs.load_pack("demo-park")
        pack.update(id="test-warehouse", title="合成仓储")
        pack["fields"]["capacity"] = {
            "label": "额定储量",
            "unit": "吨",
            "integer": False,
            "places": 2,
            "min": 0.01,
            "max": 500000,
        }
        pack["sections"][0]["fields"].append("capacity")
        config = {
            "version": pack["version"],
            "units": {"吨": {"1": ["吨", "t"], "10000": ["万吨"]}},
            "fields": {
                "capacity": {
                    "unit": "吨",
                    "type": "decimal",
                    "aliases": ["额定储量", "储量(干重)"],
                },
            },
        }
        with TemporaryDirectory() as directory, patch.object(
            packs, "_DIR", Path(directory)
        ):
            root = Path(directory)
            (root / "test-warehouse.json").write_text(json.dumps(pack), "utf-8")
            source = root / "intake"
            source.mkdir()
            file = source / "test-warehouse.json"
            file.write_text(json.dumps(config), "utf-8")
            profiles, units = intake_fields._load_profiles(source)
            with patch.multiple(intake_fields, _PROFILES=profiles, _UNIT=units):
                text = "储量(干重) ０.２ 万吨；额定储量 32.5 T；储量干重3吨；厂房数量12栋；原学校24班。"
                parsed = parse_source("容量.txt", text.encode(), pack_id=pack["id"])
                self.assertEqual(
                    [
                        (c["field"], c["value"], c["unit"], c["raw"], c["conflict"])
                        for c in parsed["candidates"]
                    ],
                    [
                        ("capacity", 2000, "吨", "０.２ 万吨", True),
                        ("capacity", 32.5, "吨", "32.5 T", True),
                    ],
                )
                self.assertEqual(intake_fields._unit_value("capacity", "万吨", 2), 20000)
                cells = [
                    dict(
                        id="h",
                        text="额定储量(万吨)",
                        table_id="t",
                        cells=[dict(column=1, value="额定储量(万吨)", ref="A1", start=0)],
                    ),
                    dict(
                        id="v",
                        text="0.6",
                        table_id="t",
                        cells=[dict(column=1, value="0.6", ref="A2", start=0)],
                    ),
                ]
                (value,) = intake_fields.candidates(cells, [], pack["id"])
                self.assertEqual(
                    (value["header_anchor"], value["cell"], value["value"]),
                    ("h", "A2", 6000),
                )
            for changes in (
                {"unit": "公斤"},
                {"type": "integer"},
                {"type": "expression"},
            ):
                invalid = json.loads(json.dumps(config))
                invalid["fields"]["capacity"].update(changes)
                file.write_text(json.dumps(invalid), "utf-8")
                with self.subTest(changes=changes), self.assertRaises(ValueError):
                    intake_fields._load_profiles(source)

    def test_only_selected_profile_and_no_default_fallback(self):
        text = "4栋标准厂房；出租率0％；厂房建安单价3200元/㎡；单价为3500元/平方米；办学规模22班。"
        for pack, expected in [
            ("edu-school", [("price", 3500), ("classes", 22)]),
            (
                "demo-park",
                [
                    ("buildings", 4),
                    ("occupancy", 0),
                    ("unit_cost", 3200),
                    ("unit_cost", 3500),
                ],
            ),
            ("missing", []),
        ]:
            data = parse_source("口径.txt", text.encode(), pack_id=pack)
            self.assertEqual(
                [(c["field"], c["value"]) for c in data["candidates"]], expected
            )
            if not expected:
                self.assertTrue(data["warnings"])
