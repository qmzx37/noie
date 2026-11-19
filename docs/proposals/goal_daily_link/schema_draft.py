"""UNAPPLIED proposal, isolated MetaData only. Never import the application's Base."""
from sqlalchemy import (
    CheckConstraint, Column, DateTime, ForeignKeyConstraint, Index, MetaData,
    String, Table, UniqueConstraint, text,
)
from sqlalchemy.dialects.postgresql import UUID, dialect
from sqlalchemy.schema import AddConstraint, CreateIndex, CreateTable


def draft_metadata():
    metadata = MetaData()
    # Reference stubs describe ONLY the existing columns needed by this proposal.
    # They are NOT replacement models or instructions to create existing tables.
    Table('users', metadata, Column('id', UUID(as_uuid=True), primary_key=True))
    for name in ('dream_goals', 'daily_life_events', 'agent_actions'):
        Table(name, metadata,
              Column('id', UUID(as_uuid=True), primary_key=True),
              Column('user_id', UUID(as_uuid=True), nullable=False),
              UniqueConstraint('user_id', 'id', name=f'uq_{name}_user_id_id'))
    link = Table('goal_daily_links', metadata,
        Column('id', UUID(as_uuid=True), primary_key=True, server_default=text('gen_random_uuid()')),
        Column('user_id', UUID(as_uuid=True), nullable=False),
        Column('goal_id', UUID(as_uuid=True), nullable=False),
        Column('daily_life_event_id', UUID(as_uuid=True), nullable=False),
        Column('create_action_id', UUID(as_uuid=True), nullable=False),
        Column('unlink_action_id', UUID(as_uuid=True), nullable=True),
        Column('basis', String(20), nullable=False),
        Column('status', String(16), nullable=False),
        Column('snapshot_version', String(32), nullable=False),
        Column('approved_evidence_sha256', String(64), nullable=False),
        Column('created_at', DateTime(timezone=True), nullable=False, server_default=text('now()')),
        Column('unlinked_at', DateTime(timezone=True), nullable=True),
        ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='RESTRICT', name='fk_gdl_owner'),
        ForeignKeyConstraint(['user_id', 'goal_id'], ['dream_goals.user_id', 'dream_goals.id'],
                             ondelete='RESTRICT', name='fk_gdl_goal_owner'),
        ForeignKeyConstraint(['user_id', 'daily_life_event_id'], ['daily_life_events.user_id', 'daily_life_events.id'],
                             ondelete='RESTRICT', name='fk_gdl_daily_owner'),
        ForeignKeyConstraint(['user_id', 'create_action_id'], ['agent_actions.user_id', 'agent_actions.id'],
                             ondelete='RESTRICT', name='fk_gdl_create_owner'),
        ForeignKeyConstraint(['user_id', 'unlink_action_id'], ['agent_actions.user_id', 'agent_actions.id'],
                             ondelete='RESTRICT', name='fk_gdl_unlink_owner'),
        UniqueConstraint('create_action_id', name='uq_gdl_create_action'),
        UniqueConstraint('unlink_action_id', name='uq_gdl_unlink_action'),
        CheckConstraint("basis = 'user_confirmed'", name='ck_gdl_basis'),
        CheckConstraint("snapshot_version = 'goal-daily-link-v1'", name='ck_gdl_snapshot_version'),
        CheckConstraint("approved_evidence_sha256 ~ '^[0-9a-f]{64}$'", name='ck_gdl_digest'),
        CheckConstraint("(status = 'active' AND unlink_action_id IS NULL AND unlinked_at IS NULL) OR "
                        "(status = 'unlinked' AND unlink_action_id IS NOT NULL AND unlinked_at IS NOT NULL)",
                        name='ck_gdl_lifecycle'),
        CheckConstraint('unlink_action_id IS NULL OR unlink_action_id <> create_action_id', name='ck_gdl_distinct_actions'),
    )
    Index('uq_gdl_active_pair', link.c.user_id, link.c.goal_id, link.c.daily_life_event_id,
          unique=True, postgresql_where=text("status = 'active'"))
    return metadata


def proposed_upgrade_sql():
    """Compile strings only: three ALTERs, one CREATE TABLE and one CREATE INDEX."""
    metadata = draft_metadata()
    statements = []
    for name in ('dream_goals', 'daily_life_events', 'agent_actions'):
        constraint, = [c for c in metadata.tables[name].constraints if isinstance(c, UniqueConstraint)]
        statements.append(str(AddConstraint(constraint).compile(dialect=dialect())) + ';')
    link = metadata.tables['goal_daily_links']
    statements.append(str(CreateTable(link).compile(dialect=dialect())) + ';')
    index, = link.indexes
    statements.append(str(CreateIndex(index).compile(dialect=dialect())) + ';')
    return statements
