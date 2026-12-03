import copy
import json
import unittest

import validate_hearth_jobs as jobs


class HearthJobsVectorsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.vectors = json.loads(jobs.VECTORS.read_text())
        cls.commands = {case["name"]: case for case in cls.vectors["commandCases"]}

    def test_vectors(self):
        self.assertEqual(jobs.main(), 0)

    def test_same_start_command_cannot_allocate_twice(self):
        case = self.commands["a lost start response replays the same durable records"]
        store = jobs.CommandStore(case["initial"], case["allocations"], self.vectors["cutoverId"])
        first = store.execute(case["steps"][0]["command"])
        second = store.execute(case["steps"][1]["command"])
        self.assertEqual(first, second)
        self.assertEqual(len(store.jobs), 1)
        self.assertEqual(len(store.requests), 1)

    def test_command_id_cannot_change_payload(self):
        case = self.commands["a lost start response replays the same durable records"]
        store = jobs.CommandStore(case["initial"], case["allocations"], self.vectors["cutoverId"])
        store.execute(case["steps"][0]["command"])
        before = store.snapshot()
        self.assertEqual(store.execute(case["steps"][2]["command"]), {
            "status": 409, "error": "command_id_conflict"
        })
        self.assertEqual(store.snapshot(), before)

    def test_retry_preserves_job_id_and_clears_old_progress(self):
        case = self.commands["retry keeps the job id and advances one attempt once"]
        store = jobs.CommandStore(case["initial"], {}, self.vectors["cutoverId"])
        result = store.execute(case["steps"][0]["command"])
        self.assertEqual(result["result"], {"jobId": "job_retry", "attempt": 2})
        self.assertNotIn("progress", store.jobs["job_retry"])

    def test_cancel_one_request_does_not_cancel_shared_job(self):
        case = self.commands["cancel removes one request reference but a shared job continues"]
        store = jobs.CommandStore(case["initial"], {}, self.vectors["cutoverId"])
        first = store.execute(case["steps"][0]["command"])
        self.assertEqual(first["result"]["cancelledJobIds"], [])
        self.assertEqual(store.jobs["job_shared"]["state"], "active")

    def test_season_start_allocates_per_episode_once(self):
        case = self.commands["a season start creates durable per-episode intent and replays once"]
        store = jobs.CommandStore(case["initial"], case["allocations"], self.vectors["cutoverId"])
        self.assertEqual(store.execute(case["steps"][0]["command"]), case["steps"][0]["expected"])
        self.assertEqual(store.execute(case["steps"][1]["command"]), case["steps"][1]["expected"])
        self.assertEqual(len(store.requests), 1)
        self.assertEqual(len(store.references), 3)
        self.assertEqual(len(store.jobs), 3)

    def test_whole_request_cancel_keeps_completed_season_history(self):
        case = self.commands["a whole-season cancel preserves completed history and replays once"]
        store = jobs.CommandStore(case["initial"], {}, self.vectors["cutoverId"])
        first = store.execute(case["steps"][0]["command"])
        second = store.execute(case["steps"][1]["command"])
        self.assertEqual(first, second)
        self.assertEqual(store.references["ref_cancel_s1"]["status"], "completed")
        self.assertEqual(store.references["ref_cancel_s2"]["status"], "cancelled")

    def test_season_child_retry_is_idempotent(self):
        case = self.commands["a failed season child retries once without replacing season intent"]
        store = jobs.CommandStore(case["initial"], {}, self.vectors["cutoverId"])
        self.assertEqual(store.execute(case["steps"][0]["command"]), case["steps"][0]["expected"])
        self.assertEqual(store.execute(case["steps"][1]["command"]), case["steps"][1]["expected"])
        self.assertEqual(store.jobs["job_retry_s2"]["attempt"], 3)
        self.assertEqual(store.requests["req_retry_season"]["status"], "active")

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

    def test_reordered_snapshot_replays_the_same_graph_and_receipt_hash(self):
        conversion = self.vectors["conversion"]
        first = jobs.convert(conversion)
        reordered = copy.deepcopy(conversion)
        reordered["legacyRows"].reverse()
        replayed = jobs.convert(reordered)
        self.assertEqual(
            replayed["marker"]["conversion"]["receiptHash"],
            first["marker"]["conversion"]["receiptHash"],
        )
        self.assertEqual(replayed, first)

    def test_conversion_crash_rolls_forward_then_returns_stored_receipts(self):
        vector = self.vectors["conversionRecovery"]
        results = jobs.conversion_recovery_results(vector, self.vectors["conversion"])
        self.assertEqual(results, [step["expected"] for step in vector["steps"]])
        self.assertEqual(results[0]["requestIds"], results[2]["requestIds"])
        self.assertEqual(results[0]["workIds"], results[2]["workIds"])
        self.assertFalse(results[-1]["allocatedThisStep"])

    def test_conversion_groups_one_legacy_release_into_one_neutral_work_operation(self):
        converted = jobs.convert(self.vectors["conversion"])
        receipts = {receipt["sourceName"]: receipt for receipt in converted["migrationReceipts"]}
        one = receipts["download:tv:1399:2:1"]
        three = receipts["download:tv:1399:2:3"]
        self.assertEqual(one["workId"], three["workId"])
        self.assertNotEqual(one["workReferenceId"], three["workReferenceId"])
        self.assertEqual(one["adoptionId"], three["adoptionId"])
        self.assertEqual(sum(adoption["workId"] == one["workId"] for adoption in converted["adoptions"]), 1)
        self.assertNotIn("season-pack", json.dumps(converted, sort_keys=True))

    def test_migrated_shared_release_cancels_only_after_its_last_owner(self):
        converted = jobs.convert(self.vectors["conversion"])
        vector = self.vectors["migrationSharedReleaseCancellation"]
        results = jobs.migration_shared_work_results(vector, converted)
        self.assertFalse(results[0]["cancelProviderWork"])
        self.assertTrue(results[1]["cancelProviderWork"])

    def test_adoption_recovery_rejects_a_second_operation(self):
        with self.assertRaisesRegex(ValueError, "second_adoption_operation"):
            jobs.adoption_recovery(
                self.vectors["adoptionRecovery"],
                self.vectors["adoptionRecovery"]["rejectedSecondOperationId"],
            )

    def test_adoption_replay_returns_the_stored_response(self):
        recovered = jobs.adoption_recovery(self.vectors["adoptionRecovery"])
        self.assertEqual(recovered["state"], "consumed")
        self.assertEqual(recovered["response"], {
            "decision": "adopted", "providerOperationId": "provider-op-pack"
        })

    def test_legacy_tv_rows_convert_to_direct_episode_requests(self):
        converted = jobs.convert(self.vectors["conversion"])
        vector = self.vectors["directEpisodeConversion"]
        requests = [
            request for request in converted["requests"]
            if request["target"]["ref"].startswith("legacy-content:tv:")
        ]
        self.assertEqual(len(requests), 3)
        self.assertTrue(all(request["kind"] == "episode" for request in requests))
        receipt = next(
            receipt for receipt in converted["migrationReceipts"]
            if receipt["sourceName"] == vector["sourceName"]
        )
        direct = next(request for request in requests if request["requestId"] == receipt["requestId"])
        self.assertEqual(direct["kind"], vector["expectedKind"])
        self.assertEqual(sum(
            reference["requestId"] == direct["requestId"]
            for reference in converted["references"]
        ), vector["expectedReferenceCount"])
        store = jobs.CommandStore(
            {key: converted[key] for key in ("requests", "references", "jobs")},
            {}, self.vectors["cutoverId"],
        )
        event = copy.deepcopy(self.vectors["seasonExpansion"]["event"])
        event["requestId"] = direct["requestId"]
        with self.assertRaisesRegex(ValueError, vector["appendError"]):
            store.append_episode(event)

    def test_explicit_season_request_can_append_discovered_episode_once(self):
        vector = self.vectors["seasonExpansion"]
        case = self.commands[vector["commandCase"]]
        store = jobs.CommandStore(case["initial"], case["allocations"], self.vectors["cutoverId"])
        store.execute(case["steps"][0]["command"])
        self.assertEqual(store.append_episode(vector["event"]), vector["expected"])
        self.assertEqual(store.append_episode(vector["event"]), vector["expected"])
        self.assertEqual(list(store.references), vector["finalReferenceIds"])

    def test_scheduler_authority_never_overlaps(self):
        authority = self.vectors["schedulerAuthority"]
        self.assertEqual([entry["phase"] for entry in authority], ["legacy", "freezing", "active"])
        self.assertFalse(any(
            entry["legacyScheduler"] and entry["hearthScheduler"] for entry in authority
        ))
        self.assertEqual(authority[1]["mutations"], "none")

    def test_fence_acknowledgements_survive_restart_before_activation(self):
        vector = self.vectors["legacyFenceTransitions"]
        results = jobs.fence_results(vector, self.vectors["conversion"])
        self.assertEqual(results, [step["expected"] for step in vector["steps"]])
        self.assertNotIn("minimumClientGeneration", results[-2]["marker"])
        self.assertEqual(results[-1]["marker"], self.vectors["conversion"]["expected"]["marker"])

    def test_conversion_commit_waits_for_both_fences(self):
        vector = self.vectors["legacyFencePrematureActivation"]
        with self.assertRaisesRegex(ValueError, vector["steps"][-1]["expectedError"]):
            jobs.fence_results(vector, self.vectors["conversion"])

    def test_hearth_cannot_activate_after_fences_without_conversion(self):
        vector = self.vectors["legacyFenceUncommittedActivation"]
        with self.assertRaisesRegex(ValueError, vector["steps"][-1]["expectedError"]):
            jobs.fence_results(vector, self.vectors["conversion"])

    def test_shared_work_is_cancelled_only_after_last_reference(self):
        vector = self.vectors["sharedWorkCancellation"]
        results = jobs.shared_work_results(vector)
        self.assertEqual(len({item["requestId"] for item in vector["requests"]}), 1)
        self.assertEqual(len({item["jobId"] for item in vector["requests"]}), 2)
        self.assertFalse(results[0]["cancelProviderWork"])
        self.assertTrue(results[1]["cancelProviderWork"])

    def test_playback_owner_defers_job_and_provider_cancellation(self):
        vector = self.vectors["playbackOwnershipCancellation"]
        results = jobs.ownership_results(vector)
        self.assertEqual(results, [event["expected"] for event in vector["events"]])
        self.assertEqual(results[0]["jobState"], "active")
        self.assertFalse(results[2]["cancelProviderWork"])
        self.assertTrue(results[-1]["cancelProviderWork"])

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
