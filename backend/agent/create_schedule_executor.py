"""기존 import/주입 지점을 유지하며 공통 Schedule 실행으로 전달합니다."""
from database import SessionLocal
from agent.schedule_executor import ScheduleExecutionError as CreateScheduleError, execute_schedule


def create_schedule_executor(context, *, before_insert=None, before_commit=None):
    return execute_schedule(context, SessionLocal, before_insert=before_insert, before_commit=before_commit)
