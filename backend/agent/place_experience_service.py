"""원문 보고와 장소 Identity를 구분하는 읽기 투영. 새 저장소/LLM 호출은 없습니다."""
from dataclasses import dataclass
from hashlib import sha256
import json
from uuid import UUID

from agent.place_schemas import RecordPlaceEventArguments
from agent.semantic_grounding import _source_propositions, _norm
from models.agent_action import AgentAction
from models.message import Message
from agent.place_read_scope import memo,read_scope,prime_histories

KEY = 'place_report_v1'


def report_metadata(arguments, message):
    args = RecordPlaceEventArguments.model_validate(arguments)
    result = dict(source_sha256=sha256(message.content.encode()).hexdigest(),
        arguments_sha256=sha256(args.model_dump_json().encode()).hexdigest(), report=None)
    spans = args.report_spans
    if spans is None:
        return result
    if args.occurred_at is not None:
        raise ValueError('place_report_time_unconfirmed')
    text = message.content
    if (spans.statement.end > len(text) or spans.target.start < spans.statement.start
            or spans.target.end > spans.statement.end or text[spans.target.start:spans.target.end] != args.place_name):
        raise ValueError('place_report_span_invalid')
    quote = text[spans.statement.start:spans.statement.end]
    if not 1 <= len(quote) <= 120:
        raise ValueError('place_report_budget')
    # 공통 직접 발화 검사만 재사용하며 인용 속 1인칭을 본인 경험으로 바꾸지 않습니다.
    claims = tuple(_source_propositions(text))
    selected = tuple(_source_propositions(quote))
    if len(selected) != 1 or selected[0] not in claims:
        raise ValueError('place_report_subject_unconfirmed')
    claim = selected[0]
    target = _norm(args.place_name)
    if claim[0] == 'preference':
        direction = {'좋아':'like', '선호':'like', '싫어':'dislike'}.get(claim[3])
        if (args.kind != 'preference' or claim[4] or args.preference != direction
                or not claim[2].endswith(target)):
            raise ValueError('place_preference_report_mismatch')
    elif claim[0] == 'experience':
        tail = text[spans.target.end:spans.statement.end]
        if args.kind != 'visit' or not tail.startswith('에서'):
            raise ValueError('place_experience_target_unconfirmed')
    else:
        raise ValueError('place_report_kind_unconfirmed')
    purpose = None
    if spans.purpose is not None:
        if spans.purpose.start < spans.statement.start or spans.purpose.end > spans.statement.end:
            raise ValueError('place_purpose_span_invalid')
        purpose = text[spans.purpose.start:spans.purpose.end]
        if not purpose.strip() or len(purpose) > 40:
            raise ValueError('place_purpose_budget')
    result['report'] = dict(quote=quote, purpose=purpose, scope='past' if claim[0] == 'experience' else claim[1],
        basis='USER_REPORTED', kind=claim[0])
    return result


@memo('record_report',lambda db,row:(row.user_id,row.id))
def record_report(db, row):
    """DB의 현재 원문/Action/해석 결과를 재검증합니다. 구형 행에 해시를 추측해 채우지 않습니다."""
    source = db.get(Message, row.message_id, populate_existing=True)
    action = db.get(AgentAction, row.agent_action_id, populate_existing=True)
    if (source is None or action is None or action.status != 'completed'
            or source.role != 'user' or source.user_id != row.user_id
            or source.conversation_id != row.conversation_id
            or action.user_id != row.user_id or action.message_id != source.id
            or action.conversation_id != row.conversation_id
            or (action.tool_name, action.intent, action.mode) != ('record_place_event', 'record_place_event', 'record')):
        raise ValueError('place_report_unavailable')
    stored = (row.metadata_ or {}).get(KEY)
    if stored is None:
        return None, source
    args = RecordPlaceEventArguments.model_validate(action.arguments)
    if (stored != report_metadata(args, source) or row.place_name != args.place_name or row.kind != args.kind
            or row.preference != args.preference or row.occurred_at != args.occurred_at):
        raise ValueError('place_report_changed')
    return stored, source


@dataclass(frozen=True)
class PlaceOrigin:
    owner_id: UUID
    record_id: UUID
    message_id: UUID
    summary: str
    observed_at: object
    snapshot: tuple
    source_ids: tuple = ()
    identity_id: UUID | None = None


@memo('report_rows',lambda db,user_id,now,question:(user_id,now,question))
def report_rows(db, user_id, now, question):
    with read_scope(db):return _report_rows(db,user_id,now,question)


def _report_rows(db, user_id, now, question):
    """허용된 25개 보고 내에서만 충돌을 보존합니다. 이름이 같은 장소를 Identity로 병합하지 않습니다."""
    from agent.place_event_service import list_place_events, resolve_current_situation
    from memory_use_policy_service import authorized_place_events,MemoryUseDenied
    from agent.lv4.place_context import PlaceContext, related_place, place_summary
    situation = resolve_current_situation(db, user_id, now)
    rows = list_place_events(db, user_id, 25, use_purpose='RECOMMENDATION', reference_time=now)
    rows = authorized_place_events(db, user_id, rows, now, 'RECOMMENDATION')
    prime_histories(db,rows)
    checked = []
    for row in rows:
        if row.kind == 'context' and (situation is None or situation.temporal_status != 'current'
                or situation.place_event_id != row.id):
            continue
        try:
            from agent.place_memory_service import project
            row = project(db,row)
            metadata, source = row._effective_metadata, row._effective_source
        except (ValueError, TypeError, KeyError, MemoryUseDenied):
            continue
        report = metadata['report'] if metadata else None
        data = dict(place_name=row.place_name, kind=row.kind, preference=row.preference,
            occurred_at=row.occurred_at, created_at=row.created_at, report=report,confirmed_place_label=row.identity_label)
        item = PlaceContext(**data, relevance=1)
        if related_place(item, question):
            checked.append((row, source, metadata, item))
    # 동명 장소인지 선호 변화인지 확인할 수 없으므로 한쪽을 현재 정답으로 고르지 않습니다.
    directions = {}
    for row, _, _, _ in checked:
        if row.kind == 'preference':
            directions.setdefault(('identity',row.identity_id) if row.identity_id else ('unlinked',row.place_name), set()).add(row.preference)
    history = tuple((str(r.id), sha256(s.content.encode()).hexdigest(), r.updated_at,
        json.dumps(r.metadata_, sort_keys=True), r.kind, r.preference) +
        ((r._place_epoch,) if r.report_revision or r.identity_link_revision else ()) for r, s, _, _ in checked)
    result = []
    for row, source, metadata, item in checked:
        if row.kind == 'preference' and len(directions[('identity',row.identity_id) if row.identity_id else ('unlinked',row.place_name)]) > 1:
            item = item.model_copy(update={'preference_status':'conflict'})
        data = item.model_dump(exclude={'confidence','relevance'})
        if metadata is not None and (row.kind!='context' or row.report_revision or row.identity_link_revision):
            snapshot = ('place-report-v1', row.id, source.id, source.content, source.created_at,
                row.updated_at, json.dumps(row.metadata_, sort_keys=True), history)
            if row.report_revision or row.identity_link_revision:snapshot += (row._place_epoch,)
            data['_place_origin'] = PlaceOrigin(user_id, row.id, source.id, place_summary(item),
                row.occurred_at or row.created_at, snapshot, tuple(dict.fromkeys((row.message_id,source.id))),row.identity_id)
        result.append(data)
    return result


def read_place_source(db, user_id, record_id, now, question):
    return read_place_sources(db,user_id,(record_id,),now,question)[record_id]


def read_place_sources(db, user_id, record_ids, now, question):
    """한 읽기 단계에서 요청한 원천만 돌려줍니다. 이후 검증 단계의 캐시는 아닙니다."""
    from agent.lv4.place_context import place_question
    if not question or not place_question(question):
        raise PermissionError('place_question_unavailable')
    wanted=set(record_ids);found={}
    for row in report_rows(db, user_id, now, question):
        origin = row.get('_place_origin')
        if origin is not None and origin.record_id in wanted:
            found[origin.record_id]=origin
    if set(found)!=wanted:raise PermissionError('place_report_source_unavailable')
    return found
