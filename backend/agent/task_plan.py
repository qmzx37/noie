"""Request-local dependencies for existing routing; never an execution capability."""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from hashlib import sha256
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Source = Literal['current', 'memory', 'body', 'emotion', 'cognitive', 'schedule',
    'relationship', 'place', 'object', 'goal']


class RequestTask(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)
    task_id: str = Field(min_length=1, max_length=40, pattern=r'^[a-z][a-z0-9_]*$')
    kind: Literal['read', 'record', 'judge', 'change', 'clarify']
    source: Source
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    text: str = Field(min_length=1, max_length=500)
    depends_on: tuple[str, ...] = Field(default=(), max_length=8)
    action_order: int | None = Field(default=None, ge=1, le=12)
    answer: bool = False
    tool: Literal['context', 'object_detail'] = 'context'
    result_from: str | None = None


class RequestTasks(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)
    version: Literal['request-tasks-v1', 'request-tasks-v2']
    tasks: tuple[RequestTask, ...] = Field(min_length=1, max_length=12)


def bind_read_spans(plan,question):
    """Resolve only an exact unique read-text reference; never reinterpret authority."""
    tasks=[]
    for task in plan.tasks:
        if (task.kind=='read' and question[task.start:task.end]!=task.text
                and question.count(task.text)==1):
            start=question.index(task.text)
            task=task.model_copy(update=dict(start=start,end=start+len(task.text)))
        tasks.append(task)
    return plan.model_copy(update=dict(tasks=tuple(tasks)))


def constrain_task_schema(schema):
    """Mirror existing tool/result coupling before generation; runtime verifies DAGs."""
    from copy import deepcopy
    def visit(node):
        if isinstance(node,dict):
            props=node.get('properties',{})
            if {'task_id','tool','result_from','action_order'}<=set(props):
                branches=[]
                for kind in ('root','judgment','detail'):
                    branch=deepcopy(node);p=branch['properties']
                    p['tool']={'type':'string','enum':['object_detail' if kind=='detail' else 'context']}
                    p['result_from']={'type':'null'} if kind=='root' else {'type':'string','minLength':1,'maxLength':40,'pattern':r'^[a-z][a-z0-9_]*$'}
                    if kind!='root':
                        p['kind']={'type':'string','enum':['read' if kind=='detail' else 'judge']}
                        p['source']={'type':'string','enum':['object' if kind=='detail' else 'current']}
                        p['depends_on']['minItems']=1;p['action_order']={'type':'null'}
                    branches.append(branch)
                return {'anyOf':branches}
            return {k:visit(v) for k,v in node.items()}
        if isinstance(node,list):return [visit(v) for v in node]
        return node
    return visit(schema)


@dataclass
class TaskRuntime:
    plan: RequestTasks
    owner: object
    message_id: object
    question: str
    tasks: dict = field(default_factory=dict)
    order: list = field(default_factory=list)
    error: str | None = None
    completed_orders: set = field(default_factory=set)
    attempted_orders: set = field(default_factory=set)
    active_task: str | None = None
    tool_calls: list = field(default_factory=list)
    reported_at: object | None = None

    def validate(self, actions):
        try:
            self.plan=bind_read_spans(self.plan,self.question)
            keys = [t.task_id for t in self.plan.tasks]
            if len(keys) != len(set(keys)):
                raise ValueError('duplicate_task')
            seen, active, normalized, action_orders, read_sources = set(), set(), set(), set(), set()
            nodes = {t.task_id: t for t in self.plan.tasks}
            from agent.recommendation_context import recommendation_needed
            from agent.lv4.place_context import place_question
            from agent.lv4.object_context import requested_facets
            from agent.lv4.recommendation_specialist import state_context_requested, schedule_context_requested
            from agent.lv4.recommendation_context import relationship_context_requested
            from agent.lv4.goal_context import requested as goal_requested
            domains = dict(place=place_question, object=requested_facets, schedule=schedule_context_requested,
                relationship=relationship_context_requested, goal=goal_requested,
                **{name: state_context_requested for name in ('body', 'emotion', 'cognitive')})
            for task in self.plan.tasks:
                if self.plan.version == 'request-tasks-v1' and (task.answer or task.tool != 'context' or task.result_from):
                    raise ValueError('task_version_mismatch')
                if not 0 <= task.start < task.end <= len(self.question) or self.question[task.start:task.end] != task.text:
                    raise ValueError('task_source_mismatch')
                key = (task.kind, task.source, task.start, task.end)
                if key in normalized or len(set(task.depends_on)) != len(task.depends_on):
                    raise ValueError('duplicate_task')
                normalized.add(key)
                if task.kind == 'judge' and (task.source != 'current' or not recommendation_needed(task.text)):
                    raise ValueError('judgment_not_requested')
                direct_goal = self.plan.version == 'request-tasks-v2' and task.source == 'goal' and '목표' in task.text
                if task.kind == 'read' and not direct_goal and not task.result_from and (task.source == 'current' or
                        (task.source in domains and not domains[task.source](task.text))):
                    raise ValueError('read_not_requested')
                if task.kind == 'read':
                    if task.source in read_sources and task.tool != 'object_detail':
                        raise ValueError('repeated_source_read_not_supported')
                    read_sources.add(task.source)
                if task.kind in {'record', 'change'}:
                    matches = [a for a in actions if a.execution_order == task.action_order]
                    if len(matches) != 1 or task.action_order in action_orders:
                        raise ValueError('action_not_bound')
                    action_orders.add(task.action_order)
                    action = matches[0]
                    expected = {'body_state': 'body', 'cognitive_state': 'cognitive', 'dream_goal': 'goal',
                        'daily_life': 'current'}.get(action.type, action.type)
                    if expected != task.source or action.mode != ('record' if task.kind == 'record' else 'execute'):
                        raise ValueError('action_kind_mismatch')
                elif task.action_order is not None:
                    raise ValueError('unexpected_action_binding')
                if any(dep not in nodes for dep in task.depends_on):
                    raise ValueError('unknown_dependency')
                if task.tool == 'object_detail':
                    if (task.kind != 'read' or task.source != 'object' or task.result_from not in task.depends_on
                            or nodes[task.result_from].source != 'object' or nodes[task.result_from].kind != 'read'
                            or nodes[task.result_from].tool != 'context'):
                        raise ValueError('read_tool_binding_invalid')
                elif task.result_from is not None and task.kind=='judge':
                    from agent.lv4.object_context import unresolved_reference
                    parent=nodes.get(task.result_from)
                    if (parent is None or parent.kind!='read' or parent.source!='object' or parent.tool!='context'
                            or task.result_from not in task.depends_on or not unresolved_reference(task.text)):
                        raise ValueError('judgment_result_binding_invalid')
                elif task.result_from is not None:
                    raise ValueError('unexpected_result_argument')
                if task.kind == 'record' and any(nodes[d].kind != 'record' for d in task.depends_on):
                    raise ValueError('derived_record_not_supported')
                if task.kind == 'read' and any(nodes[d].kind == 'judge' for d in task.depends_on):
                    raise ValueError('post_judgment_read_not_supported')
            if self.plan.version=='request-tasks-v1' and sum(t.kind == 'judge' for t in self.plan.tasks) > 1:
                raise ValueError('multiple_judgment_outputs_not_supported')
            def visit(key):
                if key in active:
                    raise ValueError('task_cycle')
                if key in seen:
                    return
                active.add(key)
                for dep in nodes[key].depends_on:
                    visit(dep)
                active.remove(key)
                seen.add(key)
                self.order.append(key)
            for key in sorted(keys,key=lambda k:(nodes[k].start,nodes[k].end,k)) if self.plan.version=='request-tasks-v2' else keys:
                visit(key)
            self.tasks = {key: 'pending' for key in self.order}
        except ValueError as error:
            self.error = str(error)
            self.tasks = {t.task_id: 'blocked' for t in self.plan.tasks}
        return self

    def ancestors(self, key):
        nodes = {t.task_id: t for t in self.plan.tasks}
        result = set()
        def visit(current):
            for dep in nodes[current].depends_on:
                if dep not in result:
                    result.add(dep)
                    visit(dep)
        if self.error is None:
            visit(key)
        return result

    def required(self):
        return set().union(*(self.ancestors(t.task_id) for t in self.plan.tasks if t.kind == 'judge'
            and (self.active_task is None or self.active_task == t.task_id)))

    def query(self):
        return task_query(self.plan,next(t for t in self.plan.tasks if t.task_id==self.active_task)) if self.active_task else self.question

    def prerequisites(self, run):
        if self.error:
            return
        required = self.required()
        if self.plan.version == 'request-tasks-v2':
            required |= {t.task_id for t in self.plan.tasks if t.kind == 'record'}
        for key in self.order:
            task = next(t for t in self.plan.tasks if t.task_id == key)
            if task.kind == 'change':
                self.tasks[key] = 'approval_required'
            elif task.kind == 'clarify':
                self.tasks[key] = 'needs_input'
            elif task.kind == 'record' and key in required:
                if any(self.tasks[d] != 'completed' for d in task.depends_on):
                    self.tasks[key] = 'blocked'
                else:
                    self.attempted_orders.add(task.action_order)
                    outcomes = run((task.action_order,)) or {}
                    self.tasks[key] = 'completed' if outcomes.get(task.action_order) == 'completed' else 'failed'
                    if self.tasks[key] == 'completed':
                        self.completed_orders.add(task.action_order)

    def sources(self):
        if self.error:
            return set()
        # A model plan may narrow optional work, never suppress existing safety context.
        from agent.lv4.recommendation_specialist import state_context_requested, schedule_context_requested
        from agent.lv4.place_context import place_question
        from agent.lv4.object_context import requested_facets
        from agent.lv4.recommendation_context import relationship_context_requested
        from agent.lv4.goal_context import requested as goal_requested
        required = {'memory'}
        for source, requested in (('place', place_question), ('object', requested_facets),
                ('schedule', schedule_context_requested), ('relationship', relationship_context_requested),
                ('goal', goal_requested)):
            if requested(self.query()):
                required.add(source)
        if state_context_requested(self.query()):
            required.update(('body', 'emotion', 'cognitive'))
        return required | {t.source for t in self.plan.tasks if t.kind == 'read'
            and (self.active_task is None or t.task_id in self.required())}

    def source_order(self, defaults):
        nodes = {t.task_id: t for t in self.plan.tasks}
        return tuple(dict.fromkeys([nodes[k].source for k in self.order if nodes[k].kind == 'read'] + list(defaults)))

    def may_read(self, source):
        rows = [t for t in self.plan.tasks if t.kind == 'read' and t.source == source]
        return not rows or any(all(self.tasks[d] == 'completed' for d in t.depends_on) for t in rows)

    def note_read(self, source, status):
        for task in self.plan.tasks:
            if task.kind == 'read' and task.source == source:
                self.tasks[task.task_id] = ('blocked' if any(self.tasks[d] != 'completed' for d in task.depends_on)
                    else 'completed' if status == 'loaded' else 'missing' if status in {'empty', 'filtered'} else 'failed')

    def reads(self, diagnostics):
        statuses = {d.source: d.status for d in diagnostics}
        for key in self.order:
            task = next(t for t in self.plan.tasks if t.task_id == key)
            if task.kind != 'read':
                continue
            if any(self.tasks[d] != 'completed' for d in task.depends_on):
                self.tasks[key] = 'blocked'
            else:
                status = statuses.get(task.source, 'skipped')
                self.tasks[key] = 'completed' if status == 'loaded' else 'missing' if status in {'empty', 'filtered'} else 'failed'

    def judgment_ready(self):
        return self.error is None and any(t.kind == 'judge' and
            (self.active_task is None or self.active_task==t.task_id) and
            all(self.tasks[d] == 'completed' for d in self.ancestors(t.task_id)) for t in self.plan.tasks)

    def finish(self, success):
        for task in self.plan.tasks:
            if task.kind == 'judge' and (self.active_task is None or self.active_task==task.task_id):
                self.tasks[task.task_id] = 'completed' if success else 'held'

    def fingerprint(self):
        from agent.lv4.reconsideration import digest
        return digest(dict(plan=self.plan.model_dump(mode='json'), owner=str(self.owner), message=str(self.message_id),active_task=self.active_task,
            reported_at=self.reported_at,
            input_sha256=sha256(self.question.encode()).hexdigest(), tasks=self.tasks))

    def audit(self):
        return dict(tasks=self.tasks.copy(), order=self.order[:], error=self.error,
            completed_action_orders=sorted(self.completed_orders), attempted_action_orders=sorted(self.attempted_orders),
            fingerprint=self.fingerprint(),tool_calls=self.tool_calls[:])


_runtime = ContextVar('noie_request_tasks', default=None)


def task_query(plan,task):
    """검증된 선행 조회와 후속 질문의 원문만 사용하며 이름이나 ID를 추측하지 않습니다."""
    if task.result_from:
        parent=next(t for t in plan.tasks if t.task_id==task.result_from)
        return parent.text+'\n'+task.text
    return task.text


@contextmanager
def task_scope(runtime):
    token = _runtime.set(runtime)
    try:
        yield
    finally:
        _runtime.reset(token)


def current_task_plan():
    return _runtime.get()
