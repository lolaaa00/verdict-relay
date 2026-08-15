"""
StudioNet integration test for the worked ClaimRouter example. Direct mode
cannot reach `file_claim`'s happy path at all - it requires a real
synchronous cross-contract view() call back to a live VerdictRelay instance,
which `gltest`-direct 0.29.2 does not support between two `direct_deploy()`ed
instances (see the module docstring in examples/claim_router.py and
tests/direct/test_claim_router_example.py for the full explanation). This is
the one place that path is actually exercised.

Run with:
    gltest tests/integration/test_claim_router_example.py -v -s --network studionet
"""
import time

from gltest import get_contract_factory, get_default_account, create_accounts
from gltest.assertions import tx_execution_failed
from gltest.contracts.contract_factory import ContractFactory
from gltest.types import TransactionStatus
from pathlib import Path

# The relay pushes the verdict via emit(on='finalized') - a deferred child
# transaction that only fires once resolve()'s own transaction reaches
# FINALIZED, a later consensus stage than the default ACCEPTED .transact()
# waits for. Without wait_transaction_status=FINALIZED and
# wait_triggered_transactions=True here, this test reads ClaimRouter's state
# before the push has actually been delivered and finds it still PENDING -
# not a contract bug, a premature read discovered by hand on a live run.
RESOLVE_WAIT = dict(
    wait_interval=8000,
    wait_retries=60,
    wait_transaction_status=TransactionStatus.FINALIZED,
    wait_triggered_transactions=True,
    wait_triggered_transactions_status=TransactionStatus.FINALIZED,
)

REAL_URL = "https://example.com/"
CRITERION = "The page states it is a domain reserved for illustrative examples in documents."


def test_claim_router_registers_a_real_case_and_receives_the_pushed_verdict():
    owner = get_default_account()
    citizen, stranger = create_accounts(2)

    relay_factory = get_contract_factory("VerdictRelay")
    relay = relay_factory.deploy(account=owner, args=[owner.address, 0, 10], wait_interval=12000, wait_retries=25)
    print(f"\n[deploy] VerdictRelay at {relay.address}")

    example_path = (
        Path(__file__).resolve().parents[2] / "examples" / "claim_router.py"
    )
    router_factory = ContractFactory.from_file_path(example_path)
    router = router_factory.deploy(account=owner, args=[relay.address], wait_interval=12000, wait_retries=25)
    print(f"[deploy] ClaimRouter at {router.address}")

    # --- citizen calls the relay directly, gets case_id back synchronously ---
    print("\n[write] request_verdict(criterion, example.com, callback=router) as citizen")
    r = relay.connect(citizen).request_verdict(
        args=[CRITERION, REAL_URL, router.address]
    ).transact(wait_interval=12000, wait_retries=25)
    assert not tx_execution_failed(r), r
    case_id = 1

    # --- negative: someone who did NOT request this case cannot register it ---
    print("\n[write] file_claim(1, ...) as stranger - expect refusal (didn't request this case)")
    bad = router.connect(stranger).file_claim(args=[case_id, "not my claim"]).transact(wait_interval=12000, wait_retries=25)
    assert tx_execution_failed(bad), "a non-requester must never be able to register someone else's case"
    print("  refused as expected")

    # --- write: the real requester registers it - real cross-contract view() ---
    print("\n[write] file_claim(1, description) as citizen - real view() call back to the relay")
    r = router.connect(citizen).file_claim(
        args=[case_id, "example.com should describe itself as an illustrative domain"]
    ).transact(wait_interval=12000, wait_retries=25)
    assert not tx_execution_failed(r), r
    claim_id = 1

    claim = router.get_claim(args=[claim_id]).call()
    print("[view] get_claim(1) before resolve:", claim)
    assert claim[3] == 0  # CLAIM_PENDING

    # --- negative: the same case id cannot be registered twice ---------------
    print("\n[write] file_claim(1, ...) again as citizen - expect refusal (already registered)")
    dup = router.connect(citizen).file_claim(args=[case_id, "duplicate"]).transact(wait_interval=12000, wait_retries=25)
    assert tx_execution_failed(dup), "a case id already registered to a claim must be refused"
    print("  refused as expected")

    # --- write: resolve on the relay - real consensus round, pushes the verdict
    print("\n[write] resolve(1) on the relay - live web.render + exec_prompt round")
    t0 = time.time()
    res = relay.resolve(args=[case_id]).transact(**RESOLVE_WAIT)
    print(f"  took {time.time() - t0:.1f}s, status:", res.get("status"))
    assert not tx_execution_failed(res), res

    case = relay.get_case(args=[case_id]).call()
    measured_verdict = case[5]
    print(f"  measured verdict={measured_verdict} confidence={case[6]}")

    # Even after resolve()'s own tx AND its triggered child both report
    # FINALIZED, a state read immediately afterward has been observed (once,
    # by hand) to still return the pre-push value - StudioNet's read RPC can
    # lag its own write-confirmation RPC by a few seconds under load. This is
    # eventual-consistency lag in the hosted indexer, not the contract: the
    # push is a single deterministic emit(on='finalized') with no retry logic
    # of its own to fail. Poll a few times rather than asserting on a single
    # read, exactly the same category of fix as the SSLError/rate-limit retry
    # wrapper in conftest.py, just at the read layer instead of the RPC layer.
    expected_status = {"SUPPORTS": 1, "CONTRADICTS": 2, "UNKNOWN": 3}[measured_verdict]
    claim_after = router.get_claim(args=[claim_id]).call()
    for attempt in range(6):
        if claim_after[3] == expected_status:
            break
        print(f"  [poll {attempt}] get_claim(1) still reports status {claim_after[3]}, "
              f"expected {expected_status} - waiting on read-after-write lag...")
        time.sleep(10)
        claim_after = router.get_claim(args=[claim_id]).call()
    print("[view] get_claim(1) after resolve - verdict pushed:", claim_after)
    assert claim_after[3] == expected_status, (
        f"the pushed verdict {measured_verdict!r} must map to claim status "
        f"{expected_status}, got {claim_after[3]} even after polling"
    )

    print("\nClaimRouter full flow complete: real case, real cross-contract "
          "registration check, real pushed verdict, correctly reflected.")
