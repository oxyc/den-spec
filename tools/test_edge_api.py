import json
import unittest

import validate_edge_api as edge


def table():
    return json.loads(edge.VECTORS.read_text())


def wire():
    return edge.WIRE.read_text()


class EdgeApiTests(unittest.TestCase):
    def test_edge_api_v1(self):
        self.assertEqual(edge.main(), 0)

    def test_an_error_code_section_7_lacks_is_reported(self):
        broken = table()
        broken["routes"][0]["errors"] = ["config_on_fire"]
        self.assertTrue(any("config_on_fire" in e for e in edge.check_table(broken, wire())))

    def test_an_error_whose_status_the_route_omits_is_reported(self):
        broken = table()
        grants = next(r for r in broken["routes"] if r["path"] == "/grant/addons")
        grants["statuses"].remove(410)
        self.assertTrue(any("grant_expired" in e for e in edge.check_table(broken, wire())))

    def test_a_route_the_wire_file_never_names_is_reported(self):
        broken = table()
        broken["routes"].append(dict(broken["routes"][0], path="/secret/route"))
        self.assertTrue(any("/secret/route" in e for e in edge.check_table(broken, wire())))

    def test_a_code_no_route_answers_is_reported(self):
        broken = table()
        for route in broken["routes"]:
            route["errors"] = [code for code in route["errors"] if code != "relay_busy"]
        self.assertTrue(any("relay_busy" in e for e in edge.check_table(broken, wire())))

    def test_the_unknown_member_rule_is_one_of_two(self):
        broken = table()
        beacon = next(r for r in broken["routes"] if r["path"] == "/playback/route")
        beacon["unknownMembers"] = "sometimes"
        self.assertTrue(any("unknownMembers" in e for e in edge.check_table(broken, wire())))


if __name__ == "__main__":
    unittest.main()
