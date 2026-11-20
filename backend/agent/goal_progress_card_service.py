"""One reviewed card, separate Action commits, no implicit retry or compensation."""
from contextlib import contextmanager
from contextvars import ContextVar
from types import SimpleNamespace
from uuid import UUID, uuid5
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from models import AgentAction, GoalDailyLink
from models.goal_progress_event import GoalProgressEvent
from agent import goal_daily_link_service as links, goal_progress_service as progress
from agent.chat_recommendation_binding import digest
from agent.goal_progress_card_schemas import CardReview
from agent.schedule_evidence_snapshot import readonly_session

KEY = 'goal_progress_card'
_preparing = ContextVar('preparing_goal_progress_card', default=None)
_reviewing = ContextVar('reviewing_goal_progress_card', default=None)
_access = ContextVar('internal_goal_progress_card', default=None)


class CardError(ValueError):
    pass


def require(value, code):
    if not value:
        raise CardError(code)


def requests(request):
    require(isinstance(request, UUID), 'invalid_card_request')
    return uuid5(request, 'link'), uuid5(request, 'progress')


def identities(owner, request):
    a, b = requests(request)
    return links.action_identity(owner, a), progress.identity(owner, b)


def checked_review(value, owner=None):
    review = CardReview.model_validate(value)
    require(owner is None or review.owner == owner, 'card_owner_mismatch')
    material = review.model_dump(mode='json', exclude={'card_digest'})
    require(digest(material) == review.card_digest, 'card_digest_changed')
    producer, _ = identities(review.owner, review.request_id)
    require((review.link_action_id is None) != (review.existing_link_id is None), 'card_link_mode')
    require(review.link_action_id in (None, producer), 'card_producer_changed')
    require((review.link_digest is None) == (review.link_action_id is None), 'card_link_digest')
    require(review.progress.arguments.goal_id == review.goal_id, 'card_goal_changed')
    if review.progress.arguments.unlink_link_id is not None:
        require(review.link_action_id is None and review.progress.arguments.unlink_link_id == review.existing_link_id,
            'card_unlink_target_changed')
    for effect in review.progress.arguments.effects:
        if effect.daily_life_event_id is not None:
            require(effect.daily_life_event_id == review.daily_id, 'card_daily_changed')
            require((effect.link_id, effect.link_create_action_id) ==
                (review.existing_link_id, review.link_action_id), 'card_link_changed')
    return review


@contextmanager
def reviewing(review):
    token = _reviewing.set(review)
    try:
        yield
    finally:
        _reviewing.reset(token)


@contextmanager
def access(review):
    token = _access.set(review.card_digest)
    try:
        yield
    finally:
        _access.reset(token)


def require_access(review):
    require(_access.get() == review.card_digest, 'internal_card_operation_required')


def is_card(action):
    metadata = action.metadata_ or {}
    return KEY in metadata or any(isinstance(metadata.get(k),dict) and 'card_digest' in metadata[k]
        for k in (progress.PREVIEW_KEY,links.PREVIEW_KEY))


def seal_fields(action, ordinary):
    metadata = action.metadata_ or {}
    marked = any(isinstance(metadata.get(k), dict) and 'card_digest' in metadata[k]
        for k in (progress.PREVIEW_KEY, links.PREVIEW_KEY))
    return ordinary | {'card_digest'} if KEY in metadata or marked else ordinary


def validate_action(db, action):
    metadata = action.metadata_ or {}
    marked = any(isinstance(metadata.get(k), dict) and 'card_digest' in metadata[k]
        for k in (progress.PREVIEW_KEY, links.PREVIEW_KEY))
    if KEY not in metadata:
        require(not marked, 'card_binding_missing')
        return None
    binding = metadata[KEY]
    require(isinstance(binding, dict) and set(binding) == {'review','state','producer_pk'}, 'card_binding_shape')
    require(binding['state'] in ('preparing','ready','cancelled'), 'card_state_invalid')
    review = checked_review(binding['review'], action.user_id)
    _, consumer = identities(review.owner, review.request_id)
    if action.action_id == consumer:
        require(action.tool_name == progress.TOOL and action.arguments ==
            review.progress.arguments.model_dump(mode='json'), 'card_progress_changed')
        seal = metadata.get(progress.PREVIEW_KEY)
    else:
        require(action.action_id == review.link_action_id and action.tool_name == 'link_goal_daily', 'card_action_changed')
        require(action.arguments == dict(goal_id=str(review.goal_id),daily_life_event_id=str(review.daily_id),
            evidence_digest=review.link_digest), 'card_link_arguments_changed')
        seal = metadata.get(links.PREVIEW_KEY)
        if binding['producer_pk'] is not None:
            require(str(action.id) == binding['producer_pk'], 'card_producer_pk_changed')
    require(isinstance(seal, dict) and seal.get('card_digest') == review.card_digest, 'card_seal_changed')
    return review


def bind_values(values):
    binding = _preparing.get()
    if binding is None:
        return
    review = checked_review(binding['review'], values['user_id'])
    a, b = identities(review.owner, review.request_id)
    require(values['action_id'] in ((a,b) if review.link_action_id else (b,)), 'card_plan_changed')
    values['metadata'][KEY] = binding.copy()
    key = progress.PREVIEW_KEY if values['tool_name'] == progress.TOOL else links.PREVIEW_KEY
    require(key in values['metadata'], 'card_plan_type')
    values['metadata'][key]['card_digest'] = review.card_digest


@contextmanager
def review_action(db, action):
    review = validate_action(db, action)
    if review is None:
        yield
    else:
        require(action.metadata_[KEY]['state'] == 'ready', 'card_not_ready')
        with reviewing(review):
            yield


def resolve_producer(db, owner, goal_id, effect):
    review = _reviewing.get()
    if review is not None and effect.link_create_action_id != review.link_action_id:
        review = None  # A new preview must not reinterpret older actions in the stream.
    producer = db.scalar(select(AgentAction).where(AgentAction.user_id == owner,
        AgentAction.action_id == effect.link_create_action_id))
    require(effect.daily_life_event_id is not None, 'card_daily_required')
    if review is not None:
        require((review.owner,review.goal_id,review.daily_id,review.link_action_id) ==
            (owner,goal_id,effect.daily_life_event_id,effect.link_create_action_id), 'card_producer_changed')
    if producer is None:
        require(review is not None, 'card_producer_unavailable')
        _, source, _ = links._pair(db,owner,goal_id,effect.daily_life_event_id)
        require(links._approval_digest(source,links._pair_generation(db,owner,goal_id,effect.daily_life_event_id))
            == review.link_digest, 'reconfirm_required')
        return SimpleNamespace(id=None,status='pending_creation',create_action_id=None)
    bound = validate_action(db, producer)
    require(bound is not None and bound.link_action_id == producer.action_id, 'card_producer_binding')
    args = links.validate_operation(db,producer)
    require((args.goal_id,args.daily_life_event_id,args.evidence_digest) ==
        (goal_id,effect.daily_life_event_id,bound.link_digest), 'card_producer_arguments')
    row = db.scalar(select(GoalDailyLink).where(GoalDailyLink.create_action_id == producer.id))
    if row is None:
        require(review is not None and review.link_digest == bound.link_digest
            and getattr(review,'card_digest',bound.card_digest) == bound.card_digest, 'active_link_required')
        links.validate_operation(db,producer,fresh=True)
        return SimpleNamespace(id=None,status='pending_creation',create_action_id=producer.id)
    require(row.user_id == owner and row.goal_id == goal_id and row.daily_life_event_id == effect.daily_life_event_id
        and row.approved_evidence_sha256 == args.evidence_digest and row.snapshot_version == links.VERSION,
        'card_link_provenance_invalid')
    return row


def _actions(db, review, *, lock=False):
    _, consumer = identities(review.owner,review.request_id)
    ids = [consumer] + ([review.link_action_id] if review.link_action_id else [])
    query = select(AgentAction).where(AgentAction.user_id == review.owner,AgentAction.action_id.in_(ids)).order_by(AgentAction.id)
    rows = list(db.scalars(query.with_for_update() if lock else query))
    require(len(rows) == len(ids), 'card_preparation_incomplete')
    for row in rows:
        actual = validate_action(db,row)
        require(actual is not None and actual == review, 'card_pair_binding_changed')
        (progress.validate_operation if row.tool_name == progress.TOOL else links.validate_operation)(db,row)
    if all(r.metadata_[KEY]['state'] != 'preparing' for r in rows):
        producer = next((r for r in rows if r.action_id == review.link_action_id),None)
        require(all(r.metadata_[KEY]['producer_pk'] == (str(producer.id) if producer else None) for r in rows),
            'card_producer_pk_changed')
    return rows


def guard_execution(db, action):
    review = validate_action(db, action)
    if review is None:
        return
    require_access(review)
    rows = _actions(db,review)
    require(all(r.metadata_[KEY]['state'] == 'ready' and r.confirmation_status == 'confirmed'
        and r.confirmed_at is not None and r.status not in ('cancelled','rejected','pending_confirmation') for r in rows),
        'both_card_approvals_required')
    if action.tool_name == progress.TOOL and review.link_action_id:
        producer = next(r for r in rows if r.action_id == review.link_action_id)
        require(producer.status == 'completed' and str(producer.id) == action.metadata_[KEY]['producer_pk'],
            'card_predecessor_not_complete')
        if db.scalar(select(GoalProgressEvent.id).where(GoalProgressEvent.action_id == action.id).limit(1)) is None:
            first = next(e for e in review.progress.arguments.effects if e.link_create_action_id)
            require(resolve_producer(db,review.owner,review.goal_id,first).status == 'active', 'active_link_required')


def preview_card(factory, principal, request_id, goal_id, daily_id, effects, *, definition=None, completion_choice=None):
    owner = links.require_principal(principal)
    producer, _ = identities(owner,request_id)
    with progress.internal(principal), readonly_session(factory) as db:
        links._pair(db,owner,goal_id,daily_id)
        active = db.scalar(select(GoalDailyLink).where(GoalDailyLink.user_id == owner,
            GoalDailyLink.goal_id == goal_id,GoalDailyLink.daily_life_event_id == daily_id,GoalDailyLink.status == 'active'))
        existing = active.id if active else None
    link_preview = None if existing else links.preview_goal_daily_link(factory,principal,goal_id,daily_id)
    normalized = []
    for raw in effects:
        e = dict(raw)
        if e.get('daily_life_event_id') is not None:
            require(UUID(str(e['daily_life_event_id'])) == daily_id, 'card_daily_changed')
            expected = (existing,None) if existing else (None,producer)
            for name, value in zip(('link_id','link_create_action_id'),expected):
                require(e.get(name) is None or UUID(str(e[name])) == value, 'card_link_changed')
                e[name] = value
        normalized.append(e)
    provisional = SimpleNamespace(owner=owner,goal_id=goal_id,daily_id=daily_id,
        link_action_id=None if existing else producer,link_digest=None if existing else link_preview.evidence_digest)
    with reviewing(provisional):
        preview = progress.preview_goal_progress(factory,principal,goal_id,normalized,
            definition=definition,completion_choice=completion_choice)
    core = dict(version='goal-progress-card-v1',owner=owner,request_id=request_id,goal_id=goal_id,daily_id=daily_id,
        link_action_id=provisional.link_action_id,existing_link_id=existing,link_digest=provisional.link_digest,progress=preview)
    review = CardReview(**core,card_digest='0'*64)
    return review.model_copy(update={'card_digest':digest(review.model_dump(mode='json',exclude={'card_digest'}))})


def prepare_card(factory, principal, value):
    owner = links.require_principal(principal)
    review = checked_review(value,owner)
    link_request, progress_request = requests(review.request_id)
    _, consumer = identities(owner,review.request_id)
    with progress.internal(principal), readonly_session(factory) as db:
        existing = db.scalar(select(AgentAction).where(AgentAction.user_id == owner,AgentAction.action_id == consumer))
        if existing is not None:
            require(validate_action(db,existing) == review, 'card_request_changed')
            if existing.metadata_[KEY]['state'] != 'preparing':
                return get_card(factory,principal,review.request_id)
    binding = dict(review=review.model_dump(mode='json'),state='preparing',producer_pk=None)
    with progress.internal(principal), reviewing(review):
        args = review.progress.arguments
        current = progress.preview_goal_progress(factory,principal,review.goal_id,args.effects,
            definition=args.definition,unlink_link_id=args.unlink_link_id,completion_choice=args.completion_choice)
        require(current == review.progress, 'card_display_changed')
        with readonly_session(factory) as db:
            _, sha, _ = progress._compile(db,owner,review.progress.arguments,fill=False)
            require(sha == review.progress.arguments.evidence_digest, 'reconfirm_required')
        token = _preparing.set(binding)
        try:
            if review.link_action_id:
                with factory() as db:
                    producer = links.prepare_goal_daily_link(db,principal,link_request,review.goal_id,review.daily_id,review.link_digest)
                binding['producer_pk'] = str(producer.id)
            with factory() as db:
                progress.prepare_goal_progress(db,principal,progress_request,review.progress.arguments)
        finally:
            _preparing.reset(token)
        with factory() as db:
            links.lock_owner(db,owner)
            rows = _actions(db,review,lock=True)
            for row in rows:
                row.metadata_ = {**row.metadata_,KEY:{**binding,'state':'ready'}}
            db.commit()
    return get_card(factory,principal,review.request_id)


def preview_unlink_card(factory, principal, request_id, goal_id, link_id, *, completion_choice=None):
    owner = links.require_principal(principal)
    requests(request_id)
    with progress.internal(principal), readonly_session(factory) as db:
        row = links._owned_link(db,owner,link_id)
        require(row.goal_id == goal_id, 'card_goal_changed')
        daily_id = row.daily_life_event_id
    preview = progress.preview_goal_progress_unlink(factory,principal,goal_id,link_id,completion_choice=completion_choice)
    review = CardReview(owner=owner,request_id=request_id,goal_id=goal_id,daily_id=daily_id,
        link_action_id=None,existing_link_id=link_id,link_digest=None,progress=preview,card_digest='0'*64)
    return review.model_copy(update={'card_digest':digest(review.model_dump(mode='json',exclude={'card_digest'}))})


def _load(db, owner, request_id):
    _, consumer = identities(owner,request_id)
    row = db.scalar(select(AgentAction).where(AgentAction.user_id == owner,AgentAction.action_id == consumer))
    require(row is not None, 'card_unavailable')
    review = validate_action(db,row)
    require(review is not None and review.request_id == request_id, 'card_binding_invalid')
    return review, _actions(db,review)


def get_card(factory, principal, request_id):
    owner = links.require_principal(principal)
    with progress.internal(principal), readonly_session(factory) as db:
        review, rows = _load(db,owner,request_id)
        consumer = next(r for r in rows if r.tool_name == progress.TOOL)
        producer = next((r for r in rows if r.action_id == review.link_action_id),None)
        for row in rows:
            (progress.validate_operation if row.tool_name == progress.TOOL else links.validate_operation)(db,row)
        link = (db.scalar(select(GoalDailyLink).where(GoalDailyLink.create_action_id == producer.id)) if producer
            else db.get(GoalDailyLink,review.existing_link_id))
        events = list(db.scalars(select(GoalProgressEvent).where(GoalProgressEvent.action_id == consumer.id)))
        require(consumer.status != 'completed' or bool(events), 'card_progress_history_missing')
        if events:
            progress.validate_history(db,consumer,require_result=consumer.status == 'completed')
        if producer and producer.status == 'completed':
            links.validate_history(db,producer)
        if producer and link:
            args = links.validate_operation(db,producer)
            require((link.user_id,link.goal_id,link.daily_life_event_id,link.approved_evidence_sha256) ==
                (owner,review.goal_id,review.daily_id,args.evidence_digest), 'card_link_provenance_invalid')
        confirmations = [dict(action_id=str(r.action_id),confirmation_id=str(r.confirmation_id),
            preview_digest=(review.progress.arguments.evidence_digest if r is consumer else review.link_digest)) for r in rows]
        confirmation_digest = digest(dict(card_digest=review.card_digest,
            producer_pk=str(producer.id) if producer else None,confirmations=confirmations))
        steps = [dict(action_id=str(r.action_id),tool=r.tool_name,status=r.status,attempt_count=r.attempt_count,
            result=r.result,error=r.error_message) for r in rows]
        if any(r.metadata_[KEY]['state'] == 'cancelled' for r in rows): state='CANCELLED'
        elif events and consumer.status != 'completed': state='APPLIED_FINALIZE_PENDING'
        elif events: state='COMPLETED' if link and (link.status == 'active' or
            review.progress.arguments.unlink_link_id == link.id and link.unlink_action_id == consumer.id) else 'HISTORICAL_COMPLETION'
        elif producer and link and producer.status != 'completed': state='LINK_COMMITTED_FINALIZE_FAILED'
        elif link and (not producer or producer.status == 'completed'): state='LINKED_NOT_APPLIED'
        elif producer and producer.status == 'failed': state='LINK_FAILED_PROGRESS_NOT_RUN'
        else: state='NOT_EXECUTED'
        source_blocked = None
        try:
            progress._source(db,owner,review.goal_id,review.daily_id)
        except progress.GoalProgressError as error:
            if str(error) not in ('source_restricted','evidence_unavailable'):
                raise
            source_blocked = 'RESTRICTED' if str(error) == 'source_restricted' else 'UNAVAILABLE'
        expected_unlink = bool(link and review.progress.arguments.unlink_link_id == link.id and link.unlink_action_id == consumer.id)
        result = dict(review=review.model_dump(mode='json'),confirmation_digest=confirmation_digest,
            confirmations=confirmations,state=state,steps=steps,link_id=str(link.id) if link else None,
            link_status=link.status if link else None,progress_domain_committed=bool(events),
            event_ids=[str(e.id) for e in sorted(events,key=lambda e:e.effect_index)],atomic_across_actions=False)
    result['current'] = progress.get_goal_progress(factory,principal,review.goal_id)
    result['receipt_is_historical'] = bool(events) and (result['current'].get('head') !=
        review.progress.arguments.expected_head + len(review.progress.arguments.effects) or
        result['link_status'] != 'active' and not expected_unlink)
    if source_blocked or result['current']['status'] == 'evaluation_blocked':
        evidence_status = source_blocked or result['current'].get('evidence_status','UNAVAILABLE')
        # The immutable approval remains stored; it is not permission to disclose old source text.
        result['review'] = dict(version=review.version,owner=str(owner),request_id=str(request_id),
            goal_id=str(review.goal_id),daily_id=str(review.daily_id),card_digest=review.card_digest,progress=None)
        result['review_redacted'] = True
        result['event_ids'] = []
        for step in result['steps']:
            step['result'] = None
        result['current'] = dict(status='evaluation_blocked',evidence_status=evidence_status,
            quantity_progress=None,reported_total=None,reported_state=None,contributions=[],needs_review=True)
    else:
        result['review_redacted'] = False
    return result


def confirm_card(factory, principal, request_id, card_digest, confirmation_digest):
    result = get_card(factory,principal,request_id)
    require(result['review']['card_digest'] == card_digest and result['confirmation_digest'] == confirmation_digest,
        'card_confirmation_changed')
    with progress.internal(principal), readonly_session(factory) as db:
        review, rows = _load(db,principal.user_id,request_id)
        require(all(r.metadata_[KEY]['state'] == 'ready' and r.confirmation_status in ('pending','confirmed') for r in rows), 'card_not_ready')
        if all(r.confirmation_status == 'confirmed' for r in rows):
            return result
        with reviewing(review):
            _, sha, _ = progress._compile(db,review.owner,review.progress.arguments,fill=False)
            require(sha == review.progress.arguments.evidence_digest, 'reconfirm_required')
        if review.link_action_id:
            links.validate_operation(db,next(r for r in rows if r.action_id == review.link_action_id),fresh=True)
    # Each original confirmation commits independently; neither executes a domain tool.
    ordered = sorted(result['confirmations'],key=lambda x:x['action_id'] != str(review.link_action_id))
    with access(review):
        for confirmation in ordered:
            with factory() as db, progress.internal(principal):
                row = db.scalar(select(AgentAction).where(AgentAction.action_id == UUID(confirmation['action_id']),AgentAction.user_id == principal.user_id))
                if row.confirmation_status == 'confirmed':
                    require(row.confirmed_at is not None, 'card_confirmation_invalid')
                    continue
                fn = progress.confirm_goal_progress if row.tool_name == progress.TOOL else links.confirm_goal_daily_operation
                fn(db,principal,row.action_id,UUID(confirmation['confirmation_id']),confirmation['preview_digest'])
    return get_card(factory,principal,request_id)


def execute_card(factory, principal, request_id, card_digest):
    with progress.internal(principal), readonly_session(factory) as db:
        review, rows = _load(db,links.require_principal(principal),request_id)
        require(review.card_digest == card_digest, 'card_digest_changed')
        with access(review):
            for row in rows:
                # Progress additionally requires the predecessor, checked after link execution.
                if row.tool_name != progress.TOOL or not review.link_action_id:
                    guard_execution(db,row)
        require(all(r.metadata_[KEY]['state'] == 'ready' and r.confirmation_status == 'confirmed' for r in rows),
            'both_card_approvals_required')
        consumer_row = next(r for r in rows if r.tool_name == progress.TOOL)
        has_history = db.scalar(select(GoalProgressEvent.id).where(GoalProgressEvent.action_id == consumer_row.id).limit(1))
        if has_history is None:
            with reviewing(review):
                _, sha, _ = progress._compile(db,review.owner,review.progress.arguments,fill=False)
                require(sha == review.progress.arguments.evidence_digest, 'reconfirm_required')
    with access(review), progress.internal(principal):
        if review.link_action_id:
            outcome = links.execute_goal_daily_operation(principal,review.link_action_id)
            if outcome.action.status != 'completed':
                return _observed_result(factory,principal,request_id)
        _, consumer = identities(review.owner,request_id)
        progress.execute_goal_progress(principal,consumer)
    return _observed_result(factory,principal,request_id)


def _observed_result(factory, principal, request_id):
    try:
        return get_card(factory,principal,request_id)
    except (ValueError,SQLAlchemyError):
        # Only after an authorized attempt: failed observation is not evidence of rollback.
        return dict(state='UNKNOWN',request_id=str(request_id),steps=[],current=None,
            progress_domain_committed=None,atomic_across_actions=False,
            verification_error='stored_result_unverified')


def cancel_card(factory, principal, request_id, card_digest):
    owner = links.require_principal(principal)
    with progress.internal(principal), factory() as db:
        links.lock_owner(db,owner)
        review, _ = _load(db,owner,request_id)
        require(review.card_digest == card_digest, 'card_digest_changed')
        rows = _actions(db,review,lock=True)
        require(not any(r.status == 'processing' for r in rows), 'card_busy')
        for row in rows:
            row.metadata_ = {**row.metadata_,KEY:{**row.metadata_[KEY],'state':'cancelled'}}
        db.commit()
    return get_card(factory,principal,request_id)
