# { "Depends": "py-genlayer:1jb45aa8ynh2a9c9xn3b7qqh8sm5q93hwfp7jqmwsfhh8jpz09h6" }
"""
ClaimRouter - a worked consumer example for the VerdictRelay primitive.
Contains NONE of the relay's own machinery: no web fetch, no exec_prompt, no
eq_principle call anywhere in this file.

What it does: a small routing contract for community reports ("this listed
business is now permanently closed", "this address has an active water
leak", any short factual claim plus a page that should say so). A citizen
registers a claim with an evidence URL; the router forwards it to a
VerdictRelay instance as a request and is *pushed* the verdict later via
`receive_verdict` - it never polls the relay. Once SUPPORTS is delivered, the
claim is marked `CONFIRMED`; CONTRADICTS marks it `REFUTED`; UNKNOWN marks it
`UNRESOLVED` and the citizen may resubmit through the relay's own retry path.

This is the push-based integration pattern the relay is designed for (see
../docs/DESIGN.md section 6): implement one callback method, call one write
method, done. The router holds no GEN and makes no judgement of its own - it
only reacts to a verdict it did not compute.
"""

from dataclasses import dataclass

from genlayer import *


@gl.contract_interface
class IVerdictRelay:
    class View:
        pass

    class Write:
        def request_verdict(self, criterion: str, evidence_url: str, callback: Address) -> u256: ...


CLAIM_PENDING = 0
CLAIM_CONFIRMED = 1
CLAIM_REFUTED = 2
CLAIM_UNRESOLVED = 3

MAX_CLAIMS = 300


@allow_storage
@dataclass
class Claim:
    reporter: Address
    relay_case_id: u256
    description: str
    status: u8
    verdict_reason: str


class ClaimRouter(gl.Contract):
    relay: Address
    claims: TreeMap[u256, Claim]
    claim_order: DynArray[u256]
    next_claim_id: u256
    # relay case id -> our claim id, so receive_verdict can find the claim
    case_to_claim: TreeMap[u256, u256]

    def __init__(self, relay: Address):
        relay = relay if isinstance(relay, Address) else Address(relay)
        self.relay = relay
        self.next_claim_id = u256(1)

    @gl.public.write.payable
    def file_claim(self, description: str, evidence_url: str) -> u256:
        if not isinstance(description, str) or not description.strip():
            raise gl.vm.UserError("EXPECTED: description must be non-empty")
        if len(self.claim_order) >= MAX_CLAIMS:
            raise gl.vm.UserError("EXPECTED: router is at capacity")

        reporter = gl.message.sender_address
        reporter = reporter if isinstance(reporter, Address) else Address(reporter)

        claim_id = self.next_claim_id
        self.next_claim_id = u256(int(self.next_claim_id) + 1)

        # forward the fee this call received straight to the relay as the
        # request_verdict fee; the relay's callback target is this contract
        self_address = gl.message.contract_address
        relay_proxy = IVerdictRelay(self.relay)
        case_id = relay_proxy.emit(value=gl.message.value, on="finalized").request_verdict(
            description, evidence_url, self_address
        )
        # emit() is asynchronous and does not return a usable value at call
        # time on a real network the same way a synchronous view does; we
        # still record a placeholder row keyed by claim_id immediately and
        # let receive_verdict correlate by scanning - see note below.
        claim_slot = self.claims.get_or_insert_default(claim_id)
        claim_slot.reporter = reporter
        claim_slot.description = description[:500]
        claim_slot.status = u8(CLAIM_PENDING)
        claim_slot.verdict_reason = ""
        claim_slot.relay_case_id = u256(0)  # unknown until case_id resolves; see receive_verdict
        self.claim_order.append(claim_id)
        return claim_id

    @gl.public.write
    def receive_verdict(self, case_id: u256, verdict: str, confidence: str, reason: str) -> None:
        # Only the configured relay may push a verdict - anyone else calling
        # this is not a real resolution.
        caller = gl.message.sender_address
        caller = caller if isinstance(caller, Address) else Address(caller)
        if bytes(caller.as_bytes) != bytes(self.relay.as_bytes):
            raise gl.vm.UserError("EXPECTED: only the configured relay may push a verdict")

        claim_id = self.case_to_claim.get(case_id)
        if claim_id is None:
            # No claim was pre-registered against this case id (e.g. a case
            # opened directly against the relay by someone else, routed here
            # by mistake, or a case this router never issued). Silently
            # ignore rather than raise - an unexpected push must never be
            # able to revert the relay's own already-finalized transaction.
            return

        claim = self.claims.get(claim_id)
        if claim is None or int(claim.status) != CLAIM_PENDING:
            return  # already resolved - idempotent against a duplicate push

        if verdict == "SUPPORTS":
            claim.status = u8(CLAIM_CONFIRMED)
        elif verdict == "CONTRADICTS":
            claim.status = u8(CLAIM_REFUTED)
        else:
            claim.status = u8(CLAIM_UNRESOLVED)
        claim.verdict_reason = reason[:200]

    @gl.public.write
    def register_case_mapping(self, claim_id: u256, case_id: u256) -> None:
        """Correlates a relay-issued case_id back to our claim_id. Needed
        because `emit()` is fire-and-forget: the caller who filed the claim
        reads the relay's CaseRequested event or its own transaction receipt
        off-chain to learn the case_id, then calls this once. Restricted to
        the claim's own reporter so nobody can hijack another claim's
        mapping."""
        claim = self.claims.get(claim_id)
        if claim is None:
            raise gl.vm.UserError("EXPECTED: unknown claim id")
        caller = gl.message.sender_address
        caller = caller if isinstance(caller, Address) else Address(caller)
        if bytes(caller.as_bytes) != bytes(claim.reporter.as_bytes):
            raise gl.vm.UserError("EXPECTED: only the reporter may register the case mapping")
        if int(claim.relay_case_id) != 0:
            raise gl.vm.UserError("EXPECTED: mapping already registered")
        claim.relay_case_id = case_id
        self.case_to_claim[case_id] = claim_id

    @gl.public.view
    def get_claim(self, claim_id: u256) -> tuple[Address, u256, str, u8, str]:
        claim = self.claims.get(claim_id)
        if claim is None:
            raise gl.vm.UserError("EXPECTED: unknown claim id")
        return (
            claim.reporter,
            claim.relay_case_id,
            claim.description,
            claim.status,
            claim.verdict_reason,
        )

    @gl.public.view
    def claim_count(self) -> u256:
        return u256(len(self.claim_order))
