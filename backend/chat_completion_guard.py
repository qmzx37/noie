"""공유 Session의 Schedule H1 commit 검사. 구 프로세스/직접 DB 쓰기의 Fence는 아닙니다."""
from uuid import UUID
from sqlalchemy import event,inspect,or_,select
from sqlalchemy.orm import Session

TRACKED='noie_schedule_commit_requests'
REQUIRED='noie_schedule_required_seals'
LIMIT=64

def _remember(db,values,*,sealed=False):
    ids=db.info.setdefault(TRACKED,set())
    fresh={UUID(str(value)) for value in values if value is not None}
    ids.update(fresh)
    if sealed:db.info.setdefault(REQUIRED,set()).update(fresh)
    if len(ids)>LIMIT:
        from agent.chat_schedule_binding import ScheduleH1Rejected
        raise ScheduleH1Rejected('schedule_commit_request_budget')

def _flush_targets(db,flush_context,instances):
    from models import Message,ChatRequestRecord
    for row in set(db.new)|set(db.dirty)|set(db.deleted):
        if isinstance(row,ChatRequestRecord):
            _remember(db,[row.request_id])
        elif isinstance(row,Message):
            history=inspect(row).attrs.metadata_.history
            for metadata in [row.metadata_ or {},*(value or {} for value in history.deleted)]:
                if metadata.get('request_id'):
                    try:request_id=UUID(str(metadata['request_id']))
                    except (ValueError,TypeError,AttributeError):
                        if 'schedule_h1' in metadata:
                            from agent.chat_schedule_binding import ScheduleH1Rejected
                            raise ScheduleH1Rejected('schedule_assistant_request_invalid') from None
                    else:_remember(db,[request_id],sealed='schedule_h1' in metadata)
                if 'schedule_h1' in metadata:
                    _remember(db,db.scalars(select(ChatRequestRecord.request_id).where(
                        ChatRequestRecord.user_message_id==row.id)),sealed=True)

def _execute_targets(state):
    """Session.execute의 Core UPDATE도 추적합니다. SQL 문자열을 파싱하지 않습니다."""
    if not (state.is_update or state.is_delete):return
    statement=state.statement
    name=getattr(getattr(statement,'table',None),'name',None)
    if name not in {'chat_requests','messages'}:return
    from models import ChatRequestRecord,Message
    db=state.session
    # PostgreSQL/SQLite JSON accessor; the current transaction is the only connection used.
    sealed=Message.metadata_['schedule_h1'].as_string().is_not(None)
    if name=='chat_requests':
        query=select(ChatRequestRecord.request_id,sealed).outerjoin(Message,Message.id==ChatRequestRecord.user_message_id)
    else:
        query=select(ChatRequestRecord.request_id).join(Message,or_(Message.id==ChatRequestRecord.user_message_id,
            Message.id==ChatRequestRecord.assistant_message_id)).where(
                or_(sealed,ChatRequestRecord.response['schedule']['interpretation']['schedule_evidence']['h1_status'].as_string()=='SCHEDULE_H1_BOUND'))
    if statement.whereclause is not None:query=query.where(statement.whereclause)
    batches=state.parameters if isinstance(state.parameters,list) else [state.parameters or {}]
    with db.no_autoflush:
        for parameters in batches:
            targeted=query
            if state.is_orm_statement and statement.whereclause is None:
                key='request_id' if name=='chat_requests' else 'id'
                if key in parameters:targeted=targeted.where(getattr(ChatRequestRecord if name=='chat_requests' else Message,key)==parameters[key])
            rows=list(db.execute(targeted.limit(LIMIT+1),parameters))
            if len(rows)>LIMIT:
                from agent.chat_schedule_binding import ScheduleH1Rejected
                raise ScheduleH1Rejected('schedule_commit_row_budget')
            if name=='chat_requests':
                for request_id,was_sealed in rows:
                    _remember(db,[request_id],sealed=was_sealed)
            else:_remember(db,[row[0] for row in rows],sealed=True)

def _before_commit(db):
    if db.in_nested_transaction():return
    # commit() normally flushes later; flush first so the guard sees actual stored CAS/Receipt values.
    db.flush()
    ids=tuple(db.info.get(TRACKED,()))
    if not ids:return
    from agent.chat_schedule_binding import validate_schedule_commit
    required=db.info.get(REQUIRED,set())
    for request_id in sorted(ids,key=str):validate_schedule_commit(db,request_id,required=request_id in required)

def _clear(db,transaction):
    if transaction.parent is None:
        db.info.pop(TRACKED,None);db.info.pop(REQUIRED,None)

def install():
    if event.contains(Session,'before_commit',_before_commit):return
    event.listen(Session,'before_flush',_flush_targets)
    event.listen(Session,'do_orm_execute',_execute_targets)
    event.listen(Session,'before_commit',_before_commit)
    event.listen(Session,'after_transaction_end',_clear)
