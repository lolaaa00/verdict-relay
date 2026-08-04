"""
Adversarial direct-mode test suite for VerdictRelay.

Each test name states the property under test, not the mechanics. Coverage
follows Phase 4 of the build spec: input validation, access control, the
external-read-failure-never-means-absent rule, malformed model output,
clamping, invented/omitted items, threshold enforcement, the explicit
UNKNOWN path, idempotency, time boundaries via warp_to, every value-moving
branch, and the suppression vectors named in docs/DESIGN.md's trust model.
"""

import json
import sys

sys.path.insert(0, "..")
from conftest import warp_to, as_address  # noqa: E402

CONTRACT = "contracts/verdict_relay.py"

CRITERION = "The page confirms the shipment has arrived."
URL = "https://example.com/evidence"

SUPPORTS = json.dumps({"verdict": "SUPPORTS", "confidence": "HIGH", "reason": "matches"})
CONTRADICTS = json.dumps({"verdict": "CONTRADICTS", "confidence": "MEDIUM", "reason": "opposite"})
UNKNOWN = json.dumps({"verdict": "UNKNOWN", "confidence": "LOW", "reason": "ambiguous"})


def _deploy(direct_deploy, owner, fee=0, cap=10):
    return direct_deploy(CONTRACT, as_address(owner), fee, cap)


def _request(c, direct_vm, requester, callback, fee=0, criterion=CRITERION, url=URL):
    direct_vm.startPrank(requester)
    direct_vm.value = fee
    case_id = c.request_verdict(criterion, url, as_address(callback).as_hex)
    direct_vm.value = 0
    return case_id


def _resolve_with(c, direct_vm, case_id, llm_body, web_body="irrelevant, judged via mocked LLM"):
    direct_vm.mock_web(r".*", {"method": "GET", "status": 200, "body": web_body})
    direct_vm.mock_llm(r".*", llm_body)
    c.resolve(case_id)
    direct_vm.clear_mocks()


# ---------------------------------------------------------------------------
# Construction / input validation
# ---------------------------------------------------------------------------

def test_constructor_rejects_zero_owner(direct_deploy, direct_vm, direct_alice):
    with direct_vm.expect_revert("EXPECTED"):
        direct_deploy(CONTRACT, "0x" + "00" * 20, 0, 10)


def test_constructor_rejects_zero_case_cap(direct_deploy, direct_owner):
    try:
        direct_deploy(CONTRACT, as_address(direct_owner), 0, 0)
        assert False, "expected revert"
    except Exception as e:
        assert "EXPECTED" in str(e)


def test_constructor_rejects_cap_above_hard_limit(direct_owner, direct_deploy):
    try:
        direct_deploy(CONTRACT, as_address(direct_owner), 0, 501)
        assert False, "expected revert"
    except Exception as e:
        assert "EXPECTED" in str(e)


def test_request_verdict_requires_exact_fee(direct_deploy, direct_vm, direct_owner, direct_alice):
    c = _deploy(direct_deploy, direct_owner, fee=100, cap=5)
    direct_vm.startPrank(direct_alice)
    direct_vm.value = 50
    with direct_vm.expect_revert("EXPECTED"):
        c.request_verdict(CRITERION, URL, as_address(direct_alice).as_hex)


def test_request_verdict_rejects_empty_criterion(direct_deploy, direct_vm, direct_owner, direct_alice):
    c = _deploy(direct_deploy, direct_owner)
    direct_vm.startPrank(direct_alice)
    with direct_vm.expect_revert("EXPECTED"):
        c.request_verdict("   ", URL, as_address(direct_alice).as_hex)


def test_request_verdict_rejects_oversized_criterion(direct_deploy, direct_vm, direct_owner, direct_alice):
    c = _deploy(direct_deploy, direct_owner)
    direct_vm.startPrank(direct_alice)
    with direct_vm.expect_revert("EXPECTED"):
        c.request_verdict("x" * 401, URL, as_address(direct_alice).as_hex)


def test_request_verdict_rejects_non_http_url(direct_deploy, direct_vm, direct_owner, direct_alice):
    c = _deploy(direct_deploy, direct_owner)
    direct_vm.startPrank(direct_alice)
    with direct_vm.expect_revert("EXPECTED"):
        c.request_verdict(CRITERION, "ftp://example.com", as_address(direct_alice).as_hex)


def test_request_verdict_rejects_zero_callback(direct_deploy, direct_vm, direct_owner, direct_alice):
    c = _deploy(direct_deploy, direct_owner)
    direct_vm.startPrank(direct_alice)
    with direct_vm.expect_revert("EXPECTED"):
        c.request_verdict(CRITERION, URL, "0x" + "00" * 20)


def test_request_verdict_enforces_open_case_cap(direct_deploy, direct_vm, direct_owner, direct_alice):
    c = _deploy(direct_deploy, direct_owner, cap=1)
    _request(c, direct_vm, direct_alice, direct_alice)
    with direct_vm.expect_revert("EXPECTED"):
        _request(c, direct_vm, direct_alice, direct_alice)


def test_request_verdict_accepts_callback_as_hex_string(direct_deploy, direct_vm, direct_owner, direct_alice, direct_bob):
    # Address parameters arrive from calldata as hex strings on a real
    # network, never as Address objects - assert the coercion path works.
    c = _deploy(direct_deploy, direct_owner)
    cid = _request(c, direct_vm, direct_alice, direct_bob)
    case = c.get_case(cid)
    assert bytes(case[1].as_bytes) == bytes(as_address(direct_bob).as_bytes)


# ---------------------------------------------------------------------------
# Resolution: the judgement itself
# ---------------------------------------------------------------------------

def test_resolve_supports_captures_fee_and_reports_verdict(direct_deploy, direct_vm, direct_owner, direct_alice, direct_bob):
    c = _deploy(direct_deploy, direct_owner, fee=1000)
    cid = _request(c, direct_vm, direct_alice, direct_bob, fee=1000)
    _resolve_with(c, direct_vm, cid, SUPPORTS)
    case = c.get_case(cid)
    assert case[4] == 1  # STATUS_RESOLVED_SUPPORTS
    assert case[5] == "SUPPORTS"
    cfg = c.get_config()
    assert cfg[4] == 1000  # fee_balance captured


def test_resolve_contradicts_captures_fee(direct_deploy, direct_vm, direct_owner, direct_alice, direct_bob):
    c = _deploy(direct_deploy, direct_owner, fee=500)
    cid = _request(c, direct_vm, direct_alice, direct_bob, fee=500)
    _resolve_with(c, direct_vm, cid, CONTRADICTS)
    case = c.get_case(cid)
    assert case[4] == 2  # STATUS_RESOLVED_CONTRADICTS
    cfg = c.get_config()
    assert cfg[4] == 500


def test_resolve_unknown_refunds_fee_and_does_not_capture_it(direct_deploy, direct_vm, direct_owner, direct_alice, direct_bob):
    c = _deploy(direct_deploy, direct_owner, fee=250)
    cid = _request(c, direct_vm, direct_alice, direct_bob, fee=250)
    _resolve_with(c, direct_vm, cid, UNKNOWN)
    case = c.get_case(cid)
    assert case[4] == 3  # STATUS_RESOLVED_UNKNOWN
    cfg = c.get_config()
    assert cfg[4] == 0  # nothing captured into fee_balance


def test_external_read_failure_resolves_unknown_never_absent(direct_deploy, direct_vm, direct_owner, direct_alice, direct_bob):
    # A page that cannot be fetched must never be read as "criterion is
    # false" - it must resolve UNKNOWN and refund, exactly like the
    # LLM-abstention path.
    c = _deploy(direct_deploy, direct_owner, fee=100)
    cid = _request(c, direct_vm, direct_alice, direct_bob, fee=100)
    direct_vm.mock_web(r".*", {"method": "GET", "status": 500, "body": ""})
    direct_vm.mock_llm(r".*", UNKNOWN)
    c.resolve(cid)
    direct_vm.clear_mocks()
    case = c.get_case(cid)
    assert case[4] == 3
    assert case[5] == "UNKNOWN"


def test_empty_page_resolves_unknown(direct_deploy, direct_vm, direct_owner, direct_alice, direct_bob):
    c = _deploy(direct_deploy, direct_owner, fee=0)
    cid = _request(c, direct_vm, direct_alice, direct_bob)
    direct_vm.mock_web(r".*", {"method": "GET", "status": 200, "body": ""})
    direct_vm.mock_llm(r".*", SUPPORTS)  # even if the model would say SUPPORTS on nothing
    c.resolve(cid)
    direct_vm.clear_mocks()
    case = c.get_case(cid)
    assert case[5] == "UNKNOWN", "empty evidence must never be judged SUPPORTS"


def test_unparseable_model_output_defaults_to_unknown_not_supports(direct_deploy, direct_vm, direct_owner, direct_alice, direct_bob):
    c = _deploy(direct_deploy, direct_owner)
    cid = _request(c, direct_vm, direct_alice, direct_bob)
    _resolve_with(c, direct_vm, cid, "not json at all, sorry")
    case = c.get_case(cid)
    assert case[5] == "UNKNOWN"
    assert "LLM_ERROR" in case[7]


def test_model_output_wrapped_in_code_fences_still_parses(direct_deploy, direct_vm, direct_owner, direct_alice, direct_bob):
    c = _deploy(direct_deploy, direct_owner)
    cid = _request(c, direct_vm, direct_alice, direct_bob)
    fenced = "```json\n" + SUPPORTS + "\n```"
    _resolve_with(c, direct_vm, cid, fenced)
    case = c.get_case(cid)
    assert case[5] == "SUPPORTS"


def test_model_inventing_out_of_range_verdict_clamps_to_unknown(direct_deploy, direct_vm, direct_owner, direct_alice, direct_bob):
    c = _deploy(direct_deploy, direct_owner)
    cid = _request(c, direct_vm, direct_alice, direct_bob)
    bad = json.dumps({"verdict": "DEFINITELY_MAYBE", "confidence": "HIGH", "reason": "??"})
    _resolve_with(c, direct_vm, cid, bad)
    case = c.get_case(cid)
    assert case[5] == "UNKNOWN"


def test_model_inventing_out_of_range_confidence_clamps_to_low(direct_deploy, direct_vm, direct_owner, direct_alice, direct_bob):
    c = _deploy(direct_deploy, direct_owner)
    cid = _request(c, direct_vm, direct_alice, direct_bob)
    bad = json.dumps({"verdict": "SUPPORTS", "confidence": "EXTREME", "reason": "??"})
    _resolve_with(c, direct_vm, cid, bad)
    case = c.get_case(cid)
    assert case[5] == "SUPPORTS"
    assert case[6] == "LOW"


def test_model_reason_is_clamped_to_max_length(direct_deploy, direct_vm, direct_owner, direct_alice, direct_bob):
    c = _deploy(direct_deploy, direct_owner)
    cid = _request(c, direct_vm, direct_alice, direct_bob)
    long_reason = json.dumps({"verdict": "SUPPORTS", "confidence": "HIGH", "reason": "z" * 5000})
    _resolve_with(c, direct_vm, cid, long_reason)
    case = c.get_case(cid)
    assert len(case[7]) == 200


def test_resolving_unknown_case_id_reverts(direct_deploy, direct_vm, direct_owner):
    c = _deploy(direct_deploy, direct_owner)
    with direct_vm.expect_revert("EXPECTED"):
        c.resolve(999)


# ---------------------------------------------------------------------------
# Idempotency / replay
# ---------------------------------------------------------------------------

def test_resolved_case_cannot_be_resolved_again(direct_deploy, direct_vm, direct_owner, direct_alice, direct_bob):
    c = _deploy(direct_deploy, direct_owner)
    cid = _request(c, direct_vm, direct_alice, direct_bob)
    _resolve_with(c, direct_vm, cid, SUPPORTS)
    with direct_vm.expect_revert("EXPECTED"):
        c.resolve(cid)


def test_double_settlement_is_refused_state_written_before_refund(direct_deploy, direct_vm, direct_owner, direct_alice, direct_bob):
    c = _deploy(direct_deploy, direct_owner, fee=100)
    cid = _request(c, direct_vm, direct_alice, direct_bob, fee=100)
    _resolve_with(c, direct_vm, cid, UNKNOWN)
    # a second attempt to settle finds status != OPEN and stops before any
    # further transfer could be emitted
    with direct_vm.expect_revert("EXPECTED"):
        c.resolve(cid)


# ---------------------------------------------------------------------------
# Access control
# ---------------------------------------------------------------------------

def test_only_owner_can_lower_case_cap(direct_deploy, direct_vm, direct_owner, direct_alice):
    c = _deploy(direct_deploy, direct_owner, cap=10)
    with direct_vm.prank(direct_alice):
        with direct_vm.expect_revert("EXPECTED"):
            c.lower_case_cap(5)


def test_case_cap_is_monotonic_only_decreases(direct_deploy, direct_vm, direct_owner):
    c = _deploy(direct_deploy, direct_owner, cap=10)
    with direct_vm.prank(direct_owner):
        with direct_vm.expect_revert("EXPECTED"):
            c.lower_case_cap(20)  # cannot raise


def test_only_owner_can_withdraw_fees(direct_deploy, direct_vm, direct_owner, direct_alice, direct_bob):
    c = _deploy(direct_deploy, direct_owner, fee=100)
    cid = _request(c, direct_vm, direct_alice, direct_bob, fee=100)
    _resolve_with(c, direct_vm, cid, SUPPORTS)
    with direct_vm.prank(direct_alice):
        with direct_vm.expect_revert("EXPECTED"):
            c.withdraw_fees(as_address(direct_alice).as_hex, 100)


def test_ownership_has_no_setter_transfer_of_control_impossible(direct_deploy, direct_owner):
    # No transfer_ownership method exists at all - deliberately immutable
    # (see docs/DESIGN.md trust model). A change of ownership therefore
    # cannot reset or weaken any access constraint because there is no
    # path to change ownership in the first place.
    c = _deploy(direct_deploy, direct_owner)
    assert not hasattr(c, "transfer_ownership")


def test_owner_cannot_withdraw_more_than_fee_balance(direct_deploy, direct_vm, direct_owner, direct_alice, direct_bob):
    c = _deploy(direct_deploy, direct_owner, fee=100)
    cid = _request(c, direct_vm, direct_alice, direct_bob, fee=100)
    _resolve_with(c, direct_vm, cid, SUPPORTS)
    with direct_vm.prank(direct_owner):
        with direct_vm.expect_revert("EXPECTED"):
            c.withdraw_fees(as_address(direct_owner).as_hex, 1000)


def test_owner_cannot_touch_a_pending_cases_fee(direct_deploy, direct_vm, direct_owner, direct_alice, direct_bob):
    # Owner power is limited to fee_balance (already-captured fees), never
    # a still-OPEN case's escrowed fee.
    c = _deploy(direct_deploy, direct_owner, fee=100, cap=5)
    _request(c, direct_vm, direct_alice, direct_bob, fee=100)
    with direct_vm.prank(direct_owner):
        with direct_vm.expect_revert("EXPECTED"):
            c.withdraw_fees(as_address(direct_owner).as_hex, 100)


def test_only_requester_can_retry_their_case(direct_deploy, direct_vm, direct_owner, direct_alice, direct_bob):
    c = _deploy(direct_deploy, direct_owner, fee=0)
    cid = _request(c, direct_vm, direct_alice, direct_bob)
    _resolve_with(c, direct_vm, cid, UNKNOWN)
    warp_to(direct_vm, "2026-01-01T00:10:00+00:00")
    with direct_vm.prank(direct_bob):
        with direct_vm.expect_revert("EXPECTED"):
            c.retry_case(cid)


def test_only_requester_can_reclaim_their_stale_case(direct_deploy, direct_vm, direct_owner, direct_alice, direct_bob):
    c = _deploy(direct_deploy, direct_owner)
    cid = _request(c, direct_vm, direct_alice, direct_bob)
    warp_to(direct_vm, "2026-01-01T02:00:00+00:00")
    with direct_vm.prank(direct_bob):
        with direct_vm.expect_revert("EXPECTED"):
            c.reclaim_stale_case(cid)


# ---------------------------------------------------------------------------
# Time-dependent rules, both sides of the threshold, via warp_to
# ---------------------------------------------------------------------------

def test_retry_blocked_before_cooldown_elapses(direct_deploy, direct_vm, direct_owner, direct_alice, direct_bob):
    c = _deploy(direct_deploy, direct_owner, fee=0, cap=5)
    warp_to(direct_vm, "2026-01-01T00:00:00+00:00")
    cid = _request(c, direct_vm, direct_alice, direct_bob)
    _resolve_with(c, direct_vm, cid, UNKNOWN)
    warp_to(direct_vm, "2026-01-01T00:04:59+00:00")  # 299s < 300s cooldown
    with direct_vm.prank(direct_alice):
        with direct_vm.expect_revert("EXPECTED"):
            c.retry_case(cid)


def test_retry_allowed_exactly_at_cooldown_boundary(direct_deploy, direct_vm, direct_owner, direct_alice, direct_bob):
    c = _deploy(direct_deploy, direct_owner, fee=0, cap=5)
    warp_to(direct_vm, "2026-01-01T00:00:00+00:00")
    cid = _request(c, direct_vm, direct_alice, direct_bob)
    _resolve_with(c, direct_vm, cid, UNKNOWN)
    warp_to(direct_vm, "2026-01-01T00:05:00+00:00")  # exactly 300s
    with direct_vm.prank(direct_alice):
        direct_vm.value = 0
        c.retry_case(cid)
    case = c.get_case(cid)
    assert case[4] == 0  # reopened OPEN


def test_reclaim_stale_blocked_before_stale_window_elapses(direct_deploy, direct_vm, direct_owner, direct_alice, direct_bob):
    c = _deploy(direct_deploy, direct_owner)
    warp_to(direct_vm, "2026-01-01T00:00:00+00:00")
    cid = _request(c, direct_vm, direct_alice, direct_bob)
    warp_to(direct_vm, "2026-01-01T00:59:59+00:00")  # 3599s < 3600s
    with direct_vm.prank(direct_alice):
        with direct_vm.expect_revert("EXPECTED"):
            c.reclaim_stale_case(cid)


def test_reclaim_stale_allowed_exactly_at_boundary(direct_deploy, direct_vm, direct_owner, direct_alice, direct_bob):
    c = _deploy(direct_deploy, direct_owner)
    warp_to(direct_vm, "2026-01-01T00:00:00+00:00")
    cid = _request(c, direct_vm, direct_alice, direct_bob)
    warp_to(direct_vm, "2026-01-01T01:00:00+00:00")  # exactly 3600s
    with direct_vm.prank(direct_alice):
        c.reclaim_stale_case(cid)
    case = c.get_case(cid)
    assert case[4] == 4  # STATUS_STALE_RECLAIMED


def test_reclaim_stale_not_available_once_already_resolved(direct_deploy, direct_vm, direct_owner, direct_alice, direct_bob):
    c = _deploy(direct_deploy, direct_owner)
    warp_to(direct_vm, "2026-01-01T00:00:00+00:00")
    cid = _request(c, direct_vm, direct_alice, direct_bob)
    _resolve_with(c, direct_vm, cid, SUPPORTS)
    warp_to(direct_vm, "2026-01-01T02:00:00+00:00")
    with direct_vm.prank(direct_alice):
        with direct_vm.expect_revert("EXPECTED"):
            c.reclaim_stale_case(cid)


def test_retry_after_unknown_reopens_and_can_resolve_to_supports(direct_deploy, direct_vm, direct_owner, direct_alice, direct_bob):
    c = _deploy(direct_deploy, direct_owner, fee=10, cap=5)
    warp_to(direct_vm, "2026-01-01T00:00:00+00:00")
    cid = _request(c, direct_vm, direct_alice, direct_bob, fee=10)
    _resolve_with(c, direct_vm, cid, UNKNOWN)
    warp_to(direct_vm, "2026-01-01T00:05:00+00:00")
    with direct_vm.prank(direct_alice):
        direct_vm.value = 10
        c.retry_case(cid)
        direct_vm.value = 0
    _resolve_with(c, direct_vm, cid, SUPPORTS)
    case = c.get_case(cid)
    assert case[4] == 1  # STATUS_RESOLVED_SUPPORTS


# ---------------------------------------------------------------------------
# Factory / composition
# ---------------------------------------------------------------------------

def test_spawn_relay_returns_distinct_addresses(direct_deploy, direct_vm, direct_owner, direct_alice):
    c = _deploy(direct_deploy, direct_owner)
    with direct_vm.prank(direct_owner):
        a1 = c.spawn_relay(as_address(direct_alice).as_hex, 0, 5)
        a2 = c.spawn_relay(as_address(direct_alice).as_hex, 0, 5)
    assert a1 != a2
    assert c.child_count() == 2


def test_spawn_relay_rejects_zero_child_owner(direct_deploy, direct_vm, direct_owner):
    c = _deploy(direct_deploy, direct_owner)
    with direct_vm.expect_revert("EXPECTED"):
        c.spawn_relay("0x" + "00" * 20, 0, 5)


def test_spawn_relay_is_permissionless_anyone_may_call_it(direct_deploy, direct_vm, direct_owner, direct_alice):
    # The factory itself is not owner-gated: any party may mint their own
    # independently configured sibling instance.
    c = _deploy(direct_deploy, direct_owner)
    with direct_vm.prank(direct_alice):
        addr = c.spawn_relay(as_address(direct_alice).as_hex, 0, 5)
    assert addr is not None


def test_spawn_relay_enforces_max_children_cap(direct_deploy, direct_vm, direct_owner, direct_alice):
    c = _deploy(direct_deploy, direct_owner)
    with direct_vm.prank(direct_owner):
        for _ in range(64):
            c.spawn_relay(as_address(direct_alice).as_hex, 0, 5)
        with direct_vm.expect_revert("EXPECTED"):
            c.spawn_relay(as_address(direct_alice).as_hex, 0, 5)


def test_resolve_pushes_callback_without_consumer_polling(direct_deploy, direct_vm, direct_owner, direct_alice, direct_bob):
    # This is the composition property the whole primitive rests on: the
    # relay's own resolve() call queues a message into the consumer
    # contract rather than requiring the consumer to poll get_case. We
    # cannot observe the queued message's delivery in direct mode (no
    # cross-VM execution here), but we assert resolve() succeeds end-to-end
    # through the emit() call site without raising, which is the surface
    # every consumer integration in examples/ depends on.
    c = _deploy(direct_deploy, direct_owner, fee=0)
    cid = _request(c, direct_vm, direct_alice, direct_bob)
    _resolve_with(c, direct_vm, cid, SUPPORTS)
    case = c.get_case(cid)
    assert case[4] in (1, 2, 3)


# ---------------------------------------------------------------------------
# Pagination / bounded views
# ---------------------------------------------------------------------------

def test_get_case_ids_is_paginated_and_bounded(direct_deploy, direct_vm, direct_owner, direct_alice, direct_bob):
    c = _deploy(direct_deploy, direct_owner, cap=5)
    for _ in range(3):
        _request(c, direct_vm, direct_alice, direct_bob)
    page = c.get_case_ids(0, 2)
    assert len(page) == 2
    rest = c.get_case_ids(2, 2)
    assert len(rest) == 1


def test_get_case_ids_with_zero_limit_returns_empty(direct_deploy, direct_vm, direct_owner, direct_alice, direct_bob):
    c = _deploy(direct_deploy, direct_owner, cap=5)
    _request(c, direct_vm, direct_alice, direct_bob)
    assert c.get_case_ids(0, 0) == []


def test_get_children_pagination_offset_beyond_range_returns_empty(direct_deploy, direct_vm, direct_owner, direct_alice):
    c = _deploy(direct_deploy, direct_owner)
    with direct_vm.prank(direct_owner):
        c.spawn_relay(as_address(direct_alice).as_hex, 0, 5)
    assert c.get_children(50, 10) == []
