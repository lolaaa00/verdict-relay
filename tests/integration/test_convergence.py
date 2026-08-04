"""
Convergence test: the property VerdictRelay depends on validators agreeing
about is the banded verdict itself (SUPPORTS/CONTRADICTS/UNKNOWN plus its
confidence band), grounded in one fixed, real, live page. This asserts the
STRICT form: not "no bad outcome occurred" but that two independently
deployed relay instances, each resolving the identical criterion against the
identical live URL, converge on the identical verdict artifact - the same
verdict string AND the same confidence band. A weak assertion ("status is
one of the three valid strings") would pass even if the equivalence
principle were silently letting validators disagree and the leader's answer
through unchecked. This is the strong form that would actually catch that.

Run with:
    gltest tests/integration/test_convergence.py -v -s --network studionet
"""
from gltest import get_contract_factory, get_default_account, create_accounts
from gltest.assertions import tx_execution_failed

RESOLVE_WAIT = dict(wait_interval=5000, wait_retries=90)

REAL_URL = "https://example.com/"
CRITERION = "The page states it is a domain reserved for illustrative examples in documents."


def test_repeated_judgement_on_identical_criterion_and_page_converges_on_identical_verdict():
    owner = get_default_account()
    requesters = create_accounts(1)
    requester = requesters[0]

    factory = get_contract_factory("VerdictRelay")
    outcomes = []

    for i in range(2):
        relay = factory.deploy(account=owner, args=[owner.address, 0, 5])
        print(f"\n[deploy] convergence-test instance {i} at {relay.address}")

        r = relay.connect(requester).request_verdict(
            args=[CRITERION, REAL_URL, requester.address]
        ).transact()
        assert not tx_execution_failed(r), r
        case_id = 1

        res = relay.resolve(args=[case_id]).transact(**RESOLVE_WAIT)
        assert not tx_execution_failed(res), res

        case = relay.get_case(args=[case_id]).call()
        artifact = (case[5], case[6])  # (verdict, confidence)
        print(f"[instance {i}] measured artifact = {artifact}, reason = {case[7]!r}")
        outcomes.append(artifact)

    print("\nMeasured artifacts across both independent instances:", outcomes)
    assert outcomes[0] == outcomes[1], (
        f"convergence failed: the identical criterion against the identical "
        f"live page produced different verdict/confidence artifacts across "
        f"two independently deployed instances: {outcomes}"
    )
