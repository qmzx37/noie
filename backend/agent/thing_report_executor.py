"""Fenced, source-bound record/revision writes; recovery reuses the committed receipt."""
from uuid import UUID
from datetime import datetime,timezone
from sqlalchemy import select
from database import SessionLocal
from account_write_guard import require_active_account_for_write
from models import AgentAction
from models.thing_report import ThingReport as Report,ThingReportRevision as Revision
from agent.thing_report_schemas import RECORD,REVISE,RecordReport,ReviseReport
from agent import thing_report_service as service
from agent.executor_registry import ExecutorResult


def execute(context,*,before_commit=None):
    owner=UUID(context.user_id)
    with SessionLocal() as db:
        try:
            require_active_account_for_write(db,owner)
            row=db.scalar(select(AgentAction).where(AgentAction.action_id==UUID(context.action_id),AgentAction.user_id==owner)
                .with_for_update().execution_options(populate_existing=True))
            if row is None or (row.status,row.attempt_count,row.tool_name)!=('processing',context.attempt_count,context.tool_name):raise ValueError('thing_report_attempt_fenced')
            service.validate(db,row)
            table=Report if row.tool_name==RECORD else Revision
            saved=db.scalar(select(table).where(table.agent_action_id==row.id))
            if saved is None:
                if row.tool_name==RECORD:
                    args=RecordReport.model_validate(row.arguments)
                    saved=Report(user_id=owner,identity_id=args.identity_id,agent_action_id=row.id,message_id=row.message_id,created_at=datetime.now(timezone.utc),
                        payload=args.payload.model_dump(mode='json'),source_digest=row.metadata_['thing_report_binding'])
                    db.add(saved);db.flush();rid=saved.id;version=1
                else:
                    args=ReviseReport.model_validate(row.arguments)
                    root=db.scalar(select(Report).where(Report.id==args.report_id,Report.user_id==owner).with_for_update())
                    if root is None:raise ValueError('thing_report_not_owned')
                    view=service.current(db,owner,root.id)
                    previous=db.scalar(select(Revision).where(Revision.report_id==root.id).order_by(Revision.revision.desc()).limit(1))
                    if args.operation=='correct':payload=args.replacement.payload.model_dump(mode='json');mid=row.message_id
                    elif args.operation=='withdraw':payload=None;mid=UUID(view['message_id'])
                    else:
                        payload=previous.payload if previous else root.payload;mid=UUID(view['message_id'])
                    saved=Revision(user_id=owner,report_id=root.id,agent_action_id=row.id,
                        identity_id=args.target_identity_id or args.identity_id,revision=args.expected_revision+1,previous_revision=args.expected_revision,
                        previous_id=previous.id if previous else None,operation=args.operation,payload_message_id=mid,payload=payload,
                        source_digest=row.metadata_['thing_report_binding'])
                    db.add(saved);db.flush();rid=root.id;version=saved.revision
                receipt=service._receipt(saved,rid,version);row.metadata_={**row.metadata_,'thing_report_receipt':receipt};db.flush()
                service.current(db,owner,rid,allow_pending=True)
            else:receipt=row.metadata_['thing_report_receipt']
            if before_commit:before_commit()
            db.commit();return ExecutorResult(outcome='thing_report_recorded' if row.tool_name==RECORD else 'thing_report_revised',data=receipt)
        except Exception as error:
            db.rollback();raise ValueError('thing_report_execution_rejected') from error
