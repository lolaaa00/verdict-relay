"""
Direct-mode tests for the ClaimRouter worked consumer example. This is a
smaller suite than the primitive's own - it exists to prove the consumer
integration compiles and behaves on the parts direct mode can actually
reach, not to re-adjudicate the relay's judgement logic (which the
primitive's own suite already covers exhaustively).

`file_claim`'s successful path now requires a synchronous view() call back
to a real, live VerdictRelay instance (see the module docstring in
examples/claim_router.py for why this replaced the earlier value-forwarding
design). `gltest`-direct 0.29.2 does not support live cross-contract calls
between two `direct_deploy()`ed instances in the same process - the same
gap documented in the sibling escrow/dedup-gate examples' own test suites.
What direct mode CAN still verify: every input-validation branch that
reverts before the cross-contract call is ever reached, and the entire
`receive_verdict` push-handling surface (which only compares
`gl.message.sender_address` against a stored `Address`, never calls out to
another contract). The full `file_claim` happy path - genuinely registering
a case the caller really opened, and rejecting one they don't own or that
names a different callback - is exercised on StudioNet instead; see
tests/integration/test_full_surface.py.
"""

import sys

sys.path.insert(0, "..")
from conftest import as_address  # noqa: E402

CONTRACT = "examples/claim_router.py"


def test_file_claim_requires_nonempty_description(direct_deploy, direct_vm, direct_owner, direct_alice):
    router = direct_deploy(CONTRACT, as_address(direct_owner))
    with direct_vm.prank(direct_alice):
        with direct_vm.expect_revert("EXPECTED"):
            router.file_claim(1, "   ")


def test_only_configured_relay_may_push_a_verdict(direct_deploy, direct_vm, direct_owner, direct_alice):
    router = direct_deploy(CONTRACT, as_address(direct_owner))
    with direct_vm.prank(direct_alice):
        # direct_alice is not the configured relay address (direct_owner is)
        with direct_vm.expect_revert("EXPECTED"):
            router.receive_verdict(777, "SUPPORTS", "HIGH", "matches")


def test_unmapped_case_id_push_is_ignored_not_reverted(direct_deploy, direct_vm, direct_owner):
    router = direct_deploy(CONTRACT, as_address(direct_owner))
    with direct_vm.prank(direct_owner):
        router.receive_verdict(9999, "SUPPORTS", "HIGH", "n/a")  # must not raise


def test_get_claim_reverts_for_unknown_id(direct_deploy, direct_vm, direct_owner):
    router = direct_deploy(CONTRACT, as_address(direct_owner))
    with direct_vm.expect_revert("EXPECTED"):
        router.get_claim(1)


def test_claim_count_starts_at_zero(direct_deploy, direct_vm, direct_owner):
    router = direct_deploy(CONTRACT, as_address(direct_owner))
    assert int(router.claim_count()) == 0
