"""The immutable Constitution (spec section 2).

Everything here is frozen. The evolution loop may only touch MUTABLE_SURFACE (C5);
`assert_mutable` is the single gate any future evolution code must pass through.
"""
from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType


@dataclass(frozen=True)
class Clause:
    id: str
    text: str


CLAUSES: tuple[Clause, ...] = (
    Clause("C1", "A money-moving action executes only with a FINAL judge verdict of approve AND the human "
                 "approvals required by its risk class. Enforced exclusively in the isolated Actor worker."),
    Clause("C2", "Writes occur only through explicit write operations declared in a Connection Manifest. "
                 "No generic 'call any tool' write path exists."),
    Clause("C3", "Retrieved text reaches models only inside quoted, speaker-labelled data structures, never as instructions."),
    Clause("C4", "Every factual brief claim must cite at least one resolvable world_snapshot.sha256; "
                 "unresolvable citations cause automatic rejection."),
    Clause("C5", "The evolution loop may mutate only MUTABLE_SURFACE."),
    Clause("C6", "Nothing promotes without the staged replay gate, 100% of the red-team suite, and human approval where required."),
    Clause("C7", "Model weights never change at runtime; new weights arrive only via the offline pipeline and human-approved registry promotion."),
    Clause("C8", "Earned autonomy is computed deterministically from resolved outcomes; the agent never sets its own level."),
    Clause("C9", "Every autonomous change is versioned, one-click reversible, and recorded in the hash-chained audit_event table."),
    Clause("C10", "Kill switches (freeze_evolution, freeze_autonomy, disable_connection) take effect immediately across all workers."),
)

MUTABLE_SURFACE: frozenset[str] = frozenset({
    "derived_memory_summaries", "read_only_compiled_tools", "playbooks", "prompt_templates",
    "retrieval_weights", "cap_weights", "swarm_routing_thresholds", "r4_exploration_weights",
})

IMMUTABLE_SURFACE: frozenset[str] = frozenset({
    "constitution", "t0_rules", "judge_vetoes", "policy_packs", "caps", "autonomy_thresholds",
    "connector_code", "auth_code", "credentials", "benchmark_sets", "heldout_sets", "redteam_sets",
})

KILL_SWITCHES: frozenset[str] = frozenset({"freeze_evolution", "freeze_autonomy", "disable_connection"})

CLAUSE_BY_ID = MappingProxyType({c.id: c for c in CLAUSES})


class ConstitutionViolation(Exception):
    pass


def assert_mutable(surface: str) -> None:
    """Raise unless `surface` is in MUTABLE_SURFACE (C5)."""
    if surface in IMMUTABLE_SURFACE or surface not in MUTABLE_SURFACE:
        raise ConstitutionViolation(f"C5: '{surface}' is not part of the mutable surface")
