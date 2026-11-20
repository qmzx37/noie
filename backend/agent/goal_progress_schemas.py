"""Exact decimal inputs and reviewed effects for the internal Progress Tool."""
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator, model_serializer

VERSION = 'goal-progress-v1'
MAX_QUANTITY = Decimal('999999999999999.999')
KINDS = ('configure','apply','revise','retract','reconfirm','review_definition','set_state')
NUMERIC_KINDS = ('apply','revise','retract','reconfirm')


def quantity(value):
    if not isinstance(value, str) or len(value) > 64:
        raise ValueError('exact_decimal_string_required')
    try:
        number = Decimal(value)
        if not number.is_finite() or not 0 <= number <= MAX_QUANTITY or number != number.quantize(Decimal('.001')):
            raise ValueError('invalid_quantity')
    except InvalidOperation:
        raise ValueError('invalid_quantity') from None
    return format(number, '.3f')


class Contract(BaseModel):
    model_config = ConfigDict(extra='forbid')


class ProgressDefinition(Contract):
    target_quantity: str
    unit: Literal['page','count','minute']
    period_start: date
    period_end: date
    timezone: str = Field(min_length=1,max_length=64)

    @field_validator('target_quantity')
    @classmethod
    def check_quantity(cls, value):
        value = quantity(value)
        if Decimal(value) <= 0: raise ValueError('positive_target_required')
        return value

    @model_validator(mode='after')
    def check_period(self):
        if self.period_end < self.period_start: raise ValueError('invalid_period')
        try: ZoneInfo(self.timezone)
        except ZoneInfoNotFoundError: raise ValueError('timezone_unavailable') from None
        return self


class ProgressEffect(Contract):
    kind: Literal['configure','apply','revise','retract','reconfirm','review_definition','set_state']
    daily_life_event_id: UUID | None = None
    performed_on: date | None = None
    link_id: UUID | None = None
    link_create_action_id: UUID | None = None
    root_event_id: UUID | None = None
    previous_bucket_event_id: UUID | None = None
    quantity_after: str | None = None
    before_quantity: str | None = None
    intent: Literal['absolute','increment'] = 'absolute'
    increment: str | None = None
    unit: Literal['page','count','minute'] | None = None
    user_reported_performed: bool | None = None
    evidence_sha256: str | None = Field(default=None,pattern='^[a-f0-9]{64}$')
    reported_state_after: Literal['unreported','in_progress','completed'] | None = None

    @field_validator('quantity_after','before_quantity','increment')
    @classmethod
    def check_quantity(cls, value):
        return None if value is None else quantity(value)

    @model_validator(mode='after')
    def shape(self):
        if self.kind in NUMERIC_KINDS:
            if None in (self.daily_life_event_id,self.performed_on,self.quantity_after,self.unit):
                raise ValueError('numeric_effect_fields_required')
            if (self.link_id is None) == (self.link_create_action_id is None):
                raise ValueError('exactly_one_link_reference_required')
            if self.kind in ('apply','revise') and self.user_reported_performed is not True:
                raise ValueError('explicit_performance_report_required')
            if self.kind in ('apply','revise') and Decimal(self.quantity_after) <= 0:
                raise ValueError('positive_quantity_required')
            if self.kind == 'retract' and Decimal(self.quantity_after) != 0: raise ValueError('retract_requires_zero')
            if self.kind != 'apply' and self.root_event_id is None: raise ValueError('root_required')
            if self.kind == 'apply' and self.root_event_id is not None: raise ValueError('new_root_required')
            if self.reported_state_after is not None: raise ValueError('separate_state_effect_required')
        else:
            if any(v is not None for v in (self.daily_life_event_id,self.performed_on,self.link_id,self.link_create_action_id,self.root_event_id,self.previous_bucket_event_id,self.quantity_after,self.before_quantity,self.unit,self.increment)) or self.intent != 'absolute':
                raise ValueError('nonnumeric_effect_fields_invalid')
        if self.kind == 'set_state' and self.reported_state_after is None: raise ValueError('state_required')
        if self.kind != 'set_state' and self.reported_state_after is not None: raise ValueError('state_tool_required')
        if self.intent == 'increment' and (self.kind != 'revise' or self.increment is None or Decimal(self.increment) <= 0):
            raise ValueError('explicit_increment_required')
        if self.intent == 'absolute' and self.increment is not None: raise ValueError('unexpected_increment')
        return self

    @model_serializer(mode='wrap')
    def serialize(self, handler):
        result = handler(self)
        # Preserve existing persisted argument digests for ordinary link-ID actions.
        if self.link_create_action_id is None:
            result.pop('link_create_action_id', None)
        return result


class ProgressPreview(Contract):
    arguments: 'ProgressArguments'
    effect_count: int
    effect_limit: Literal[32] = 32
    before_quantity: str | None
    after_quantity: str | None
    before_state: str | None
    after_state: str | None
    goal_statement: str
    evidence_status: str
    records: list[dict] = Field(default_factory=list,max_length=32)


class ProgressArguments(Contract):
    goal_id: UUID
    spec_id: UUID
    expected_head: int = Field(ge=0)
    definition: ProgressDefinition | None = None
    effects: list[ProgressEffect] = Field(min_length=1,max_length=32)
    unlink_link_id: UUID | None = None
    completion_choice: Literal['keep_completed','reopen_to_in_progress'] | None = None
    evidence_digest: str = Field(pattern='^[a-f0-9]{64}$')

    @model_validator(mode='after')
    def capacity(self):
        if len(self.effects) + int(self.unlink_link_id is not None) > 32: raise ValueError('effect_limit_exceeded')
        if sum(e.kind == 'set_state' for e in self.effects) > 1 or any(e.kind == 'set_state' for e in self.effects[:-1]):
            raise ValueError('state_effect_must_be_last')
        if (self.definition is not None) != any(e.kind == 'configure' for e in self.effects): raise ValueError('definition_required')
        if sum(e.kind == 'configure' for e in self.effects) > 1 or any(e.kind == 'configure' for e in self.effects[1:]):
            raise ValueError('configuration_must_be_first')
        return self
