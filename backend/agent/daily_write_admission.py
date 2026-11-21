"""Daily automatic-record admission. No writes, consent invention, model or retry."""
import re
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import inspect,select
from agent.daily_life_schemas import DailyTraceArguments
from memory_privacy import classify_memory_text, PrivacyClass
from memory_use_policy_service import MemoryUseDenied,digest,source_view,purpose_bits
from resource_budget import MAX_EVIDENCE_READ_ITEMS
from models import AgentAction,Conversation,Memory,MemoryEvidence,Message,User

# Exact existing main.is_sensitive_memory_text rule, shared without importing the app.
SENSITIVE_EVENT_PATTERN = (
    r"내\s*욕|욕을\s*해|욕했|뒷담|뒤에서|괴롭|싸웠|싸웟|싸움|다퉜|다툼|갈등|차단|상처|배신|"
    r"헤어졌|이별|손절|실패|실패했|실패햇|떨어졌|떨어졋|탈락|불합격|망했|망쳤|망쳣|망침|"
    r"거절|거절당|면접\s*떨어|시험\s*망|프로젝트\s*실패|취직\s*실패|불안|무서|악몽|공포|"
    r"충격|멘붕|긴장돼|숨\s*막혀|우울|힘들|힘들었|힘들엇|지쳤|지침|번아웃|눈물|울었|울엇|화냈"
)
PURPOSE = 'PERSONALIZATION_MAINTENANCE'
REGISTRATION_KEY = 'daily_registration_source_v1'
REGISTRATION_SCHEMA = 'daily-registration-source-v1'
# Same review freshness window as the existing explicit Schedule preview flow.
CONFIRMATION_MAX_AGE = timedelta(minutes=15)
_NOT_FACT = re.compile(
    r"내일|모레|다음\s*(?:주|달|월|해)|할\s*(?:거|예정|계획)|하고\s*싶|해야(?:\s|겠|해|함)|"
    r"했으면|했더라면|가능성|추정|추측|추론|아마|것\s*같|듯(?:해|하|싶)|했을\s*(?:지도|수)|"
    r"못\s*했|안\s*했|하지\s*않았|\b(?:I|he|she)\s+(?:will|might)\b|\b(?:perhaps|probably|hypothetically)\b", re.I)
_THIRD = re.compile(
    r"(?:^|[.!?\n])\s*(?:(?:오늘|어제|방금)\s+)*(?:(?:친구|동료|지인|엄마|아빠|어머니|아버지|"
    r"남편|아내|형|누나|언니|오빠|동생|그녀|그)(?:\s+[가-힣A-Za-z]{1,12})?(?:은|는|이|가)\s|"
    r"(?:민수|지영|지민|태호|서아|세은|수아|도현|하린|유나|유찬|재윤|민지)(?:은|는|이|가)\s|"
    r"[가-힣]{1,12}(?:이가|이는|씨가|씨는)\s|(?:he|she|my friend)\b)",re.I)
_SELF_INVOLVED = re.compile(r"나랑|나와|나에게|나한테|나를|우리|같이|함께|with me",re.I)

class DailyAdmissionRejected(ValueError):
    pass

def is_sensitive_event_text(text: str, summary: str = '') -> bool:
    return re.search(SENSITIVE_EVENT_PATTERN,f'{text} {summary}',re.I) is not None

def needs_confirmation(text):
    return is_sensitive_event_text(text) or classify_memory_text(text)==PrivacyClass.SENSITIVE

def _admissible(text, *, sensitive_approved=False):
    privacy=classify_memory_text(text)
    privacy_allowed=privacy==PrivacyClass.STANDARD or (sensitive_approved and privacy==PrivacyClass.SENSITIVE)
    if (not privacy_allowed or (is_sensitive_event_text(text) and not sensitive_approved)
            or _NOT_FACT.search(text) or (_THIRD.search(text) and not _SELF_INVOLVED.search(text))
            or (len(text.strip())>1 and text.strip()[0] in ('"', "'", '“', '‘')
                and text.strip()[-1] in ('"', "'", '”', '’'))):
        raise DailyAdmissionRejected('daily_source_requires_review')

def _columns(model):
    return select(*(getattr(model,f.key).label(f.key) for f in inspect(model).column_attrs))

def registration_binding(values, source):
    """Server-owned registration values and a fresh owned DB source, never client digests."""
    if values['message_id'] is None:
        return None
    if (source is None or source.id != values['message_id'] or source.user_id != values['user_id']
            or source.role != 'user' or (values['conversation_id'] is not None
                and source.conversation_id != values['conversation_id'])):
        raise DailyAdmissionRejected('daily_registration_source_unavailable')
    args = DailyTraceArguments.model_validate(values['arguments'])
    from memory_use_policy_service import content_hash
    return dict(schema=REGISTRATION_SCHEMA, action_id=str(values['action_id']),
        user_id=str(values['user_id']), conversation_id=str(values['conversation_id']) if values['conversation_id'] else None,
        message_id=str(values['message_id']), source_conversation_id=str(source.conversation_id),
        source_content_sha256=content_hash(source.content), arguments_sha256=digest(args.model_dump(mode='json')))

def validate_registration_identity(action):
    """Pure check using already-loaded Action data; legacy completed receipts are not backfilled."""
    metadata = action.metadata_
    if not isinstance(metadata, dict):
        raise DailyAdmissionRejected('daily_registration_binding_invalid')
    if REGISTRATION_KEY not in metadata:
        if action.message_id is None or action.status == 'completed':
            return None
        raise DailyAdmissionRejected('daily_registration_review_required')
    bound = metadata[REGISTRATION_KEY]
    fields = {'schema','action_id','user_id','conversation_id','message_id','source_conversation_id',
        'source_content_sha256','arguments_sha256'}
    if type(bound) is not dict or set(bound) != fields or action.message_id is None:
        raise DailyAdmissionRejected('daily_registration_binding_invalid')
    identity = dict(schema=REGISTRATION_SCHEMA, action_id=str(action.action_id), user_id=str(action.user_id),
        conversation_id=str(action.conversation_id) if action.conversation_id else None, message_id=str(action.message_id))
    if any(bound[k] != value for k,value in identity.items()):
        raise DailyAdmissionRejected('daily_registration_target_changed')
    for key in ('source_content_sha256','arguments_sha256'):
        if not isinstance(bound[key],str) or re.fullmatch(r'[0-9a-f]{64}',bound[key]) is None:
            raise DailyAdmissionRejected('daily_registration_binding_invalid')
    source_conversation = bound['source_conversation_id']
    if (not isinstance(source_conversation,str) or str(UUID(source_conversation)) != source_conversation
            or (action.conversation_id is not None and source_conversation != str(action.conversation_id))):
        raise DailyAdmissionRejected('daily_registration_target_changed')
    args = DailyTraceArguments.model_validate(action.arguments)
    if bound['arguments_sha256'] != digest(args.model_dump(mode='json')):
        raise DailyAdmissionRejected('daily_registration_arguments_changed')
    return bound

def validate_registration_binding(action, source, source_stamp):
    bound = validate_registration_identity(action)
    if source is None:
        return
    # source_view already hashed this fresh source; do not hash/query it a second time.
    if (bound is None or bound['source_conversation_id'] != str(source.conversation_id)
            or bound['source_content_sha256'] != source_stamp['content_sha256']):
        raise DailyAdmissionRejected('daily_registration_review_required')

def _aware(value):
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value

def validate_confirmation(action, *, reviewing=False, historical=False):
    if not action.requires_confirmation:
        if action.confirmation_status != 'not_required':
            raise DailyAdmissionRejected('daily_confirmation_invalid')
        return False
    if (validate_registration_identity(action) is None or action.confirmation_id is None
            or action.created_at is None):
        raise DailyAdmissionRejected('daily_confirmation_invalid')
    if reviewing:
        if action.status != 'pending_confirmation' or action.confirmation_status != 'pending':
            raise DailyAdmissionRejected('daily_confirmation_invalid')
    elif action.confirmation_status != 'confirmed' or action.confirmed_at is None:
        raise DailyAdmissionRejected('daily_confirmation_required')
    if not historical:
        now=datetime.now(timezone.utc);created=_aware(action.created_at)
        if created > now or now-created > CONFIRMATION_MAX_AGE:
            raise DailyAdmissionRejected('daily_reconfirmation_required')
        if not reviewing and not created <= _aware(action.confirmed_at) <= now:
            raise DailyAdmissionRejected('daily_confirmation_invalid')
    return True

def confirmation_preview(action):
    if action.tool_name != 'record_daily_trace' or not action.requires_confirmation:
        return None
    bound=validate_registration_identity(action)
    args=DailyTraceArguments.model_validate(action.arguments)
    if bound is None or action.created_at is None or action.confirmation_id is None:
        raise DailyAdmissionRejected('daily_confirmation_invalid')
    return dict(prompt='최근 사건을 저장할까요?', summary=args.summary, category=args.category,
        message_id=str(action.message_id), expires_at=(_aware(action.created_at)+CONFIRMATION_MAX_AGE).isoformat(),
        preview_digest=digest(dict(schema='daily-confirmation-v1',registration=bound,
            confirmation_id=str(action.confirmation_id),created_at=_aware(action.created_at).isoformat())))

def review_confirmation(db, action):
    # Confirmation already holds the active User and Action locks; reuse those rows.
    validate_confirmation(action,reviewing=True)
    args=DailyTraceArguments.model_validate(action.arguments)
    _current_source(db,action,args,sensitive_approved=True)

def _current_source(db,action,args,*,sensitive_approved=False):
    _admissible(args.summary,sensitive_approved=sensitive_approved)
    if args.category is not None:_admissible(args.category,sensitive_approved=sensitive_approved)
    uid=action.user_id
    if action.conversation_id is not None and db.scalar(select(Conversation.id).where(
            Conversation.id==action.conversation_id,Conversation.user_id==uid,
            Conversation.deleted_at.is_(None)).with_for_update(read=True)) is None:
        raise DailyAdmissionRejected('daily_conversation_unavailable')
    source_stamp=None;source=None
    if action.message_id is not None:
        values=db.execute(_columns(Message).join(Conversation,Message.conversation_id==Conversation.id)
            .where(Message.id==action.message_id,Message.user_id==uid,Message.role=='user',
                Conversation.user_id==uid,Conversation.deleted_at.is_(None)).with_for_update(read=True)).mappings().first()
        if values is None:raise DailyAdmissionRejected('daily_source_unavailable')
        source=Message(**dict(values))
        if action.conversation_id is not None and source.conversation_id!=action.conversation_id:
            raise DailyAdmissionRejected('daily_source_binding_changed')
        values=db.execute(_columns(Memory).join(MemoryEvidence,MemoryEvidence.memory_id==Memory.id)
            .where(MemoryEvidence.message_id==source.id,Memory.user_id==uid,
                Memory.effective_use_deny_mask.op('&')(purpose_bits(PURPOSE))!=0)
            .distinct().limit(MAX_EVIDENCE_READ_ITEMS+1)).mappings().all()
        policy_rows=[Memory(**dict(row)) for row in values]
        try:view,source_stamp=source_view(db,uid,source,PURPOSE,track=False,_rows=policy_rows)
        except MemoryUseDenied:raise DailyAdmissionRejected('daily_source_use_denied') from None
        if view!=source.content:raise DailyAdmissionRejected('daily_source_use_denied')
        _admissible(source.content,sensitive_approved=sensitive_approved)
    validate_registration_binding(action, source, source_stamp)
    return source_stamp

def write_snapshot(db,context):
    """Caller owns a clean transaction and already holds the existing User share lock."""
    with db.no_autoflush:
        if db.new or db.dirty or db.deleted:
            raise DailyAdmissionRejected('daily_writer_session_not_clean')
        uid=UUID(context.user_id)
        if db.scalar(select(User.id).where(User.id==uid,User.deleted_at.is_(None))) is None:
            raise DailyAdmissionRejected('daily_owner_unavailable')
        values=db.execute(_columns(AgentAction).where(AgentAction.action_id==UUID(context.action_id),
            AgentAction.user_id==uid).with_for_update()).mappings().first()
        if values is None:raise DailyAdmissionRejected('daily_action_unavailable')
        action=AgentAction(**dict(values))
        if ((context.tool_name,action.tool_name,action.action_type,action.intent,action.mode,
                action.status,action.attempt_count)
                != ('record_daily_trace','record_daily_trace','daily_life','record_daily_trace','record',
                    'processing',context.attempt_count)):
            raise DailyAdmissionRejected('daily_action_binding_changed')
        args=DailyTraceArguments.model_validate(action.arguments)
        approved=validate_confirmation(action)
        source_stamp=_current_source(db,action,args,sensitive_approved=approved)
        stamp=digest(dict(action={k:getattr(action,k) for k in ('id','user_id','conversation_id','message_id',
            'action_id','action_type','tool_name','intent','mode','requires_confirmation','confirmation_status',
            'confirmation_id','arguments','attempt_count')},source=source_stamp))
        return action,args,stamp
