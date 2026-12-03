import copy
import json
import unittest

import validate_hearth_jobs as jobs


class HearthJobsVectorsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.vectors = json.loads(jobs.VECTORS.read_text())

    def test_vectors(self):
        self.assertEqual(jobs.main(), 0)

    def test_same_start_command_cannot_allocate_twice(self):
        case = self.vectors["commandCases"][0]
        store = jobs.CommandStore(case["initial"], case["allocations"], self.vectors["cutoverId"])
        first = store.execute(case["steps"][0]["command"])
        second = store.execute(case["steps"][1]["command"])
        self.assertEqual(first, second)
        self.assertEqual(len(store.jobs), 1)
        self.assertEqual(len(store.requests), 1)

    def test_command_id_cannot_change_payload(self):
        case = self.vectors["commandCases"][0]
        store = jobs.CommandStore(case["initial"], case["allocations"], self.vectors["cutoverId"])
        store.execute(case["steps"][0]["command"])
        before = store.snapshot()
        self.assertEqual(store.execute(case["steps"][2]["command"]), {
            "status": 409, "error": "command_id_conflict"
        })
        self.assertEqual(store.snapshot(), before)

    def test_retry_preserves_job_id_and_clears_old_progress(self):
        case = self.vectors["commandCases"][1]
        store = jobs.CommandStore(case["initial"], {}, self.vectors["cutoverId"])
        result = store.execute(case["steps"][0]["command"])
        self.assertEqual(result["result"], {"jobId": "job_retry", "attempt": 2})
        self.assertNotIn("progress", store.jobs["job_retry"])

    def test_cancel_one_request_does_not_cancel_shared_job(self):
        case = self.vectors["commandCases"][2]
        store = jobs.CommandStore(case["initial"], {}, self.vectors["cutoverId"])
        first = store.execute(case["steps"][0]["command"])
        self.assertEqual(first["result"]["cancelledJobIds"], [])
        self.assertEqual(store.jobs["job_shared"]["state"], "active")

    def test_conversion_is_one_time_and_drops_transient_state(self):
        conversion = self.vectors["conversion"]
        first = jobs.convert(conversion)
        second = jobs.convert(conversion)
        self.assertEqual(first, second)
        keys = set(jobs.walk_keys(first))
        self.assertTrue({"queued", "wanted", "active", "completed", "cancelled"} <= {
            job["state"] for job in first["jobs"]
        })
        self.assertFalse({"lease", "release", "race", "providerPoll", "progress"} & keys)

    def test_adoption_recovery_rejects_a_second_operation(self):
        with self.assertRaisesRegex(ValueError, "second_adoption_operation"):
            jobs.adoption_recovery(
                self.vectors["adoptionRecovery"],
                self.vectors["adoptionRecovery"]["rejectedSecondOperationId"],
            )

    def test_scheduler_authority_never_overlaps(self):
        authority = self.vectors["schedulerAuthority"]
        self.assertEqual([entry["phase"] for entry in authority], ["legacy", "freezing", "active"])
        self.assertFalse(any(
            entry["legacyScheduler"] and entry["hearthScheduler"] for entry in authority
        ))
        self.assertEqual(authority[1]["mutations"], "none")

    def test_shared_work_is_cancelled_only_after_last_reference(self):
        results = jobs.shared_work_results(self.vectors["sharedWorkCancellation"])
        self.assertFalse(results[0]["cancelProviderWork"])
        self.assertTrue(results[1]["cancelProviderWork"])

    def test_stale_web_and_native_have_distinct_recovery(self):
        cases = {case["name"]: case for case in self.vectors["compatibility"]}
        native = jobs.gate(cases["old native mutation requires an update"], 1)
        web = jobs.gate(cases["stale Web mutation reloads without replay"], 1)
        self.assertEqual(native["body"]["error"], "client_update_required")
        self.assertEqual(web["body"], {
            "error": "client_reload_required", "minimumClientGeneration": 1, "reload": True
        })

    def test_old_wanted_route_is_refused_even_for_current_client(self):
        case = next(
            case for case in self.vectors["compatibility"]
            if case["name"] == "a current wanted replacement is retired"
        )
        self.assertEqual(jobs.gate(case, 1)["status"], 410)

    def test_actions_are_exact_not_inferred_from_progress(self):
        invalid = copy.deepcopy(self.vectors["recordCases"][2])
        invalid["actions"] = ["retry", "cancel"]
        with self.assertRaisesRegex(ValueError, "invalid_hearth_jobs"):
            jobs.validate_job(invalid)


if __name__ == "__main__":
    unittest.main()
