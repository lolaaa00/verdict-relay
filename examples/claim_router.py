# { "Depends": "py-genlayer:1jb45aa8ynh2a9c9xn3b7qqh8sm5q93hwfp7jqmwsfhh8jpz09h6" }
"""
ClaimRouter - a worked consumer example for the VerdictRelay primitive.
Contains NONE of the relay's own machinery: no web fetch, no exec_prompt, no
eq_principle call anywhere in this file.

What it does: a small routing contract for community reports ("this listed
business is now permanently closed", "this address has an active water
leak", any short factual claim plus a page that should say so). A citizen
calls the relay DIRECTLY to open a case (getting `case_id` back synchronously
in their own transaction - see below for why), then registers that case with
this router. The router is *pushed* the verdict later via `receive_verdict` -
it never polls the relay. Once SUPPORTS is delivered, the claim is marked
CONFIRMED; CONTRADICTS marks it REFUTED; UNKNOWN marks it UNRESOLVED and the
citizen may resubmit through the relay's own retry path.

Why the citizen calls the relay directly instead of this router forwarding
the fee on their behalf: GenLayer's own value-safety rules are explicit that
value sent via a contract-to-contract `emit(value=..., on='finalized')` is
deducted from the sender immediately and is NOT automatically returned if
the child transaction fails (wrong fee amount, relay at capacity, etc). An
earlier version of this example had `file_claim` accept and forward the fee
on the caller's behalf; if that forwarded call ever failed, the citizen's
GEN was gone with no refund path, and the claim would sit registered here
forever with no case actually ever created on the relay - exactly the class
of stranded-fund gap this repo's other contracts had to fix after finding it
elsewhere. The fix is not a refund path bolted onto the forwarding pattern;
it is not forwarding value through an intermediate write at all. The citizen
pays the relay directly, in their own transaction, and only registers with
this router - which holds no GEN at any point - once the case genuinely
exists. `file_claim` then verifies, via a synchronous view() call back to
the relay, that the caller really is that case's requester and that this
router really is the case's configured callback, closing the alternative
risk of one citizen registering a case they don't own to hijack another
citizen's still-pending verdict.

This is the push-based integration pattern the relay is designed for (see
../docs/DESIGN.md section 6): implement one callback method, read one view,
call one write method, done. The router makes no judgement of its own - it
only reacts to a verdict it did not compute.
"""

from dataclasses import dataclass

from genlayer import *


@gl.contract_interface
class IVerdictRelay:
    class View:
        def get_case(
            self, case_id: u256
        ) -> tuple[Address, Address, str, str, u8, str, str, str, u256, str, str]: ...

    class Write:
        pass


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

    @gl.public.write
    def file_claim(self, case_id: u256, description: str) -> u256:
        if not isinstance(description, str) or not description.strip():
            raise gl.vm.UserError("EXPECTED: description must be non-empty")
        if len(self.claim_order) >= MAX_CLAIMS:
            raise gl.vm.UserError("EXPECTED: router is at capacity")
        if case_id in self.case_to_claim:
            raise gl.vm.UserError("EXPECTED: this case id is already registered to a claim")

        reporter = gl.message.sender_address
        reporter = reporter if isinstance(reporter, Address) else Address(reporter)
        self_address = gl.message.contract_address
        self_address = self_address if isinstance(self_address, Address) else Address(self_address)

        # Synchronous view() call back to the relay - proves the case
        # genuinely exists, that the caller is really its requester (not
        # someone registering a case they don't own to hijack a verdict
        # meant for another citizen), and that this router is really the
        # callback the case was opened against.
        relay_proxy = IVerdictRelay(self.relay)
        case = relay_proxy.view().get_case(case_id)
        case_requester = case[0]
        case_requester = case_requester if isinstance(case_requester, Address) else Address(case_requester)
        case_callback = case[1]
        case_callback = case_callback if isinstance(case_callback, Address) else Address(case_callback)

        if bytes(case_requester.as_bytes) != bytes(reporter.as_bytes):
            raise gl.vm.UserError("EXPECTED: caller did not request this case on the relay")
        if bytes(case_callback.as_bytes) != bytes(self_address.as_bytes):
            raise gl.vm.UserError("EXPECTED: this router is not the callback configured for this case")

        claim_id = self.next_claim_id
        self.next_claim_id = u256(int(self.next_claim_id) + 1)

        claim_slot = self.claims.get_or_insert_default(claim_id)
        claim_slot.reporter = reporter
        claim_slot.relay_case_id = case_id
        claim_slot.description = description[:500]
        claim_slot.status = u8(CLAIM_PENDING)
        claim_slot.verdict_reason = ""
        self.claim_order.append(claim_id)
        self.case_to_claim[case_id] = claim_id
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
            # No claim was registered against this case id (e.g. a case
            # opened directly against the relay by someone who never called
            # file_claim here). Silently ignore rather than raise - an
            # unexpected push must never be able to revert the relay's own
            # already-finalized transaction.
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
