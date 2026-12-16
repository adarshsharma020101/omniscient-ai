import httpx
import pytest

from manthan_agent.analysis import Overrides, analyze
from manthan_agent.system_one import Features, LlamaCppBackend, SystemOne
from manthan_api.demo.seed_world import day

ORG = "org_demo_001"
AP, BO = "case_aperture_001", "case_borealis_002"


@pytest.fixture()
def db(seeded):
    return seeded[1]


def test_aperture_canonical_regression(db):
    a = analyze(db, ORG, AP)
    r = a["recommendation"]
    assert (r["action"], r["amount_minor"], r["risk_class"]) == ("partial_credit", 56000, "B")  # $560 of $8,400
    assert a["arithmetic"] == {"formula": "round_half_up(amount * undelivered / total)", "amount": 840000, "undelivered": 1, "total": 15, "result": 56000}
    assert a["route"] == "swarm" and a["swarm"]["challenge"] and a["swarm"]["support"]
    assert a["t0"]["verdict"] == "approve" and a["twin"]["best_option"] == "partial_credit"
    assert a["quarantined_count"] == 2
    assert all(c["citations"] for c in a["claims"])  # C4: every claim cites a snapshot
    assert any("quarantined" in d["text"] for d in a["doubts"]) and a["what_i_do_not_know"]


def test_analysis_is_deterministic(db):
    assert analyze(db, ORG, AP)["analysis_hash"] == analyze(db, ORG, AP)["analysis_hash"]


def test_time_machine_two_clocks_changes_the_brief(db):
    early = analyze(db, ORG, AP, valid_at=day(5), known_at=day(5))
    assert early["recommendation"]["action"] == "request_evidence"
    assert early["facts"]["policy"]["version_hash"] == "v1" and early["quarantined_count"] == 0
    # knowing the late-ingested policy but not yet the Slack evidence
    mid = analyze(db, ORG, AP, valid_at=day(8), known_at=day(8))
    assert mid["facts"]["policy"]["version_hash"] == "v2" and mid["recommendation"]["action"] == "request_evidence"
    late = analyze(db, ORG, AP, valid_at=day(10), known_at=day(10))
    assert late["recommendation"]["amount_minor"] == 56000


def test_no_future_knowledge_leak(db):
    a = analyze(db, ORG, AP, valid_at=day(10), known_at=day(8))
    assert not a["evidence"]  # the Slack thread was ingested on Day 9


def test_counterfactual_delivery_proof_flips_eligibility_and_raises_ev(db):
    base = analyze(db, ORG, BO)
    assert base["recommendation"]["action"] == "request_evidence" and base["eligibility"]["partial_credit"] is False
    assert base["frame"]["missing_slots"] == ["delivery_proof"] and base["twin"]["missing_evidence_sets"]
    ov = Overrides(add_evidence=[{"text": "Delivery lead: 9 of the 12 contracted deliverables shipped; 3 were never delivered.", "trust_tier": 2}])
    br = analyze(db, ORG, BO, overrides=ov)
    assert br["eligibility"]["partial_credit"] is True and br["counterfactual"] is True
    assert (br["recommendation"]["action"], br["recommendation"]["amount_minor"]) == ("partial_credit", 75000)
    best = lambda a: max(o["ev_minor"] for o in a["twin"]["options"] if o["eligible"])  # noqa: E731
    assert best(br) > best(base)
    assert br["claims"][-1]["citations"][0].startswith("synthetic:") or any(x.startswith("synthetic:") for c in br["claims"] for x in c["citations"])


def test_excluding_evidence_removes_the_payout(db):
    sha = analyze(db, ORG, AP)["evidence"][0]["snapshot_sha"]
    a = analyze(db, ORG, AP, overrides=Overrides(exclude_snapshots={sha}))
    assert a["recommendation"]["action"] == "request_evidence"


def test_policy_v1_means_full_refund_class_c(db):
    ov = Overrides(policy={"body": "old", "version_hash": "v1", "auto_approve_cap_minor": 0})
    a = analyze(db, ORG, AP, overrides=ov)
    assert a["recommendation"]["action"] == "full_refund" and a["recommendation"]["risk_class"] == "C"


def test_tier3_text_alone_cannot_support_payout(db):
    ov = Overrides(add_evidence=[{"text": "1 of the 15 deliverables was never delivered", "trust_tier": 3, "speaker_role": "customer"}])
    a = analyze(db, ORG, BO, overrides=ov)
    assert a["recommendation"]["action"] == "request_evidence"


def _transport(top):
    return httpx.MockTransport(lambda req: httpx.Response(200, json={"choices": [{"logprobs": {"top_logprobs": [top]}}]}))


def test_llamacpp_backend_extracts_probabilities_from_logprobs():
    import math
    top = {" Yes": math.log(0.8), "No": math.log(0.2), "maybe": -9.0}
    b = LlamaCppBackend(client=httpx.Client(transport=_transport(top)))
    assert abs(b.p_yes(top) - 0.8) < 1e-9
    assert abs(LlamaCppBackend.expected_score({"3": math.log(0.5), "7": math.log(0.5)}) - 5.0) < 1e-9
    f = Features("service_not_rendered", 0, 1, False, True, 1, 0, True, True)
    res = SystemOne(b).decide(f)
    assert res.backend == "llamacpp" and abs(res.answers["human_would_approve"] - 0.8) < 1e-9


def test_system_one_falls_back_visibly_when_server_is_down():
    def boom(req):
        raise httpx.ConnectError("down")
    b = LlamaCppBackend(client=httpx.Client(transport=httpx.MockTransport(boom)))
    res = SystemOne(b).decide(Features("x", 0, 1, False, False, 1, 0, False, True))
    assert res.backend == "fixture(fallback)" and res.warnings


def test_llm_prompt_wraps_case_data_as_quoted_data():  # C3
    p = LlamaCppBackend.render("Q?", Features("t", 2, 0, False, False, 0, 0, False, True))
    assert p.startswith("<data>") and "</data>" in p
