"""불변 Snapshot도 권한·전체 조회 결과를 매번 재검증합니다. H1 봉인 대용이 아닙니다."""
from contextlib import contextmanager
from datetime import datetime,timedelta,timezone
from uuid import UUID
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from agent.chat_recommendation_binding import digest,encoded
from resource_budget import MAX_MODEL_INPUT_BYTES
from agent.schedule_evidence_schemas import EvidenceWindow,ScheduleSnapshot,SnapshotCheck
from agent.schedule_evidence_source import collect_schedule_evidence,ScheduleEvidenceError,ScheduleEvidenceForbidden
from memory_use_policy_service import MemoryUseDenied

class ScheduleReadUnavailable(RuntimeError):
    pass

@contextmanager
def readonly_session(factory):
    with factory() as db:
        dialect=db.get_bind().dialect.name
        query_only=None
        try:
            if dialect=='postgresql':
                db.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY'))
            elif dialect=='sqlite':
                query_only=db.connection().exec_driver_sql('PRAGMA query_only').scalar()
                db.connection().exec_driver_sql('PRAGMA query_only=ON')
            else:raise ScheduleReadUnavailable('unsupported_database')
            with db.no_autoflush:yield db
        finally:
            db.rollback()
            if query_only is not None:
                db.connection().exec_driver_sql('PRAGMA query_only='+('ON' if query_only else 'OFF'))
                db.rollback()

def _payload(snapshot):
    return snapshot.model_dump(mode='json',exclude={'sha256'})

def capture_schedule_snapshot(factory,owner_id,window,*,now=None):
    window=EvidenceWindow.model_validate(window)
    instant=now or datetime.now(timezone.utc)
    if instant.utcoffset() is None:raise ValueError('aware_capture_time_required')
    try:
        with readonly_session(factory) as db:
            items=collect_schedule_evidence(db,owner_id,window,instant)
            data=dict(owner_id=owner_id,window=window,captured_at=instant,items=items,sha256='0'*64)
            snapshot=ScheduleSnapshot(**data)
            if len(encoded(snapshot.model_dump(mode='json')))>MAX_MODEL_INPUT_BYTES:
                raise ScheduleReadUnavailable('snapshot_budget_exceeded')
            return snapshot.model_copy(update={'sha256':digest(_payload(snapshot))})
    except (MemoryUseDenied,ScheduleEvidenceForbidden):raise ScheduleEvidenceForbidden('source_unavailable') from None
    except (SQLAlchemyError,ValueError,TypeError,KeyError):raise ScheduleReadUnavailable('source_read_unverified') from None

def _items(snapshot):
    return {item.source.source_ref:item.model_dump(mode='json',exclude={'captured_at'}) for item in snapshot.items}

def validate_schedule_snapshot(factory,owner_id,snapshot,expected_window,*,now=None):
    instant=now or datetime.now(timezone.utc)
    try:
        raw=snapshot.model_dump(mode='json') if isinstance(snapshot,ScheduleSnapshot) else snapshot
        snapshot=ScheduleSnapshot.model_validate(raw)
        window=EvidenceWindow.model_validate(expected_window)
        if (snapshot.owner_id!=owner_id or digest(snapshot.window)!=digest(window)
            or any(item.source.owner_id!=owner_id or item.window!=snapshot.window
                   or item.captured_at!=snapshot.captured_at for item in snapshot.items)
            or digest(_payload(snapshot))!=snapshot.sha256):
            return SnapshotCheck(status='INVALID',reason='snapshot_binding_changed')
        if instant.utcoffset() is None or snapshot.captured_at>instant:
            return SnapshotCheck(status='INVALID',reason='snapshot_time_invalid')
        if instant-snapshot.captured_at>timedelta(minutes=5):
            return SnapshotCheck(status='EXPIRED',reason='fresh_read_required')
        fresh=capture_schedule_snapshot(factory,owner_id,window,now=instant)
        old,new=_items(snapshot),_items(fresh)
        changed=tuple(sorted(ref for ref in old.keys()|new.keys() if digest(old.get(ref))!=digest(new.get(ref))))
        if changed:return SnapshotCheck(status='STALE',reason='revision_source_policy_or_membership_changed',changed_refs=changed)
        return SnapshotCheck(status='FRESH',reason='complete_owned_window_revalidated')
    except (ValidationError,ValueError,TypeError):
        return SnapshotCheck(status='INVALID',reason='snapshot_shape_invalid')
    except ScheduleEvidenceForbidden:
        return SnapshotCheck(status='FORBIDDEN',reason='source_permission_unverified')
    except ScheduleReadUnavailable:
        return SnapshotCheck(status='UNAVAILABLE',reason='source_read_unverified')
