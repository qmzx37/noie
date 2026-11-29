"""읽기 결과를 최소 Lv4 context로 바꾸는 adapter입니다. 판단/DB 쓰기는 하지 않습니다."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import islice
from hashlib import sha256
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, Field, TypeAdapter

from agent.recommendation_context import recommendation_needed, related_memories
from .collaboration_context import Lv4CollaborationContext
from .critic_context import CriticConstraints
from .place_context import PlaceContext, place_question
from .recommendation_context import MemoryContext, RecommendationContext, RelationshipContext, ScheduleContext, relationship_history_question, relationship_context_requested
from .recommendation_specialist import (prepare_evidence, current_only_request,
    state_context_requested, schedule_context_requested)
from .schemas import ContractModel, ShortText
from .state_context import BodyState, CognitiveState, EmotionState, StateContext
from .object_context import ObjectContext, requested_facets

SOURCES = ("memory", "emotion", "body", "cognitive", "schedule", "relationship", "place", "object")
Provider = Callable[[UUID, str, datetime], list]


@dataclass(frozen=True)
class ContextProviders:
    """같은 소유자/질문으로 조회한 결과를 반환하는 주입 경계입니다. 생성 시 호출하지 않습니다."""

    memory: Provider | None = None
    emotion: Provider | None = None
    body: Provider | None = None
    cognitive: Provider | None = None
    schedule: Provider | None = None
    relationship: Provider | None = None
    place: Provider | None = None
    object: Provider | None = None
    goal: Provider | None = None


class ProviderDiagnostic(ContractModel):
    """빈 결과/제외/미설정/실패를 구분하고 내부 예외와 ID를 노출하지 않습니다."""

    source: Literal["memory", "emotion", "body", "cognitive", "schedule", "relationship", "place", "object", "goal"]
    status: Literal["loaded", "empty", "filtered", "failed", "not_configured", "skipped"]
    count: int = Field(ge=0, le=4)


class ContextBridgeResult(ContractModel):
    """provider 장애는 partial로 추적하고 context만 기존 pipeline에 전달할 수 있습니다."""

    context: Lv4CollaborationContext
    diagnostics: list[ProviderDiagnostic] = Field(min_length=8, max_length=9)
    bridge_status: Literal["COMPLETE", "PARTIAL"]


class Lv4ContextBridge:
    """필요한 필드만 투영하는 read-only adapter입니다. provider는 명시적으로 주입합니다."""

    def __init__(self, providers: ContextProviders) -> None:
        """외부 연결/Agent/전역 registry를 생성하지 않습니다."""
        if not isinstance(providers, ContextProviders):
            raise TypeError("ContextProviders가 필요합니다.")
        if any(value is not None and not callable(value) for value in vars(providers).values()):
            raise TypeError("provider는 callable 또는 None이어야 합니다.")
        self._providers = providers

    def build(self, *, user_id: UUID, current_utterance: str, reference_time: datetime, current_only: bool = False,
            selected_sources=None, task_runtime=None) -> ContextBridgeResult:
        """원문을 수정하지 않고 실패한 source만 unknown으로 남기며 진단을 반환합니다."""
        user_id = TypeAdapter(UUID).validate_python(user_id)
        question = TypeAdapter(ShortText).validate_python(current_utterance)
        now = TypeAdapter(AwareDatetime).validate_python(reference_time)
        if type(current_only) is not bool or (current_only and not current_only_request(question, now)):
            raise ValueError("current_only_request_not_independent")
        values, diagnostics = {}, []
        memory_rows=[]
        sources = SOURCES + (('goal',) if self._providers.goal is not None else ())
        if task_runtime is not None:
            sources = task_runtime.source_order(sources)
        for source in sources:
            provider = getattr(self._providers, source)
            unrelated_relationship = source == "relationship" and not relationship_context_requested(question)
            unrelated_state = source in {"emotion", "body", "cognitive"} and not state_context_requested(question)
            unrelated_schedule = source == "schedule" and not schedule_context_requested(question)
            unrelated_object = source == "object" and not requested_facets(question)
            from .goal_context import requested as goal_requested
            unrelated_goal = source == 'goal' and not goal_requested(question)
            if (task_runtime is not None and not task_runtime.may_read(source)) or (selected_sources is not None and source not in selected_sources) or current_only or unrelated_goal or unrelated_relationship or unrelated_state or unrelated_schedule or unrelated_object or (not recommendation_needed(question) and source != 'object' and not (source == "relationship" and relationship_history_question(question))) or (source == "place" and not place_question(question)):
                status, selected = "skipped", []
            elif provider is None:
                status, selected = "not_configured", []
            else:
                try:
                    # 상위 provider도 bounded read를 수행합니다. 전체 이력을 받지 않습니다.
                    raw = list(islice(provider(user_id, question, now), 25))
                    rows = []
                    for item in raw:
                        data = item.model_dump() if hasattr(item, "model_dump") else item
                        if not isinstance(data, Mapping):
                            raise TypeError("provider는 read 응답 또는 최소 dict를 반환해야 합니다.")
                        if data.get("user_id") is not None and UUID(str(data["user_id"])) != user_id:
                            raise PermissionError("ownership mismatch")
                        rows.append(data)
                    selected = self._project(source, rows, question, now)
                    if source=='memory':memory_rows=rows
                    status = "loaded" if selected else "filtered" if raw else "empty"
                except Exception:
                    # 오류를 '기록 없음'으로 표시하지 않고 내부 오류 문자열도 노출하지 않습니다.
                    status, selected = "failed", []
            values[source] = selected
            diagnostics.append(ProviderDiagnostic(source=source, status=status, count=len(selected)))
            if task_runtime is not None:
                task_runtime.note_read(source, status)
        if len(values['object'])==1 and memory_rows:
            import json
            item=values['object'][0];origin=item._origin
            if isinstance(origin,dict):
                ids=set(origin['messages']);quotes={f['quote'].strip(' .!?') for f in json.loads(item.summary)['history']}
                proposed=[{**row,**({'object_report_ref':'object_0'} if row['content'].strip(' .!?') in quotes
                    and ids & set(row.get('_source_message_ids',())) else {})} for row in memory_rows]
                values['memory']=self._project('memory',proposed,question,now)
                diagnostics=[d.model_copy(update={'status':'loaded' if values['memory'] else d.status,'count':len(values['memory'])})
                    if d.source=='memory' else d for d in diagnostics]
        if values['relationship'] and values['memory']:
            from .relationship_advice import memory_preference
            for index,memory in enumerate(values['memory']):
                if memory_preference(memory.content,question) is None:continue
                sources={sid for row in memory_rows if row['content']==memory.content for sid in row.get('_source_message_ids',())}
                refs=[f'relationship_{i}' for i,item in enumerate(values['relationship']) if item._source_origin is not None
                    and sources & {str(sid) for sid in item._source_origin.message_ids}]
                if len(refs)==1:values['memory'][index]=memory.model_copy(update={'relationship_report_ref':refs[0]})
            values['memory']=[memory for memory in values['memory'] if memory_preference(memory.content,question) is None
                or memory.relationship_report_ref is not None]
            diagnostics=[d.model_copy(update={'status':'loaded' if values['memory'] else 'filtered','count':len(values['memory'])})
                if d.source=='memory' else d for d in diagnostics]
        state = StateContext(as_of=now, max_age_seconds=7200, **{name: values[name][0] if values[name] else None for name in ("emotion", "body", "cognitive")})
        context = Lv4CollaborationContext(current_utterance=question, reference_time=now, state_context=state,
            relevant_constraints=CriticConstraints(memories=values["memory"], schedules=values["schedule"], relationships=values["relationship"],goals=values.get('goal',[])), places=values["place"], objects=values['object'])
        context._current_only = current_only
        if state.body is not None and state.body.source_ref == "body_source":
            context._body_origin = state.body._body_origin
        if state.emotion is not None and state.emotion.source_ref == "emotion_source":
            context._emotion_origin = state.emotion._emotion_origin
        if state.cognitive is not None and state.cognitive.source_ref == "cognitive_source":
            context._cognitive_origin = state.cognitive._cognitive_origin
        return ContextBridgeResult(context=context, diagnostics=diagnostics, bridge_status="PARTIAL" if any(item.status in {"failed", "not_configured"} for item in diagnostics) else "COMPLETE")

    @staticmethod
    def _project(source: str, rows: list[Mapping], question: str, now: datetime) -> list:
        """기존 schema/관련성 helper를 재사용하고 ID/metadata는 허용 필드에 포함하지 않습니다."""
        if source == 'goal':
            from .goal_context import GoalContext,GoalOrigin,related
            values=[]
            for row in rows[:1]:
                origin=row.get('_goal_origin')
                item=GoalContext(statement=row['statement'],reported_at=row['reported_at'])
                if not isinstance(origin,GoalOrigin) or item.statement!=origin.statement or item.reported_at!=origin.reported_at:
                    raise PermissionError('goal_projection_changed')
                if not related(item.statement,question) or item.reported_at>now:continue
                item._origin=origin;values.append(item)
            return values
        if source == 'object':
            items=[]
            for row in rows[:1]:
                item=ObjectContext(label=row['label'],summary=row['summary'])
                item._origin=row.get('_object_origin')
                items.append(item)
            return items
        if source in {"emotion", "body", "cognitive"}:
            model = {"emotion": EmotionState, "body": BodyState, "cognitive": CognitiveState}[source]
            observations = []
            for row in rows:
                when = row.get("observed_at", row.get("created_at"))
                when = TypeAdapter(AwareDatetime).validate_python(when) if when is not None else None
                if when is not None and not now-timedelta(minutes=120) <= when <= now:
                    continue
                data = {name: row[name] for name in model.model_fields if name in row and name != "observed_at"}
                if source == "cognitive" and row.get("_cognitive_origin") is not None:
                    from .read_providers import CognitiveOrigin
                    from .state_specialist import AXES
                    origin = row["_cognitive_origin"]
                    if (not isinstance(origin, CognitiveOrigin) or origin.recorded_at != when
                            or origin.values != tuple(row.get(key) for key in (*AXES["cognitive"], "confidence"))):
                        raise PermissionError("cognitive_projection_changed")
                    data.update(source_ref="cognitive_source", recorded_at=origin.recorded_at)
                    observation = model(**data, observed_at=None)
                    observation._cognitive_origin = origin
                elif source == "emotion" and row.get("_emotion_origin") is not None:
                    from .read_providers import EmotionOrigin
                    from .state_specialist import AXES
                    origin = row["_emotion_origin"]
                    if (not isinstance(origin, EmotionOrigin) or origin.recorded_at != when
                            or origin.values != tuple(row.get(key) for key in (*AXES["emotion"], "confidence"))):
                        raise PermissionError("emotion_projection_changed")
                    # The stored dominant label is private provenance, not a newly inferred input.
                    data.update(source_ref="emotion_source", recorded_at=origin.recorded_at, dominant_emotion=None)
                    observation = model(**data, observed_at=None)
                    observation._emotion_origin = origin
                elif source == "body" and row.get("_body_origin") is not None:
                    from .read_providers import BodyOrigin
                    origin = row["_body_origin"]
                    from .state_specialist import AXES
                    if (not isinstance(origin, BodyOrigin) or origin.recorded_at != when
                            or origin.values != tuple(row.get(key) for key in (*AXES["body"], "confidence"))):
                        raise PermissionError("body_projection_changed")
                    data.update(source_ref="body_source", recorded_at=origin.recorded_at)
                    observation = model(**data, observed_at=None)
                    observation._body_origin = origin
                else:
                    observation = model(**data, observed_at=when)
                observations.append(observation)
            return sorted(observations, key=lambda item: getattr(item, "recorded_at", None) or item.observed_at or datetime.min.replace(tzinfo=now.tzinfo), reverse=True)[:1]
        if source == "memory":
            memories = [MemoryContext(content=row["content"][:500], relevance=row["relevance"], confidence=row.get("confidence"), observed_at=row.get("observed_at"),object_report_ref=row.get('object_report_ref')) for row in rows]
            valid = [item for item in memories if item.relevance >= 0.55 and (item.observed_at is None or item.observed_at <= now)]
            from .recommendation_context import selected_memories
            return selected_memories(valid, question)
        if source == "place":
            places = [PlaceContext(**{key: row[key] for key in PlaceContext.model_fields if key in row and key != "relevance"}, relevance=row.get("relevance", 1.0)) for row in rows]
            for item, row in zip(places, rows):
                item._source_origin = row.get('_place_origin')
            # 개수 제한 전에 기존 필터를 적용하여 관련 후보가 앞선 무관 후보에 밀리지 않게 합니다.
            return [item for item in places if any(e.source_type == "place" for e in prepare_evidence(RecommendationContext(current_utterance=question, reference_time=now, places=[item])))][:3]
        if source == "schedule":
            items = [ScheduleContext(title=row["title"][:500], start_at=row["start_at"], end_at=row.get("end_at"), relevance=row.get("relevance", 1.0)) for row in rows]
            for item,row in zip(items,rows):item._origin=row.get('_schedule_origin')
            items.sort(key=lambda item: item.start_at)
            return [item for item in items if any(e.source_type == "schedule" for e in prepare_evidence(RecommendationContext(current_utterance=question, reference_time=now, schedules=[item])))][:3]
        temporal_fields = ("temporal_kind", "temporal_resolution", "time_markers", "chronology_known", "current_claim", "historical_report",
            "personal_meanings", "relationship_type", "meaning_relation_type")
        items = [RelationshipContext(person_label=row["person_label"], identity_kind=row.get("identity_kind"), summary=row.get("summary", row.get("relationship_statement")), record_kind=row["record_kind"], temporal_scope=row["temporal_scope"], confidence=row.get("confidence"), relevance=row.get("relevance", 1.0), observed_at=row.get("observed_at"), reported_at=row.get("reported_at"), recorded_at=row.get("recorded_at", row.get("created_at")), identity_anchor_label=row.get("identity_anchor_label"), identity_link_basis=row.get("identity_link_basis"), superseded_by_correction=row.get("superseded_by_correction", False), **{key: row[key] for key in temporal_fields if key in row}) for row in rows]
        for item, row in zip(items, rows):
            item._source_guard = row.get("_relationship_guard")
            item._source_owner = row.get("_relationship_owner")
            item._source_origin = row.get("_relationship_origin")
            item._source_projection_sha256 = sha256(item.model_dump_json().encode()).hexdigest()
        return [item for item in items if any(e.source_type == "relationship" for e in prepare_evidence(RecommendationContext(current_utterance=question, reference_time=now, relationships=[item])))][:3]
