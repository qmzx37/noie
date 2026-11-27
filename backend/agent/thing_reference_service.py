"""Owner-only Thing reads using the unchanged Common Identity creation contract."""

from types import SimpleNamespace
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from agent.action_ownership import owned_action_context
from agent.object_identity_service import object_identities_enabled, validate_identity_action
from agent.thing_management_service import validated_thing_target
from agent.thing_reference_schemas import ThingIdentityReference
from auth_context import AuthPrincipal
from models.agent_action import AgentAction
from models.object_identity import ObjectIdentity


def read_thing_identity_reference(db, principal: AuthPrincipal, *, identity_id: UUID):
    """No flush/commit/rollback, source updates, private logs or model calls."""
    if not isinstance(principal, AuthPrincipal):
        raise HTTPException(401, "Authentication required")
    if not isinstance(identity_id, UUID):
        raise HTTPException(422, "Invalid Thing identity reference")
    if not object_identities_enabled():
        raise HTTPException(503, "Thing identity reference unavailable")
    try:
        with db.no_autoflush:
            identity = db.execute(select(ObjectIdentity.id, ObjectIdentity.agent_action_id).where(
                ObjectIdentity.id == identity_id, ObjectIdentity.user_id == principal.user_id,
                ObjectIdentity.kind == "thing", ObjectIdentity.status == "active",
                ObjectIdentity.deleted_at.is_(None))).one_or_none()
            if identity is None:
                raise HTTPException(404, "Thing identity reference not found")
            saved = db.execute(select(AgentAction.__table__).where(
                AgentAction.id == identity.agent_action_id, AgentAction.user_id == principal.user_id,
                AgentAction.status == "completed", owned_action_context())).mappings().one_or_none()
            if saved is None:
                raise HTTPException(404, "Thing identity reference not found")
            # Column snapshots avoid accepting stale or pending ORM values without flushing.
            action = SimpleNamespace(**dict(saved), metadata_=saved["metadata"])
            arguments, preview, bundle = validate_identity_action(db, action, require_result=True)
            if bundle["identity_id"] != str(identity_id) or preview.kind != "thing":
                raise HTTPException(404, "Thing identity reference not found")
            _, _, primary = validated_thing_target(db, principal.user_id, identity_id)
            return ThingIdentityReference(identity_id=identity_id, primary_alias=primary["label"],
                                          naming_basis=primary["naming_basis"])
    except SQLAlchemyError:
        raise HTTPException(503, "Thing identity reference unavailable") from None
    except HTTPException as error:
        if error.status_code in {404, 409, 422}:
            raise HTTPException(404, "Thing identity reference not found") from None
        raise HTTPException(503, "Thing identity reference unavailable") from None
    except (ValueError, TypeError, KeyError, AttributeError):
        raise HTTPException(404, "Thing identity reference not found") from None
