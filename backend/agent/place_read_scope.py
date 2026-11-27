"""Memoization only inside one clean, synchronous, read-only projection boundary."""
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps

_current=ContextVar('place_read_scope',default=None)


def clean(db):
    if not db.is_active:raise ValueError('place_read_scope_transaction_failed')
    if db.new or db.dirty or db.deleted:raise ValueError('place_read_scope_requires_clean_session')


def same_transaction(scope,db):
    current=db.get_transaction()
    if scope['transaction'] is None:scope['transaction']=current
    elif scope['transaction'] is not current:raise ValueError('place_read_scope_transaction_changed')


@contextmanager
def read_scope(db):
    existing=_current.get()
    if existing is None and (db.new or db.dirty or db.deleted):
        # Existing writer-side verification stays uncached; never clear/flush its edits here.
        yield
        return
    clean(db)
    if existing is not None and existing['db'] is db:
        same_transaction(existing,db)
        yield
        clean(db)
        return
    token=_current.set(dict(db=db,values={},histories={},transaction=db.get_transaction()))
    try:
        yield
        clean(db)
    finally:_current.reset(token)


def readonly(fn):
    """한 동기 읽기 함수 동안만 재사용하며 호출자의 쓰기 경계로 넘기지 않습니다."""
    @wraps(fn)
    def wrapped(db,*args,**kwargs):
        with read_scope(db):
            return fn(db,*args,**kwargs)
    return wrapped


def memo(name,key):
    def decorate(fn):
        @wraps(fn)
        def wrapped(db,*args,**kwargs):
            scope=_current.get()
            if scope is None or scope['db'] is not db:return fn(db,*args,**kwargs)
            clean(db)
            same_transaction(scope,db)
            ident=(name,key(db,*args,**kwargs))
            if ident not in scope['values']:scope['values'][ident]=fn(db,*args,**kwargs)
            return scope['values'][ident]
        return wrapped
    return decorate


def prime_histories(db,rows):
    from sqlalchemy import select
    from models.place_memory import PlaceEventIdentityLink,PlaceReportRevision
    scope=_current.get()
    if scope is None or scope['db'] is not db:return
    clean(db)
    same_transaction(scope,db)
    owners={r.user_id for r in rows}
    if len(owners)>1:raise ValueError('place_projection_owner_mixed')
    for model in (PlaceEventIdentityLink,PlaceReportRevision):
        missing=[r for r in rows if (model,r.user_id,r.id) not in scope['histories']]
        if not missing:continue
        owner=next(iter(owners))
        found=list(db.scalars(select(model).where(model.user_id==owner,model.place_event_id.in_([r.id for r in missing]))
            .order_by(model.revision).execution_options(populate_existing=True)))
        for row in missing:scope['histories'][model,owner,row.id]=tuple(r for r in found if r.place_event_id==row.id)


def history(db,model,row):
    from sqlalchemy import select
    scope=_current.get()
    key=(model,row.user_id,row.id)
    if scope is not None and scope['db'] is db and key in scope['histories']:
        clean(db)
        same_transaction(scope,db)
        return scope['histories'][key]
    return tuple(db.scalars(select(model).where(model.user_id==row.user_id,model.place_event_id==row.id)
        .order_by(model.revision).execution_options(populate_existing=True)))


def primed_history(db,model,row):
    scope=_current.get()
    if scope is not None and scope['db'] is db:
        clean(db)
        same_transaction(scope,db)
        return scope['histories'].get((model,row.user_id,row.id))
    return None
