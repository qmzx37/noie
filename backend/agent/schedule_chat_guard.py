"""Current chat Request fence around existing Schedule transactions only."""
from contextlib import contextmanager
from contextvars import ContextVar
from chat_request_lifecycle import guard_context,ChatLeaseLost

_schedule_chat=ContextVar('schedule_chat_write_context',default=None)


@contextmanager
def schedule_chat_scope(context):
    token=_schedule_chat.set(context)
    try:yield
    finally:_schedule_chat.reset(token)


def guard_schedule_chat(db,user_id):
    context=_schedule_chat.get()
    if context is None:return
    if context.user_id!=user_id:raise ChatLeaseLost('schedule_chat_owner_changed')
    guard_context(db,context)
