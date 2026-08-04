"""
Full-surface StudioNet integration test for VerdictRelay. Drives every
write method and reads every view, printing state after each step, and
asserts the negative cases actually refuse. Direct mode mocks the web fetch
and the LLM entirely, so this is what catches what it hides: real type
marshalling (Address as calldata hex), real GEN movement (fee capture,
refund, withdrawal), and the live web.render + exec_prompt + prompt_comparative
round trip inside real consensus deciding a real verdict against a real,
publicly reachable page.

Run with:
    gltest tests/integration/test_full_surface.py -v -s --network studionet
"""
import pytest
from gltest import get_contract_factory, get_default_account, create_accounts
from gltest.assertions import tx_execution_failed

RESOLVE_WAIT = dict(wait_interval=5000, wait_retries=90)

REAL_URL = "https://example.com/"
# example.com's fixed, stable body text literally is "This domain is for
# use in illustrative examples in documents." - a real, live, non-synthetic
# fetch target with an unambiguous ground truth for both directions.
CRITERION_TRUE = "The page states it is a domain reserved for illustrative examples in documents."
CRITERION_FALSE = "The page is a live storefront actively selling electronics."


@pytest.fixture(scope="module")
def parties():
    accounts = create_accounts(3)
    return {
        "owner": get_default_account(),
        "alice": accounts[0],
        "bob": accounts[1],
        "callback": accounts[2],
    }


FEE = 1000  # wei - small nonzero fee so the fee-capture/refund/withdraw
            # branches are real value movements, not vacuous zero-value ones


@pytest.fixture(scope="module")
def relay(parties):
    factory = get_contract_factory("VerdictRelay")
    contract = factory.deploy(account=parties["owner"], args=[parties["owner"].address, FEE, 10])
    print(f"\n[deploy] VerdictRelay at {contract.address}")
    return contract


def test_full_surface_drives_every_write_and_view(relay, parties):
    owner = parties["owner"]
    alice = parties["alice"]
    callback = parties["callback"]

    # --- view: initial config ---------------------------------------------
    cfg0 = relay.get_config(args=[]).call()
    print("\n[view] get_config (initial):", cfg0)
    # StudioNet returns Address fields as a CalldataAddress object (not a
    # plain string like direct mode does) - real type marshalling direct
    # mode hides entirely; .as_hex is the accessor that works on both.
    assert cfg0[0].as_hex.lower() == owner.address.lower()
    assert cfg0[2] == 10  # max_open_cases

    # --- negative: sending the wrong fee is refused -------------------------
    print("\n[write] request_verdict with wrong fee - expect refusal")
    bad_fee = relay.connect(alice).request_verdict(
        args=[CRITERION_TRUE, REAL_URL, callback.address]
    ).transact(value=1)
    assert tx_execution_failed(bad_fee), "wrong fee amount must be refused"
    print("  refused as expected")

    # --- write: request_verdict with the exact configured fee ---------------
    print(f"\n[write] request_verdict(CRITERION_TRUE, example.com, callback) as alice, fee={FEE}")
    r1 = relay.connect(alice).request_verdict(
        args=[CRITERION_TRUE, REAL_URL, callback.address]
    ).transact(value=FEE)
    assert not tx_execution_failed(r1), r1
    case_id_1 = 1

    case1_pre = relay.get_case(args=[case_id_1]).call()
    print("[view] get_case(1) before resolve:", case1_pre)
    assert case1_pre[4] == 0  # STATUS_OPEN

    # --- negative: unknown case id ----------------------------------------
    print("\n[write] resolve(999) - expect refusal (unknown case)")
    bad = relay.resolve(args=[999]).transact()
    assert tx_execution_failed(bad), "resolving an unknown case id must be refused"
    print("  refused as expected")

    # --- write: resolve case 1 - real fetch + real judgement ---------------
    print("\n[write] resolve(1) - live web.render + exec_prompt round on a true criterion")
    res1 = relay.resolve(args=[case_id_1]).transact(**RESOLVE_WAIT)
    assert not tx_execution_failed(res1), res1

    case1 = relay.get_case(args=[case_id_1]).call()
    print("[view] get_case(1) after resolve:", case1)
    assert case1[4] in (1, 2, 3)  # resolved to one of the three terminal states
    print(f"  measured verdict={case1[5]} confidence={case1[6]} reason={case1[7]!r}")

    # --- negative: cannot resolve the same case twice ----------------------
    print("\n[write] resolve(1) again - expect refusal (already resolved)")
    dup = relay.resolve(args=[case_id_1]).transact()
    assert tx_execution_failed(dup), "resolving an already-resolved case must be refused"
    print("  refused as expected")

    # --- write: request + resolve a second case with a false criterion -----
    print("\n[write] request_verdict(CRITERION_FALSE, example.com, callback) as alice")
    r2 = relay.connect(alice).request_verdict(
        args=[CRITERION_FALSE, REAL_URL, callback.address]
    ).transact(value=FEE)
    assert not tx_execution_failed(r2), r2
    case_id_2 = 2

    print("[write] resolve(2) - live round on a false criterion")
    res2 = relay.resolve(args=[case_id_2]).transact(**RESOLVE_WAIT)
    assert not tx_execution_failed(res2), res2
    case2 = relay.get_case(args=[case_id_2]).call()
    print(f"  measured verdict={case2[5]} confidence={case2[6]} reason={case2[7]!r}")

    # --- write: withdraw_fees - exercises whichever branch the two live ------
    # judgements above actually produced. A SUPPORTS/CONTRADICTS verdict
    # captures FEE into fee_balance (withdrawable); an UNKNOWN verdict
    # refunds it instead, leaving nothing to withdraw. Both are legitimate,
    # measured outcomes of live consensus - this test reports whichever
    # happened rather than assuming one, and still calls withdraw_fees
    # either way to exercise the method against the live address.
    cfg_before_withdraw = relay.get_config(args=[]).call()
    fee_balance = cfg_before_withdraw[4]
    print(f"\n[view] fee_balance after both live judgements: {fee_balance}")

    if fee_balance > 0:
        print(f"[write] withdraw_fees(owner, {fee_balance}) - captured fees are withdrawable")
        wd = relay.withdraw_fees(args=[owner.address, fee_balance]).transact()
        assert not tx_execution_failed(wd), wd
        cfg_after = relay.get_config(args=[]).call()
        assert cfg_after[4] == 0
        print("  withdrawn; fee_balance now 0")
    else:
        print("[write] withdraw_fees(owner, 1) - expect refusal (both cases resolved UNKNOWN, fees refunded, nothing captured)")
        wd = relay.withdraw_fees(args=[owner.address, 1]).transact()
        assert tx_execution_failed(wd), "withdrawing with a zero fee_balance must be refused"
        print("  refused as expected")

    # --- write: reclaim_stale_case negative path (cheap - no nondet round) --
    # A freshly opened case is nowhere near the 3600s staleness window; this
    # exercises the method against the live address without paying for
    # another multi-minute consensus round just to prove the positive path
    # (the positive path is covered exhaustively with warp_to in direct mode
    # - see tests/direct/test_verdict_relay.py - and is documented as a
    # known StudioNet-latency limitation in README.md).
    print("\n[write] request_verdict + immediate reclaim_stale_case - expect refusal (not stale yet)")
    r3 = relay.connect(alice).request_verdict(
        args=[CRITERION_TRUE, REAL_URL, callback.address]
    ).transact(value=FEE)
    assert not tx_execution_failed(r3), r3
    case_id_3 = 3
    early_reclaim = relay.connect(alice).reclaim_stale_case(args=[case_id_3]).transact()
    assert tx_execution_failed(early_reclaim), "reclaiming a fresh case must be refused"
    print("  refused as expected")

    # --- factory: spawn a sibling relay instance ----------------------------
    print("\n[write] spawn_relay(alice, fee=0, cap=3)")
    spawn = relay.spawn_relay(args=[alice.address, 0, 3]).transact(**RESOLVE_WAIT)
    assert not tx_execution_failed(spawn), spawn
    children = relay.get_children(args=[0, 10]).call()
    print("[view] get_children:", children)
    assert len(children) == 1

    child_count = relay.child_count(args=[]).call()
    assert child_count == 1

    # --- negative: only the owner may lower the case cap --------------------
    print("\n[write] lower_case_cap(5) as alice - expect refusal (not owner)")
    bad_cap = relay.connect(alice).lower_case_cap(args=[5]).transact()
    assert tx_execution_failed(bad_cap), "non-owner lowering the cap must be refused"
    print("  refused as expected")

    # --- write: owner lowers the case cap (monotonic) ------------------------
    print("\n[write] lower_case_cap(5) as owner")
    cap_tx = relay.lower_case_cap(args=[5]).transact()
    assert not tx_execution_failed(cap_tx), cap_tx
    cfg1 = relay.get_config(args=[]).call()
    print("[view] get_config after lower_case_cap:", cfg1)
    assert cfg1[2] == 5

    # --- negative: cannot raise the cap back up ------------------------------
    print("\n[write] lower_case_cap(8) as owner - expect refusal (would raise)")
    raise_cap = relay.lower_case_cap(args=[8]).transact()
    assert tx_execution_failed(raise_cap), "raising the cap must be refused"
    print("  refused as expected")

    # --- views: pagination ----------------------------------------------------
    ids = relay.get_case_ids(args=[0, 10]).call()
    print("[view] get_case_ids:", ids)
    assert case_id_1 in ids and case_id_2 in ids

    total_cases = relay.case_count(args=[]).call()
    print("[view] case_count:", total_cases)
    assert total_cases == 3

    print("\nFull-surface run complete. Every write method executed at least once.")
