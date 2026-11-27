"""사용자 소유권과 활성 사용자 정책을 적용한 Place 읽기 서비스입니다."""

from uuid import UUID
from datetime import timedelta
from sqlalchemy import select, or_
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from models.place_event import PlaceEvent
from models.user import User
from models.message import Message
from models.conversation import Conversation
from models.agent_action import AgentAction
from agent.place_schemas import CurrentSituation, RecordPlaceEventArguments, explicit_context_statement
from agent.place_report import parse_place_report, PLACE_REPORT_CUES


class PlaceEventNotFoundError(Exception):
    """존재하지 않거나 다른 사용자의 기록입니다."""


class PlaceEventDatabaseError(Exception):
    """외부 응답에서 DB 내부 내용을 숨기기 위한 오류입니다."""


def resolve_current_situation(db: Session, user_id: UUID, as_of) -> CurrentSituation | None:
    """Resolve by source time before relevance; pending reports never revive old places."""
    if as_of.utcoffset() is None:
        raise ValueError("aware_reference_time_required")
    cutoff = as_of - timedelta(minutes=120)
    from memory_use_policy_service import MemoryUseDenied
    with db.no_autoflush:
        sources = list(db.scalars(select(Message).join(Conversation).join(User, User.id == Conversation.user_id).where(
            Message.user_id == user_id, Message.role == "user", Conversation.user_id == user_id,
            Conversation.deleted_at.is_(None), User.deleted_at.is_(None), Message.created_at <= as_of,
            Message.created_at > cutoff,
            or_(*(Message.content.contains(cue, autoescape=True) for cue in PLACE_REPORT_CUES)),
        ).order_by(Message.created_at.desc(), Message.id.desc()).limit(26)))
        frames = [(source, parse_place_report(source.content)) for source in sources]
        frames = [(source, frame) for source, frame in frames if frame is not None]
        reports = [(source, frame.context()) for source, frame in frames if frame.context() is not None]
        from models.place_memory import PlaceReportRevision
        replaced_sources=set(db.scalars(select(PlaceEvent.message_id).join(PlaceReportRevision,
            PlaceReportRevision.place_event_id==PlaceEvent.id).where(PlaceEvent.user_id==user_id,
                PlaceReportRevision.user_id==user_id,PlaceEvent.kind=='context',
                PlaceEvent.message_id.in_([source.id for source in sources]))))
        # Removal is a temporal barrier, not evidence that an older location became current again.
        # Include pending/failed corrections too: until recovered, the latest assertion is unknown.
        remaining_reports=[(source,report) for source,report in reports if source.id not in replaced_sources]
        for changed,frame in frames:
            if (changed.id not in replaced_sources or frame.context() is None
                    or (remaining_reports and changed.created_at<remaining_reports[0][0].created_at)):
                continue
            from agent.place_memory_service import project
            candidate=db.scalar(select(PlaceEvent).where(PlaceEvent.user_id==user_id,PlaceEvent.message_id==changed.id,PlaceEvent.kind=='context'))
            try:view=project(db,candidate)
            except (ValueError,TypeError,MemoryUseDenied):return CurrentSituation(reason='pending')
            if view.report_revision and view._effective_source.id not in {source.id for source,_ in remaining_reports}:
                return CurrentSituation(reason='pending')
        reports=[(source,report) for source,report in reports if source.id not in replaced_sources]
        for source, frame in frames:
            if (frame.temporal == 'current' and not frame.affirmed and (not reports or (
                    source.created_at >= reports[0][0].created_at and frame.place == reports[0][1]['place']))):
                return CurrentSituation(reason="pending", reported_at=source.created_at)
        identities = {source.id for source, frame in frames if frame.classification_required and frame.context() is not None}
        if identities:
            classified = set(db.scalars(select(AgentAction.message_id).where(AgentAction.message_id.in_(identities),
                AgentAction.user_id == user_id, AgentAction.tool_name == "record_place_event",
                AgentAction.intent == "record_place_event", AgentAction.mode == "record",
                AgentAction.arguments["kind"].as_string() == "context")))
            for source, frame in frames:
                if source.id in identities - classified and any(
                        older.created_at <= source.created_at and report['place'] in frame.excluded_places
                        for older, report in reports if older.id != source.id):
                    return CurrentSituation(reason="pending", reported_at=source.created_at)
            reports = [(source, report) for source, report in reports if source.id not in identities or source.id in classified]
        if len(sources) == 26:
            return CurrentSituation(reason="incomplete")
        latest_source_id = db.scalar(select(Message.id).join(PlaceEvent, PlaceEvent.message_id == Message.id).where(
            PlaceEvent.user_id == user_id, PlaceEvent.kind == "context", Message.created_at <= as_of,
            Message.created_at > cutoff,
            Message.created_at >= reports[0][0].created_at if reports else True,
        ).order_by(Message.created_at.desc(), Message.id.desc()).limit(1))
        if latest_source_id is not None and latest_source_id not in ({source.id for source, _ in reports} | replaced_sources):
            return CurrentSituation(reason="pending")
        if not reports:
            known = db.scalar(select(Message).join(PlaceEvent, Message.id == PlaceEvent.message_id)
                .join(Conversation, Conversation.id == Message.conversation_id).join(User, User.id == Conversation.user_id).where(
                    PlaceEvent.user_id == user_id, Message.user_id == user_id, Message.role == "user",
                    Conversation.user_id == user_id, Conversation.deleted_at.is_(None), User.deleted_at.is_(None),
                    Message.created_at <= as_of, PlaceEvent.kind == "context")
                .order_by(Message.created_at.desc(), Message.id.desc()).limit(1))
            return CurrentSituation(reason="expired" if known.created_at.utcoffset() is not None
                and known.created_at <= cutoff and explicit_context_statement(known.content) is not None
                else "incomplete") if known else None
        source, report = reports[0]
        if source.created_at.utcoffset() is None:
            return CurrentSituation(reason="incomplete")
        if any(other.id != source.id and other.created_at == source.created_at for other, _ in reports):
            return CurrentSituation(reason="ambiguous_order")
        if source.created_at <= as_of - timedelta(minutes=120):
            return CurrentSituation(reason="expired", reported_at=source.created_at)

        def stored(message, expected):
            from models.place_memory import PlaceReportRevision
            from sqlalchemy.orm import aliased
            revision_actor=aliased(AgentAction)
            corrected=select(PlaceReportRevision.place_event_id).join(revision_actor,
                revision_actor.id==PlaceReportRevision.agent_action_id).where(
                    PlaceReportRevision.user_id==user_id,revision_actor.user_id==user_id,
                    revision_actor.message_id==message.id)
            rows = db.execute(select(PlaceEvent, AgentAction).join(AgentAction, AgentAction.id == PlaceEvent.agent_action_id).where(
                PlaceEvent.user_id == user_id, or_(PlaceEvent.message_id == message.id,PlaceEvent.id.in_(corrected)), PlaceEvent.kind == "context",
                AgentAction.user_id == user_id,
                AgentAction.tool_name == "record_place_event", AgentAction.intent == "record_place_event",
                AgentAction.mode == "record", AgentAction.status == "completed", AgentAction.requires_confirmation.is_(False),
            )).all()
            if len(rows) != 1:
                return None
            row, action = rows[0]
            try:
                from agent.place_memory_service import project
                view=project(db,row)
                if view.report_revision:
                    if (view._effective_source.id!=message.id or view.place_name!=expected['place']
                            or explicit_context_statement(view._effective_source.content)!=expected):
                        return None
                    return view
            except (ValueError,MemoryUseDenied):return None
            try:
                args = RecordPlaceEventArguments.model_validate(action.arguments)
            except ValueError:
                return None
            if (row.place_name != expected["place"] or args.place_name != row.place_name or args.kind != "context"
                    or args.occurred_at is not None or row.preference is not None or row.occurred_at is not None
                    or (row.metadata_ or {}).get("context_v1", expected) != expected):
                return None
            return row

        row = stored(source, report)
        if row is None:
            return CurrentSituation(reason="pending", reported_at=source.created_at)
        if report["change"] == "present":
            return CurrentSituation(place=report["place"], activity=report["activity"], temporal_status="current",
                reason="reported", reported_at=source.created_at, place_event_id=row.id)
        # Departure does not prove activity completion or identify a new location.
        last_activity = None
        # A departure cannot carry activity across another place or a new stay.
        if len(reports) > 1:
            previous, older = reports[1]
            if (older["place"] == report["place"] and older["change"] == "present" and older["activity"] is not None
                    and previous.created_at.utcoffset() is not None
                    and previous.created_at > as_of - timedelta(minutes=120) and stored(previous, older) is not None):
                last_activity = older["activity"]
        return CurrentSituation(reason="departed", last_reported_activity=last_activity, reported_at=source.created_at)


def get_place_event(db: Session, place_event_id: UUID, user_id: UUID) -> PlaceEvent:
    """식별자뿐 아니라 활성 소유자도 확인합니다."""
    try:
        item = db.scalar(select(PlaceEvent).join(User).where(
            PlaceEvent.id == place_event_id, PlaceEvent.user_id == user_id, User.deleted_at.is_(None),
        ).execution_options(populate_existing=True))
        if item is None:
            raise PlaceEventNotFoundError
        return item
    except SQLAlchemyError as error:
        raise PlaceEventDatabaseError from error


def list_place_events(db: Session, user_id: UUID, limit: int, *, use_purpose=None, reference_time=None) -> list[PlaceEvent]:
    """복합 인덱스로 생성 시각과 UUID 역순의 안정된 목록을 반환합니다."""
    try:
        if db.scalar(select(User.id).where(User.id == user_id, User.deleted_at.is_(None))) is None:
            raise PlaceEventNotFoundError
        statement = select(PlaceEvent).where(PlaceEvent.user_id == user_id)
        if use_purpose is not None:
            from memory_use_policy_service import place_source_predicate
            statement = statement.where(place_source_predicate(user_id, reference_time, use_purpose))
        return list(db.scalars(statement
                    .order_by(PlaceEvent.created_at.desc(), PlaceEvent.id.desc()).limit(limit)).all())
    except SQLAlchemyError as error:
        raise PlaceEventDatabaseError from error
