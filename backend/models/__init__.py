"""Alembic과 애플리케이션이 모든 DB 모델을 한 번에 불러오는 모듈입니다."""

from models.agent_action import AgentAction
from models.activity import Activity
from models.object_mention import ObjectMention
from models.object_identity import ObjectIdentity
from models.object_alias import ObjectAlias
from models.object_mention_identity_link import ObjectMentionIdentityLink
from models.thing_identity_transition import ThingIdentityTransition, ThingIdentityTransitionItem
from models.thing_transition_application import ThingTransitionApplication, ThingTransitionApplicationItem
from models.thing_report import ThingReport,ThingReportRevision
from models.admin_grant import AdminGrant
from models.admin_break_glass_session import AdminBreakGlassSession
from models.admin_audit_log import AdminAuditLog
from models.auth_identity import AuthIdentity
from models.chat_request import ChatRequestRecord
from models.conversation import Conversation
from models.daily_life_event import DailyLifeEvent
from models.daily_life_event_revision import DailyLifeEventRevision
from models.dream_goal import DreamGoal
from models.goal_daily_link import GoalDailyLink
from models.goal_progress_spec import GoalProgressSpec
from models.goal_progress_event import GoalProgressEvent
from models.emotion_event import EmotionEvent
from models.memory import Memory, MemoryEvidence
from models.memory_use_policy import MemoryUsePolicyEvent, MemoryUseDependency
from models.memory_extraction import MemoryExtraction
from models.message import Message
from models.user import User
from models.schedule import Schedule, ScheduleMutation
from models.schedule_series import ScheduleSeries, ScheduleSegment, ScheduleException, ScheduleSeriesMutation
from models.place_event import PlaceEvent
from models.body_state_event import BodyStateEvent
# Alembic도 새 인지 모델을 동일한 metadata에서 확인합니다.
from models.cognitive_state_event import CognitiveStateEvent
from models.recommendation import Recommendation
from models.relationship_event import RelationshipEvent

from models.place_memory import PlaceEventIdentityLink, PlaceReportRevision

__all__ = [
    "PlaceEventIdentityLink", "PlaceReportRevision",
    "Activity",
    "ObjectMention",
    "ObjectIdentity",
    "ObjectAlias",
    "ObjectMentionIdentityLink",
    "ThingIdentityTransition",
    "ThingIdentityTransitionItem",
    "ThingTransitionApplication",
    "ThingTransitionApplicationItem",
    "AdminGrant",
    "AdminBreakGlassSession",
    "AdminAuditLog",
    "AgentAction",
    "AuthIdentity",
    "ChatRequestRecord",
    "Conversation",
    "DailyLifeEvent",
    "DailyLifeEventRevision",
    "DreamGoal",
    "GoalDailyLink",
    "GoalProgressSpec", "GoalProgressEvent",
    "EmotionEvent",
    "Memory",
    "MemoryEvidence",
    "MemoryExtraction",
    "Message",
    "User",
    "Schedule",
    "ScheduleMutation",
    "ScheduleSeries", "ScheduleSegment", "ScheduleException", "ScheduleSeriesMutation",
    "PlaceEvent",
    "BodyStateEvent",
    "CognitiveStateEvent",
    "Recommendation",
    "RelationshipEvent",
]
