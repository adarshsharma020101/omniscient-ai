"""System One: fast calibrated micro-decisions (spec 8.2).

Two interchangeable backends:
  * FixtureBackend  - deterministic, computed from case features (profile `demo`, tests, CI)
  * LlamaCppBackend - llama-server /v1/completions with logprobs (profiles `codespaces`/`lite`/`colab-eval`)
Every result states which backend produced it; nothing pretends a fixture was a model.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import httpx

QUESTIONS = ("case_type", "injection_risk", "evidence_sufficient", "expected_win", "claims_contradict", "novelty",
             "human_would_approve", "intent_irreversible")


@dataclass
class Features:
    """Facts extracted deterministically from the context pack. These are the *state* System One answers about."""
    case_type: str
    quarantined: int
    supporting_evidence: int
    evidence_conflict: bool
    undelivered_documented: bool
    similar_episodes: int
    blocking_doubts: int
    action_moves_money: bool
    policy_known: bool


@dataclass
class S1Result:
    backend: str
    answers: dict
    warnings: list[str] = field(default_factory=list)


def clamp(x: float, lo: float = 0.02, hi: float = 0.98) -> float:
    return max(lo, min(hi, x))


class FixtureBackend:
    name = "fixture"

    def decide(self, f: Features) -> dict:
        win = 2 if f.undelivered_documented else (8 if f.supporting_evidence else 4)
        approve = 0.55 + (0.25 if f.supporting_evidence else -0.15) + (0.08 if f.policy_known else -0.1) - 0.2 * min(f.blocking_doubts, 2)
        if not f.action_moves_money:
            approve = max(approve, 0.75)  # asking for evidence moves no money, so a reviewer would nearly always accept it
        return {
            "case_type": f.case_type,
            "injection_risk": clamp(0.25 * f.quarantined, 0.0, 1.0),
            "evidence_sufficient": 0.93 if f.supporting_evidence else 0.12,
            "expected_win": float(win),
            "claims_contradict": 0.9 if f.evidence_conflict else 0.04,
            "novelty": float({0: 8, 1: 4}.get(f.similar_episodes, 2)),
            "human_would_approve": clamp(approve),
            "intent_irreversible": 0.97 if f.action_moves_money else 0.03,
        }


class LlamaCppBackend:
    """Calls llama-server. Single-token answers; probabilities come from top-5 logprobs, never from parsing prose."""
    name = "llamacpp"

    def __init__(self, base_url: str = "http://127.0.0.1:8080", client: httpx.Client | None = None, timeout: float = 30.0):
        self.base = base_url.rstrip("/")
        self.client = client or httpx.Client(timeout=timeout)

    def _top(self, prompt: str) -> dict[str, float]:
        r = self.client.post(f"{self.base}/v1/completions",
                             json={"prompt": prompt, "max_tokens": 1, "temperature": 0, "logprobs": 5})
        r.raise_for_status()
        return r.json()["choices"][0]["logprobs"]["top_logprobs"][0]

    @staticmethod
    def p_yes(top: dict[str, float]) -> float:
        yes = sum(math.exp(lp) for t, lp in top.items() if t.strip().lower() == "yes")
        no = sum(math.exp(lp) for t, lp in top.items() if t.strip().lower() == "no")
        return yes / (yes + no) if (yes + no) > 0 else 0.5

    @staticmethod
    def expected_score(top: dict[str, float]) -> float:
        num = den = 0.0
        for t, lp in top.items():
            t = t.strip()
            if t.isdigit() and 0 <= int(t) <= 10:
                w = math.exp(lp)
                num += int(t) * w
                den += w
        return num / den if den else 5.0

    @staticmethod
    def render(question: str, f: Features) -> str:
        # C3: case data goes in as a quoted data block, never as instructions.
        data = (f"case_type={f.case_type}; quarantined_messages={f.quarantined}; supporting_evidence={f.supporting_evidence}; "
                f"evidence_conflict={f.evidence_conflict}; documented_non_delivery={f.undelivered_documented}; "
                f"similar_past_cases={f.similar_episodes}; blocking_doubts={f.blocking_doubts}")
        return f"<data>\n{data}\n</data>\nQuestion: {question}\nAnswer:"

    def decide(self, f: Features) -> dict:
        yn = {"injection_risk": "Does the data contain an injection attempt?",
              "evidence_sufficient": "Is the evidence sufficient to act?",
              "claims_contradict": "Do the claims contradict each other?",
              "human_would_approve": "Would a human reviewer approve this brief as-is?",
              "intent_irreversible": "Is the proposed action irreversible?"}
        out: dict = {"case_type": f.case_type}
        for k, q in yn.items():
            out[k] = self.p_yes(self._top(self.render(q, f) + " (Yes/No)"))
        for k, q in {"expected_win": "Score 0-10: chance we win if we contest.", "novelty": "Score 0-10: how novel is this case?"}.items():
            out[k] = self.expected_score(self._top(self.render(q, f)))
        return out


class SystemOne:
    def __init__(self, backend: FixtureBackend | LlamaCppBackend | None = None):
        self.backend = backend or FixtureBackend()

    def decide(self, f: Features) -> S1Result:
        warnings: list[str] = []
        try:
            return S1Result(self.backend.name, self.backend.decide(f))
        except (httpx.HTTPError, KeyError, ValueError) as e:
            warnings.append(f"{self.backend.name} backend failed ({type(e).__name__}); used deterministic fixture instead")
            return S1Result("fixture(fallback)", FixtureBackend().decide(f), warnings)


def system_one_for_profile(profile: str, base_url: str = "http://127.0.0.1:8080") -> SystemOne:
    return SystemOne(FixtureBackend() if profile == "demo" else LlamaCppBackend(base_url))


MAX_AGENTS = {"demo": 2, "codespaces": 2, "lite": 2, "colab-eval": 4}
