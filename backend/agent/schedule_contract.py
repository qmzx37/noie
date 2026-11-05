"""Single and recurring schedules share approval, but retain distinct executors."""
from agent.schedule_schemas import SCHEDULE_ARGUMENTS as SINGLE_ARGUMENTS
from agent.schedule_recurrence_schemas import SERIES_ARGUMENTS
SCHEDULE_ARGUMENTS={**SINGLE_ARGUMENTS,**SERIES_ARGUMENTS}
