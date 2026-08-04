# Decision Record — Verdict Relay

## 0. What this contract had to not be

Three sibling contracts already exist in this repo:

- `(deliverable-escrow)` — a single monolithic escrow that fetches one web page
  (`gl.nondet.web.render`) and judges it against milestone text with
  `prompt_comparative`, releasing GEN directly to a human counterparty.
- `(payout-batch-dedup)` — deterministic VecDB/cosine pre-filter, then
  `prompt_comparative` disambiguates near-duplicate text submitted by a human,
  deciding batch admission.
- `(photo-proof-bounty)` — same escrow shape as the first, but the evidence is
  an image (`gl.nondet.exec_prompt(images=[...])`) instead of a page.

All three share one structural signature: **a human calls a self-contained
contract, the contract judges evidence inline, the same call chain ends in a
payout to a human.** Whatever I built could not be a fourth variation on that
signature, even with a novel evidence type or subject matter.

## 1. Twelve candidates

Generated directly from the capability list in the brief, not from any
existing example list.

1. **Deliverable-condition escrow with screenshot evidence** (image evidence,
   value) — release GEN when a rendered screenshot shows a UI state. *Same
   shape as photo-proof-bounty; discarded before writing more than this line.*
2. **Web-page materiality escrow** (web access, value) — pay out when a page
   changed "materially." *Collision list — explicitly banned this cycle.*
3. **Multi-source corroboration oracle** (web access) — agree/disagree across
   sources with reputation weighting. *Collision list — explicitly banned.*
4. **VecDB duplicate-image bounty gate** (embeddings + image) — dedup photo
   submissions by CLIP embedding before judging. *Rephrasing of
   payout-batch-dedup with a different media type — same mechanism, discard.*
5. **Contract factory that mints one escrow per milestone** (factories,
   value) — a `deploy_contract` wrapper around escrow #1's logic. *Screened
   against Gate F below and discarded — see "wrapper, not primitive."*
6. **EVM-gated DAO treasury release** (EVM interop, value) — GenLayer judgement
   unlocks a call into an existing EVM DeFi contract. *Ruled out immediately:
   `research/docs-full.txt` states plainly, "EVM contract interaction beyond
   value transfers to EOAs is not implemented" in Studio — the mandated
   network. Cannot be deployed or verified. Discarded at the research step,
   not after building a design doc.*
7. **Sandboxed code-grading sub-VM** (`gl.vm.spawn_sandbox`) — run submitted
   code in a sandbox and grade pass/fail. *This is the exact trap the brief
   warns about: a sandboxed test run reduces to a deterministic pass/fail
   with no real semantic judgement layered on top — sibling records already
   discarded this twice for the same reason. I could not find a version of
   "sandbox output judged semantically" that wasn't actually gate D (would
   someone import a semantic judgement of a *test result*, which is already
   a boolean?) — discard.*
8. **Storage-upgrade governance module** (upgradeability) — a monotonic
   voting gate over `root.upgraders`. *Real primitive, but the underlying
   question ("do N of M signers agree to upgrade") is a vote count, not a
   judgement — fails Gate C (a deterministic tally answers it). A
   contribution, but not an Intelligent-Contract-shaped one; a plain
   multisig would do exactly as well. Discard.*
9. **Bonded claim with slashing on a false statement about a fetched page**
   (web access, value) — same shape as escrow #1 again with a penalty
   instead of a reward. Discard — same mechanism, different sign.
10. **Insurance pool with parametric payout on live weather/price data**
    (web access, value) — payout gated on a fetched number crossing a
    threshold. *Fails Gate C: a fetched number compared to a threshold is a
    deterministic parser's job, not a judgement. If the payout instead asked
    "does this claim narrative match what happened at the location," it
    collapses back into #2/#3 (collision list). Discard.*
11. **Cross-contract verdict relay** (contract-to-contract composition,
    factories, value) — a shared service other Intelligent Contracts call
    into asynchronously; it renders one page, judges it against a
    caller-supplied criterion, and *pushes* the verdict back to the calling
    contract via a deferred `emit(on='finalized')` callback, charging a fee
    only on a successful (non-abstaining) resolution and refunding on
    abstention. A factory method spins up independently configured relay
    instances (separate fee schedules, separate case caps) via
    `gl.deploy_contract`. **Chosen — see below.**
12. **Reputation-staked reviewer pool with deposit-backed voting weight**
    (value) — reviewers stake GEN, a judgement decides who gets slashed.
    *Real candidate, but the "judgement" ends up being the same evidence
    question as #1/#3 with a reviewer-stake wrapper on top — the value
    mechanism is novel but the semantic core is not. Kept as backup; a strong
    discard, see §4 below.*

**Capabilities actually spanned:** web access + judgement (candidates 1, 2, 3,
6†, 9, 10 — one capability, six rephrasings), embeddings (4), factories (5,
11), contract-to-contract composition (11), EVM interop (6, ruled out),
sandboxed sub-VM (7), upgradeability governance (8), native value present in
1, 2, 5, 9, 10, 11, 12 (well over the two-candidate minimum). Three or more
capabilities are genuinely represented: **web+judgement**, **factories +
composition**, **embeddings**, **upgradeability**, **sandbox** — five, not
one wearing five hats.

## 2. Gate screening (surviving candidates only — #11 and #12)

**#11 — Cross-contract verdict relay**

- **Gate A (counterfactual).** Delete GenLayer: a relay operator's own server
  would decide every verdict pushed to every subscribed contract, and every
  consuming contract's payout/state logic would silently trust one party's
  HTTP response with no way to detect a biased or lazy answer. That is not
  "you'd use a backend for convenience" — it is "one operator now controls
  every consumer contract's downstream decision."
- **Gate B (trust problem).** Two mutually distrusting parties: the consumer
  contract's deployer (who wants their business logic satisfied) and the
  requester who supplied `evidence_url`/`criteria` in the call that reached
  the relay (who may be adversarial or simply wrong about what the page
  shows). Neither should get to write the verdict unilaterally.
- **Gate C (judgement).** "Does the evidence at this URL support this
  criterion" is irreducibly semantic — no parser or numeric feed decides it;
  that's exactly why it is banded to SUPPORTS / CONTRADICTS / UNKNOWN rather
  than computed.
- **Gate D (would someone import it)?** Yes — a ten-line consumer stub is in
  `examples/claim_router.py` and quoted in the README: request a
  verdict with a callback selector, implement one callback method, done.
- **Gate E (consequential decision)?** The verdict is pushed as a call into
  the consumer contract's own state-changing method — it is designed to
  *drive another contract's control flow*, not to be read by a human. This is
  the sharpest form of Gate E available on the capability list.
- **Gate F (originality).** Nothing on the ecosystem wall or in this repo's
  three siblings pushes a verdict *into another contract's write method* via
  deferred `emit(on='finalized')`; the closest sibling pattern (escrow #1) is
  a self-contained call chain ending in a payout to a human, not a
  general-purpose service other contracts subscribe to. Searched
  GitHub/portal listings for "oracle relay," "verdict callback," and
  "contract subscription oracle" style genlayer contracts — found none.

**#12 — Reputation-staked reviewer pool** (comparison, not chosen)

Passes A/B/E fine, but fails a stricter reading of C once written out: the
semantic question underneath is still "does the reviewed item meet the
criterion" — identical in kind to escrow #1's question, just paid for by
staked reviewers instead of a counterparty. The value mechanism (stake +
slash) is genuinely new, the judgement is not. Discarded in favour of #11,
whose value mechanism (fee-on-success / refund-on-abstain) is comparably new
**and** whose judgement target (drive another contract's control flow) is
structurally unlike any sibling.

## 3. Self-audit (per the addendum)

1. **Distinct capabilities actually represented, not claimed:** five — web
   access+judgement (one family, six of the twelve candidates), embeddings,
   factories+composition, upgradeability-governance, sandboxed sub-VM. The
   chosen idea sits in the factories+composition family with value as a
   second load-bearing capability, not a rephrasing of the web+judgement
   family even though it happens to use one web fetch as its evidence
   source — the evidence source is not the differentiator; the push-based,
   contract-facing delivery is.
2. **Most similar pair:** candidates 2 and 3 (materiality vs. corroboration)
   are one idea wearing two hats — both are "compare page state/sources and
   decide agreement," both are on the collision list for exactly that
   reason, and I would not defend them as different primitives if pressed.
3. **If web access did not exist:** I would have picked #8 (upgrade
   governance) as the strongest remaining candidate, restructured so the
   "vote" gates a genuinely semantic question ("does this proposed upgrade's
   changelog match what the diff actually does" judged by
   `prompt_comparative` over the literal diff text, not a threshold count).
   I did not choose it here because #11 passes every gate more cleanly and
   uses two underused capabilities at once (factories + composition) rather
   than one; #8's core decision is a vote tally, which is arguably better
   served by a plain multisig, and I did not want to ship a "consensus for
   consensus's sake" contribution.
4. **Strongest discarded candidate:** #12, the reputation-staked reviewer
   pool. It is a real, defensible primitive — GenLayer genuinely adds
   something (distributed judgement replacing a single reviewer) and the
   stake/slash value mechanics are non-trivial to get right. It lost to #11
   on Gate C rigor (§2 above), not on weakness — if a future submission
   wanted a fifth structurally distinct idea, #12 is where I would start.
