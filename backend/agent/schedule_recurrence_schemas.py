"""Explicit recurrence scope, identity and bounded conflict-review contracts."""
from datetime import date
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator
from agent.schedule_schemas import CreateScheduleArguments


class RecurrenceRule(BaseModel):
    model_config = ConfigDict(extra='forbid')
    frequency: Literal['daily','weekly','monthly']
    interval: int = Field(default=1, ge=1, le=52)
    weekdays: list[int] | None = Field(default=None, min_length=1, max_length=7)
    count: int | None = Field(default=None, ge=1, le=10000)
    until: date | None = None

    @model_validator(mode='after')
    def limits(self):
        if self.count is not None and self.until is not None:
            raise ValueError('Use count OR inclusive local until date, not both')
        if self.weekdays is not None:
            if self.frequency != 'weekly' or len(set(self.weekdays)) != len(self.weekdays) or any(x<0 or x>6 for x in self.weekdays):
                raise ValueError('Distinct weekdays 0=Monday..6=Sunday are supported for weekly recurrence')
        return self


class SeriesSpec(CreateScheduleArguments):
    timezone_name: str = 'Asia/Seoul'
    recurrence: RecurrenceRule

    @model_validator(mode='after')
    def local_time(self):
        try: zone=ZoneInfo(self.timezone_name)
        except (KeyError,ValueError):raise ValueError('Unknown timezone') from None
        wall=self.start_at.replace(tzinfo=None)
        local=wall.replace(tzinfo=zone,fold=0)
        from datetime import timezone
        if local.astimezone(timezone.utc).astimezone(zone).replace(tzinfo=None)!=wall or local.utcoffset()!=self.start_at.utcoffset():
            raise ValueError('Anchor must be a real local time with matching zone offset; ambiguous anchors use fold=0')
        if self.start_at.microsecond:
            raise ValueError('Recurring anchors require whole-second precision')
        if self.end_at and (self.end_at-self.start_at).total_seconds()>604800:
            raise ValueError('Maximum occurrence duration is 7 days')
        if self.recurrence.until and self.recurrence.until<wall.date():
            raise ValueError('Until precedes the anchor')
        if self.recurrence.weekdays is not None and wall.weekday() not in self.recurrence.weekdays:
            raise ValueError('Anchor weekday must belong to the rule')
        return self


class CreateSeriesArguments(SeriesSpec):
    conflict_check_until: AwareDatetime


Scope = Literal['THIS_OCCURRENCE','THIS_AND_FOLLOWING','ENTIRE_SERIES']


class SeriesTarget(BaseModel):
    model_config = ConfigDict(extra='forbid')
    series_id: UUID
    expected_revision: int = Field(ge=1)
    scope: Scope
    occurrence_index: int | None = Field(default=None,ge=1)
    occurrence_id: UUID | None = None
    expected_exception_revision: int | None = Field(default=None,ge=0)

    @model_validator(mode='after')
    def target(self):
        from uuid import uuid5
        if self.scope=='ENTIRE_SERIES':
            if any(x is not None for x in (self.occurrence_index,self.occurrence_id,self.expected_exception_revision)):
                raise ValueError('Entire series does not accept an occurrence target')
        else:
            if self.occurrence_index is None or self.occurrence_id!=uuid5(self.series_id,f'schedule-occurrence-v1:{self.occurrence_index}'):
                raise ValueError('Exact original occurrence ID and index are required')
            if (self.scope=='THIS_OCCURRENCE')!=(self.expected_exception_revision is not None):
                raise ValueError('This occurrence requires its exception revision; 0 means no exception')
        return self


class UpdateSeriesArguments(SeriesTarget):
    replacement: SeriesSpec | CreateScheduleArguments
    conflict_check_until: AwareDatetime

    @model_validator(mode='after')
    def replacement_type(self):
        expected=CreateScheduleArguments if self.scope=='THIS_OCCURRENCE' else SeriesSpec
        if type(self.replacement) is not expected:
            raise ValueError('This occurrence changes fields only; range changes require a full recurrence spec')
        return self


class CancelSeriesArguments(SeriesTarget):
    pass


SERIES_ARGUMENTS={'create_schedule_series':CreateSeriesArguments,
                  'update_schedule_series':UpdateSeriesArguments,'cancel_schedule_series':CancelSeriesArguments}
