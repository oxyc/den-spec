import copy
import unittest

import validate_playback_receipts as receipts


class PlaybackReceiptV2Tests(unittest.TestCase):
    def setUp(self):
        self.vectors = receipts.strict_json_loads(receipts.VECTORS.read_text())
        self.authority = self.vectors["derivation"]["authority"]
        self.fixture = self.vectors["proofs"][0]

    def test_committed_vectors_validate(self):
        receipts.validate()

    def test_exact_wrapper_accepts_and_every_bound_field_changes_the_proof(self):
        operation = self.fixture["operation"]
        wrapper = {"authority": self.authority, "operation": operation, "proof": self.fixture["proof"]}
        receipts.validate_wrapper(wrapper, operation["household"], operation["issuedAt"])
        mutations = {
            "household": "f" * 32,
            "route": "e" * 32,
            "binding": "d" * 32,
            "generation": 2,
            "issuedAt": operation["issuedAt"] + 1,
            "nonce": "c" * 32,
            "op": "drain",
        }
        for field, value in mutations.items():
            changed = copy.deepcopy(wrapper)
            changed["operation"][field] = value
            if field == "op":
                changed["operation"].pop("generation")
            with self.assertRaises(ValueError, msg=field):
                receipts.validate_wrapper(changed, operation["household"], operation["issuedAt"])

    def test_wrong_authority_member_time_and_unknown_fields_fail_closed(self):
        operation = self.fixture["operation"]
        wrapper = {"authority": self.authority, "operation": operation, "proof": self.fixture["proof"]}
        wrong = copy.deepcopy(wrapper)
        wrong["authority"] = "_" * 43
        with self.assertRaises(ValueError):
            receipts.validate_wrapper(wrong, operation["household"], operation["issuedAt"])
        with self.assertRaisesRegex(ValueError, "not_a_member"):
            receipts.validate_wrapper(wrapper, "f" * 32, operation["issuedAt"])
        with self.assertRaisesRegex(ValueError, "stale_proof"):
            receipts.validate_wrapper(wrapper, operation["household"], operation["issuedAt"] + 300_001)
        extra = copy.deepcopy(wrapper)
        extra["operation"]["profile"] = "owner"
        with self.assertRaisesRegex(ValueError, "invalid_operation_fields"):
            receipts.validate_wrapper(extra, operation["household"], operation["issuedAt"])

    def test_owner_kid_visitor_replacement_deletion_rotation_and_activation_cases(self):
        decisions = (
            ("authorityCases", receipts.authority_outcome),
            ("lifecycleCases", receipts.lifecycle_outcome),
            ("activationCases", receipts.activation_outcome),
        )
        for group, decide in decisions:
            for case in self.vectors[group]:
                with self.subTest(case=case["name"]):
                    self.assertEqual(decide(case), case["expected"])

    def test_exact_aad_and_plaintext_bind_every_route_member(self):
        envelope = self.vectors["envelope"]
        self.assertEqual(receipts.canonical_json(envelope["aad"]), envelope["aadJcs"])
        self.assertEqual(receipts.canonical_json(envelope["receipt"]), envelope["receiptJcs"])
        for field in ("v", "household", "route", "binding", "generation", "kid", "id"):
            with self.subTest(field=field):
                self.assertEqual(envelope["aad"][field], envelope["receipt"][field])

    def test_namespaced_identity_receipt_is_authoritative_and_legacy_still_validates(self):
        receipts.validate_envelope(self.vectors["envelope"])
        receipts.validate_envelope(self.vectors["identityEnvelope"])
        malformed = copy.deepcopy(self.vectors["identityEnvelope"])
        malformed["receipt"]["title"] = {"type": "tv", "id": 1399}
        malformed["receiptJcs"] = receipts.canonical_json(malformed["receipt"])
        with self.assertRaisesRegex(ValueError, "invalid_receipt_fields"):
            receipts.validate_envelope(malformed)

    def test_maximum_identity_receipt_and_transport_boundaries_are_exact(self):
        fixture = self.vectors["maximumIdentityReceipt"]
        envelope = receipts.maximum_identity_envelope(self.vectors["identityEnvelope"], fixture["receipt"])
        receipts.validate_envelope(envelope)
        self.assertEqual(len(envelope["receiptJcs"].encode()), fixture["expected"]["plaintextBytes"])
        self.assertEqual(
            receipts.XWING_ENCAPSULATED_KEY_BYTES
            + len(envelope["receiptJcs"].encode())
            + receipts.AES_GCM_TAG_BYTES,
            receipts.MAX_SEALED_RECEIPT_BYTES,
        )
        self.assertEqual(
            (4 * receipts.MAX_SEALED_RECEIPT_BYTES + 2) // 3,
            receipts.MAX_SEALED_RECEIPT_BASE64URL,
        )

        plaintext_over = copy.deepcopy(envelope)
        plaintext_over["receipt"]["video"]["content"]["type"] = "\n" + "t" * 63
        plaintext_over["receiptJcs"] = receipts.canonical_json(plaintext_over["receipt"])
        self.assertEqual(len(plaintext_over["receiptJcs"].encode()), receipts.IDENTITY_RECEIPT_PLAINTEXT_BYTES + 1)
        with self.assertRaisesRegex(ValueError, "receipt_too_large"):
            receipts.validate_envelope(plaintext_over)

        field_over = copy.deepcopy(envelope)
        field_over["receipt"]["video"]["id"] += "v"
        field_over["receiptJcs"] = receipts.canonical_json(field_over["receipt"])
        with self.assertRaisesRegex(ValueError, "invalid_video_identity"):
            receipts.validate_envelope(field_over)

    def test_maximum_sealed_receipt_fits_callback_and_full_drain(self):
        sealed = "A" * receipts.MAX_SEALED_RECEIPT_BASE64URL
        self.assertEqual(len(receipts.validate_sealed_receipt(sealed)), receipts.MAX_SEALED_RECEIPT_BYTES)
        messages = [
            {
                "generation": receipts.SAFE_INTEGER,
                "id": "a" * 32,
                "kid": "b" * 32,
                "sealed": sealed,
                "seq": receipts.SAFE_INTEGER - 24 + index,
            }
            for index in range(25)
        ]
        response = {"binding": "c" * 32, "messages": messages, "route": "d" * 32, "v": 2}
        receipts.validate_drain_response(response)
        self.assertEqual(len(receipts.canonical_json(response).encode()), 101_408)
        self.assertLessEqual(len(receipts.canonical_json(response).encode()), receipts.MAX_DRAIN_RESPONSE_BYTES)

        response["messages"][0]["sealed"] += "A"
        with self.assertRaisesRegex(ValueError, "invalid_drain_entry"):
            receipts.validate_drain_response(response)

    def test_completed_identity_receipt_writes_progress_and_a_watched_play(self):
        fixture = self.vectors["identityApplication"]
        applied = receipts.apply_identity_receipt(
            self.vectors["identityEnvelope"]["receipt"], fixture["device"]
        )
        self.assertEqual(applied, fixture["expected"])
        register = applied["videoDocument"]["register"]
        self.assertEqual(register["progress"]["value"], 1)
        self.assertEqual(register["plays"], {"0": self.vectors["identityEnvelope"]["receipt"]["endedAt"]})

    def test_per_video_delivery_document_name_and_watch_entry_are_exact(self):
        fixture = self.vectors["videoDelivery"]
        receipts.validate_video_delivery_fixture(fixture)
        malformed = copy.deepcopy(fixture)
        malformed["document"]["entries"]["episode:1:1"] = malformed["document"]["entries"].pop("watch")
        with self.assertRaisesRegex(ValueError, "invalid_delivery_document"):
            receipts.validate_video_delivery_fixture(malformed)

    def test_drain_entry_exposes_exact_aad_key_and_receipt_id(self):
        response = self.vectors["drainResponse"]
        receipts.validate_drain_response(response)
        entry = response["messages"][1]
        envelope = self.vectors["envelope"]
        for field in ("generation", "kid", "id"):
            self.assertEqual(entry[field], envelope["aad"][field])
        for missing in ("generation", "kid", "id"):
            malformed = copy.deepcopy(response)
            malformed["messages"][0].pop(missing)
            with self.assertRaisesRegex(ValueError, "invalid_drain_entry", msg=missing):
                receipts.validate_drain_response(malformed)

    def test_every_integer_rejects_boolean_float_and_out_of_range_values(self):
        operation = copy.deepcopy(self.fixture["operation"])
        for field in ("v", "generation", "issuedAt"):
            for value in (True, 1.0, receipts.SAFE_INTEGER + 1):
                malformed = copy.deepcopy(operation)
                malformed[field] = value
                with self.assertRaises(ValueError, msg=f"operation {field}={value!r}"):
                    receipts.validate_operation(malformed)
        ack = copy.deepcopy(self.vectors["proofs"][1]["operation"])
        for value in (True, 2.0, 0, receipts.SAFE_INTEGER + 1):
            malformed = copy.deepcopy(ack)
            malformed["upTo"] = value
            with self.assertRaises(ValueError, msg=f"upTo={value!r}"):
                receipts.validate_operation(malformed)
        for location, field in (("aad", "generation"), ("receipt", "endedAt"), ("receipt", "season")):
            for value in (False, 1.0):
                malformed = copy.deepcopy(self.vectors["envelope"])
                malformed[location][field] = value
                malformed[f"{location}Jcs"] = receipts.canonical_json(malformed[location])
                with self.assertRaises(ValueError, msg=f"{location}.{field}={value!r}"):
                    receipts.validate_envelope(malformed)
        for field in ("v", "generation", "seq"):
            malformed = copy.deepcopy(self.vectors["drainResponse"])
            target = malformed if field == "v" else malformed["messages"][0]
            target[field] = True
            with self.assertRaises(ValueError, msg=f"drain {field}"):
                receipts.validate_drain_response(malformed)
        for case in self.vectors["integerTokenCases"]:
            with self.subTest(case=case["name"]):
                if case["valid"]:
                    parsed = receipts.strict_json_loads('{"generation":' + case["token"] + "}")
                    self.assertIs(type(parsed["generation"]), int)
                else:
                    with self.assertRaises(ValueError):
                        parsed = receipts.strict_json_loads('{"generation":' + case["token"] + "}")
                        if not receipts.exact_uint(parsed["generation"]):
                            raise ValueError("invalid_integer")

    def test_xwing_public_key_length_and_kid_relation_are_mandatory(self):
        fixture = self.vectors["publicKey"]
        for case in self.vectors["publicKeyCases"]:
            public = fixture["public"][:-2] if case["mutation"] == "truncate" else fixture["public"]
            kid = "0" * 32 if case["mutation"] == "wrongKid" else fixture["kid"]
            with self.subTest(case=case["name"]):
                if case["valid"]:
                    receipts.validate_public_key(public, kid)
                else:
                    with self.assertRaises(ValueError):
                        receipts.validate_public_key(public, kid)

    def test_retired_route_tag_is_deterministic_and_household_scoped(self):
        fixture = self.vectors["retirement"]
        self.assertEqual(
            receipts.derive_retired_tag(fixture["key"], fixture["household"], fixture["route"]),
            fixture["tag"],
        )
        self.assertNotEqual(
            receipts.derive_retired_tag(fixture["key"], "f" * 32, fixture["route"]),
            fixture["tag"],
        )

    def test_full_capacity_retirement_keeps_its_slot_through_compaction_and_stale_replay(self):
        fixture = self.vectors["retirementCapacityPath"]
        snapshots = receipts.retirement_state_path(fixture)
        self.assertEqual(snapshots, fixture["expected"])
        self.assertEqual([step["reserved"] for step in snapshots], [512, 512, 512, 512])
        self.assertEqual(snapshots[1]["outcome"], "receipt_route_history_full")
        self.assertEqual(snapshots[3]["outcome"], "receipt_route_retired")

    def test_replay_wrong_route_expiry_newer_progress_and_runtime_fence_drive_ack(self):
        for case in self.vectors["applyCases"]:
            with self.subTest(case=case["name"]):
                self.assertEqual(receipts.apply_outcome(case), case["expected"])
        for case in self.vectors["ackCases"]:
            with self.subTest(case=case["name"]):
                self.assertEqual(receipts.ack_ceiling(case["start"], case["results"]), case["expected"])

    def test_operation_members_are_exact_for_each_protocol_operation(self):
        common = {
            "v": 2,
            "household": "0" * 32,
            "route": "1" * 32,
            "binding": "2" * 32,
            "generation": 1,
            "issuedAt": 1,
            "nonce": "3" * 32,
        }
        additions = {
            "register": {"activity": "4" * 32, **self.vectors["publicKey"]},
            "rebind": {"previousActivity": "4" * 32, "activity": "5" * 32},
            "rotate": self.vectors["publicKey"],
            "revoke": {},
            "playback": {"request": "6" * 64},
            "drain": {},
            "ack": {"upTo": 1},
            "activate": {},
        }
        for op, fields in additions.items():
            operation = {**common, "op": op, **fields}
            operation.pop("comment", None)
            receipts.validate_operation(operation)
            operation["future"] = True
            with self.assertRaisesRegex(ValueError, "invalid_operation_fields"):
                receipts.validate_operation(operation)


if __name__ == "__main__":
    unittest.main()
