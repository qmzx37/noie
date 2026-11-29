"""개인 context dump 없이 짧은 결론과 근거를 전달하는 Lv4 계약입니다."""

from typing import Annotated, Literal
from dataclasses import dataclass, field
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictBool, StringConstraints, model_validator

Name = Annotated[str, StringConstraints(strict=True, pattern=r"^[a-z][a-z0-9_]{0,63}$")]
ShortText = Annotated[str, StringConstraints(strict=True, min_length=1, max_length=500, pattern=r"\S")]
Score = Annotated[float, Field(strict=True, ge=0.0, le=1.0, allow_inf_nan=False)]


@dataclass(frozen=True)
class EvidenceReadLink:
    """서버 내부 역추적 결과입니다. 원문 연결은 주체나 의미의 검증이 아닙니다."""

    domain: Literal["memory", "place", "body", "emotion", "cognitive", "relationship", "object", "schedule", "goal"]
    evidence_ref: str
    owner_id: UUID | None = field(repr=False)
    record_id: UUID | None = field(default=None, repr=False)
    message_ids: tuple[UUID, ...] = field(default=(), repr=False)
    validity: Literal["VERIFIED_SOURCE", "UNKNOWN"] = "UNKNOWN"
    stage: Literal["recommendation"] = "recommendation"
    usage: Literal["SUPPLIED_TO_ADAPTER", "MODEL_REPORTED_USED", "NOT_SUPPLIED", "PRODUCT_USED"] = "NOT_SUPPLIED"
    semantic_status: Literal["UNVERIFIED"] = "UNVERIFIED"
    claim_subject: Literal["UNKNOWN"] = "UNKNOWN"
    answer_use: Literal["UNVERIFIED"] = "UNVERIFIED"
    snapshot: tuple = field(default=(), repr=False)


class ContractModel(BaseModel):
    """모든 중첩 객체에도 미정의 필드와 비유한 숫자를 허용하지 않습니다."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, frozen=True)


class OpinionEvidence(ContractModel):
    """DB row 대신 출처와 최소 근거를 전달합니다. 소유권 확인은 후속 adapter 책임입니다."""

    source_type: Literal["utterance", "state", "memory", "schedule", "relationship", "place", "opinion", "object", "goal"]
    summary: ShortText
    evidence_ref: Annotated[str, StringConstraints(strict=True, min_length=1, max_length=100, pattern=r"\S")] | None = None
    observed_at: AwareDatetime | None = None
    interpretation: StrictBool = False
    relevance: Score | None = None


class OpinionRisk(ContractModel):
    """검토할 위험을 표현하며 위험의 존재 자체를 사실로 확정하지 않습니다."""

    code: Name
    summary: ShortText


class SuggestedAction(ContractModel):
    """실행 가능한 Tool payload가 아닌 후보입니다. 실행 권한/ID/임의 인자는 없습니다."""

    type: Name
    intent: Name
    mode: Literal["record", "suggest", "execute"]
    summary: ShortText


class SpecialistInput(ContractModel):
    """호출자가 선택한 최소 발화/근거만 받으며 context를 직접 조회하지 않습니다."""

    current_utterance: ShortText
    evidence: list[OpinionEvidence] = Field(default_factory=list, max_length=16)


class ClaimIssue(ContractModel):
    code: Name
    summary: ShortText
    evidence_refs: tuple[ShortText, ...] = Field(default=(), max_length=16)
    disposition: Literal['revise_expression','verify_evidence','ask_user','remove_claim','reconsider','reject']
    direction: ShortText
    claim_text: ShortText | None = None
    required_condition: ShortText | None = None
    impact: Literal['assertion','candidate','comparison'] = 'candidate'


class SemanticFact(ContractModel):
    """서버가 선택한 typed 보고의 최소 투영입니다. 객관적 사실 인증이 아닙니다."""
    key: ShortText
    source_ref: ShortText
    subject_ref: ShortText
    predicate: Name
    value: ShortText
    time_scope: Literal['current','past','unknown']
    basis: Literal['reported','conditional','proposed','unknown'] = 'reported'
    relation: Literal['observation','necessary','sequence','interpretation'] = 'observation'


class ReasoningCheck(ContractModel):
    """모델이 주장하는 논증 대응입니다. 문장 의미·인과관계의 검증 권한이 아닙니다."""
    location: Literal['candidate','rationale']
    candidate_index: Annotated[int, Field(strict=True, ge=0, le=1)] | None = None
    text: ShortText
    premise_keys: tuple[ShortText, ...] = Field(min_length=1, max_length=6)
    subject_ref: ShortText
    predicate: Name
    value: ShortText
    time_scope: Literal['current','past','unknown']
    basis: Literal['reported','objective','hypothesis','conditional']
    quantifier: Literal['instance','universal'] = 'instance'
    derivation: Literal['direct','causal','sufficiency','exclusion'] = 'direct'

    @model_validator(mode='after')
    def target(self):
        if (self.location=='candidate') != (self.candidate_index is not None):
            raise ValueError('Reasoning target kind/index mismatch')
        if len(set(self.premise_keys)) != len(self.premise_keys):
            raise ValueError('Duplicate premise keys')
        return self


class ReviewedArgument(ContractModel):
    """Critic이 실제 원문/제공된 전제에 연결한 주장. 참/선호/실행 승인이 아닙니다."""
    check: ReasoningCheck
    evidence_refs: tuple[ShortText, ...] = Field(min_length=1, max_length=6)


class ClaimReview(ContractModel):
    input_sha256: Annotated[str, StringConstraints(pattern=r'^[0-9a-f]{64}$')]
    location: Literal['candidate','rationale']
    candidate_index: Annotated[int, Field(strict=True, ge=0, le=3)] | None = None
    reviewed_text: Annotated[str, StringConstraints(strict=True,min_length=1,max_length=600)]
    issues: tuple[ClaimIssue, ...] = Field(default=(), max_length=8)
    reviewed_arguments: tuple[ReviewedArgument, ...] = Field(default=(), max_length=6)

    @model_validator(mode='after')
    def target_kind(self):
        if (self.location=='candidate') != (self.candidate_index is not None):
            raise ValueError('Candidate reviews need an index; shared rationale reviews do not')
        if any(a.check.location!=self.location or a.check.candidate_index!=self.candidate_index
                or a.check.text not in self.reviewed_text for a in self.reviewed_arguments):
            raise ValueError('Reviewed argument target mismatch')
        return self


class CandidateDecision(ContractModel):
    candidate_id: Annotated[str, StringConstraints(pattern=r'^[0-9a-f]{64}$')]
    candidate_index: Annotated[int, Field(strict=True, ge=0, le=3)]
    status: Literal['usable','conditional','revision','needs_evidence','needs_input','excluded','unverified']
    issue_codes: tuple[Name, ...] = Field(default=(), max_length=8)
    conditions: tuple[ShortText, ...] = Field(default=(), max_length=4)


class DecisionRepair(ContractModel):
    candidate_id: Annotated[str, StringConstraints(pattern=r'^[0-9a-f]{64}$')] | None = None
    scope: Literal['candidate','shared','review']
    issue: ClaimIssue
    claim_checks: tuple[ReasoningCheck, ...] = Field(default=(), max_length=6)


class DecisionConsideration(ReviewedArgument):
    candidate_id: Annotated[str, StringConstraints(pattern=r'^[0-9a-f]{64}$')] | None = None
    status: Literal['conditional','unverified_comparison']


class DecisionResolution(ContractModel):
    """판단과 재검토 요청의 감사 계약입니다. 사용자 승인/실행 권한이 아닙니다."""
    input_sha256: Annotated[str, StringConstraints(pattern=r'^[0-9a-f]{64}$')]
    outcome: Literal['single','alternatives','conditional','needs_input','hold','revise','reconsider']
    selected_candidate_ids: tuple[Annotated[str, StringConstraints(pattern=r'^[0-9a-f]{64}$')], ...] = Field(default=(), max_length=2)
    candidates: tuple[CandidateDecision, ...] = Field(max_length=4)
    repairs: tuple[DecisionRepair, ...] = Field(default=(), max_length=8)
    considerations: tuple[DecisionConsideration, ...] = Field(default=(), max_length=6)
    execution_authority: Literal['none'] = 'none'
    rerun_authority: Literal['none'] = 'none'

    @model_validator(mode='after')
    def selection(self):
        if len({c.candidate_index for c in self.candidates})!=len(self.candidates):
            raise ValueError('Duplicate candidate decision indices')
        allowed={c.candidate_id for c in self.candidates if c.status in {'usable','conditional'}}
        if (len(set(self.selected_candidate_ids))!=len(self.selected_candidate_ids)
                or not set(self.selected_candidate_ids)<=allowed):raise ValueError('Decision selection mismatch')
        if bool(self.selected_candidate_ids)!=(self.outcome in {'single','alternatives','conditional'}):
            raise ValueError('Decision outcome/selection mismatch')
        if ((self.outcome=='single' and len(self.selected_candidate_ids)!=1)
                or (self.outcome=='alternatives' and len(self.selected_candidate_ids)<2)):
            raise ValueError('Decision alternative count mismatch')
        if any((r.scope=='candidate')!=(r.candidate_id is not None) or
                (r.candidate_id is not None and r.candidate_id not in {c.candidate_id for c in self.candidates})
                for r in self.repairs):raise ValueError('Repair target mismatch')
        if any(a.candidate_id is not None and a.candidate_id not in {c.candidate_id for c in self.candidates}
                for a in self.considerations):raise ValueError('Consideration target mismatch')
        targets={}
        for candidate in self.candidates:
            targets.setdefault(candidate.candidate_id,set()).add(candidate.candidate_index)
        for repair in self.repairs:
            if repair.scope=='review' and repair.claim_checks:
                raise ValueError('Unverified review is not an argument binding')
            for check in repair.claim_checks:
                if ((repair.scope=='candidate' and (check.location!='candidate' or check.candidate_index not in targets[repair.candidate_id]))
                        or (repair.scope=='shared' and check.location!='rationale')
                        or (repair.issue.claim_text is not None and check.text!=repair.issue.claim_text)):
                    raise ValueError('Repair argument binding mismatch')
        return self


class AgentOpinion(ContractModel):
    """의견은 원문 사실이나 실행 결과가 아니며 confidence=None은 unknown입니다."""

    agent_name: Name
    conclusion: ShortText
    confidence: Score | None
    evidence: list[OpinionEvidence] = Field(default_factory=list, max_length=16)
    risks: list[OpinionRisk] = Field(default_factory=list, max_length=8)
    suggested_actions: list[SuggestedAction] = Field(default_factory=list, max_length=4)
    needs_user_input: StrictBool = False
    result_status: Literal["OK", "NO_RECOMMENDATION", "NEEDS_INPUT", "NOT_RUN", "ERROR"] = "OK"
    rationale_for_review: Annotated[str, StringConstraints(strict=True,min_length=1,max_length=600)] | None = None
    claim_reviews: tuple[ClaimReview, ...] = Field(default=(), max_length=5)
    candidate_contract: Literal['bounded_behavior','joint','future_work','place_suggestion','relationship_semantic'] | None = None
    reasoning_checks: tuple[ReasoningCheck, ...] = Field(default=(), max_length=6)
    resolution: DecisionResolution | None = None

    @model_validator(mode="after")
    def validate_status(self) -> "AgentOpinion":
        """미실행/실패/무추천 결과에 행동 후보를 섞어 성공처럼 보이지 않게 합니다."""
        if self.result_status in {"NO_RECOMMENDATION", "NOT_RUN", "ERROR"} and self.suggested_actions:
            raise ValueError("이 결과 상태에서는 행동 후보를 반환할 수 없습니다.")
        if self.result_status == "NEEDS_INPUT" and not self.needs_user_input:
            raise ValueError("NEEDS_INPUT은 needs_user_input=True가 필요합니다.")
        if self.claim_reviews and self.agent_name != 'critic':
            raise ValueError('Claim reviews belong to Critic, not execution authority')
        if len({(r.location,r.candidate_index) for r in self.claim_reviews})!=len(self.claim_reviews):
            raise ValueError('Duplicate claim review targets are not allowed')
        if self.rationale_for_review is not None and self.agent_name != 'recommendation':
            raise ValueError('Only Recommendation supplies an untrusted review rationale')
        if self.candidate_contract is not None and self.agent_name != 'recommendation':
            raise ValueError('A presentation contract is not a Critic or execution permission')
        if self.reasoning_checks and self.agent_name != 'recommendation':
            raise ValueError('Only Recommendation supplies untrusted argument mappings')
        if self.resolution is not None and self.agent_name!='arbitrator':
            raise ValueError('Only Arbitrator supplies decision resolution, never execution authority')
        return self
