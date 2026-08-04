"""
Direct-mode tests for the ClaimRouter worked consumer example. This is a
smaller suite than the primitive's own - it exists to prove the consumer
integration actually compiles and behaves, not to re-adjudicate the relay's
judgement logic (which the primitive's own suite already covers exhaustively).
"""

import sys

sys.path.insert(0, "..")
from conftest import as_address  # noqa: E402

CONTRACT = "examples/claim_router.py"


def test_file_claim_requires_nonempty_description(direct_deploy, direct_vm, direct_owner, direct_alice):
    router = direct_deploy(CONTRACT, as_address(direct_owner))
    direct_vm.startPrank(direct_alice)
    direct_vm.value = 0
    with direct_vm.expect_revert("EXPECTED"):
        router.file_claim("   ", "https://example.com/x")


def test_file_claim_creates_pending_claim(direct_deploy, direct_vm, direct_owner, direct_alice):
    router = direct_deploy(CONTRACT, as_address(direct_owner))
    direct_vm.startPrank(direct_alice)
    direct_vm.value = 0
    claim_id = router.file_claim("shop on 5th st is closed", "https://example.com/x")
    claim = router.get_claim(claim_id)
    assert claim[3] == 0  # CLAIM_PENDING


def test_only_configured_relay_may_push_a_verdict(direct_deploy, direct_vm, direct_owner, direct_alice):
    router = direct_deploy(CONTRACT, as_address(direct_owner))
    direct_vm.startPrank(direct_alice)
    claim_id = router.file_claim("shop closed", "https://example.com/x")
    with direct_vm.prank(direct_alice):
        # direct_alice is not the configured relay address (direct_owner is)
        with direct_vm.expect_revert("EXPECTED"):
            router.receive_verdict(claim_id, "SUPPORTS", "HIGH", "matches")


def test_receive_verdict_from_relay_confirms_claim(direct_deploy, direct_vm, direct_owner, direct_alice):
    router = direct_deploy(CONTRACT, as_address(direct_owner))
    direct_vm.startPrank(direct_alice)
    claim_id = router.file_claim("shop closed", "https://example.com/x")
    with direct_vm.prank(direct_alice):
        router.register_case_mapping(claim_id, 777)
    with direct_vm.prank(direct_owner):  # direct_owner IS the configured relay in this test
        router.receive_verdict(777, "SUPPORTS", "HIGH", "matches")
    claim = router.get_claim(claim_id)
    assert claim[3] == 1  # CLAIM_CONFIRMED


def test_receive_verdict_is_idempotent_against_a_duplicated_push(direct_deploy, direct_vm, direct_owner, direct_alice):
    router = direct_deploy(CONTRACT, as_address(direct_owner))
    direct_vm.startPrank(direct_alice)
    claim_id = router.file_claim("shop closed", "https://example.com/x")
    with direct_vm.prank(direct_alice):
        router.register_case_mapping(claim_id, 42)
    with direct_vm.prank(direct_owner):
        router.receive_verdict(42, "CONTRADICTS", "HIGH", "still open")
        # a duplicated appeal-round push must not flip an already-settled claim
        router.receive_verdict(42, "SUPPORTS", "HIGH", "changed mind")
    claim = router.get_claim(claim_id)
    assert claim[3] == 2  # still CLAIM_REFUTED, not overwritten to CONFIRMED


def test_unmapped_case_id_push_is_ignored_not_reverted(direct_deploy, direct_vm, direct_owner, direct_alice):
    router = direct_deploy(CONTRACT, as_address(direct_owner))
    with direct_vm.prank(direct_owner):
        router.receive_verdict(9999, "SUPPORTS", "HIGH", "n/a")  # must not raise
