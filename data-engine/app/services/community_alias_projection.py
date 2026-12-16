"""Persist and verify a shadow alias projection; call only with current trusted Mongo state."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import CommunityProfile, Tenant
from app.models.entities import CommunityAliasProjection

_ALIAS_RE = re.compile(r"[a-z0-9_]{3,20}")
_MAX_JS_COUNTER = 9_007_199_254_740_991


def _valid_counter(value: int | None) -> bool:
    return type(value) is int and 0 < value <= _MAX_JS_COUNTER


@dataclass(frozen=True)
class CurrentAliasState:
    """Already verified by the authority caller, not a payload read directly from a request."""

    owner_id: str
    owner_revision: int
    alias: str | None
    slot_version: int | None

    def __post_init__(self) -> None:
        if not self.owner_id or len(self.owner_id) > 160 or not _valid_counter(self.owner_revision):
            raise ValueError("Invalid community alias owner")
        if self.alias is None:
            if self.slot_version is not None:
                raise ValueError("A released alias has no active slot")
        elif not _ALIAS_RE.fullmatch(self.alias) or not _valid_counter(self.slot_version):
            raise ValueError("Invalid community alias slot")


def _profile_for_owner(owner_id: str):
    # The application's signed gateway binds external tenant and user to the
    # same immutable auth account ID. Neither bio nor alias is a join key.
    return select(CommunityProfile).join(Tenant, Tenant.id == CommunityProfile.tenant_id).where(
        Tenant.external_id == owner_id, CommunityProfile.user_id == owner_id,
    )


def apply_current_alias_projection(db: Session, state: CurrentAliasState) -> Literal["saved", "no_change", "no_profile"]:
    """One profile's sidecar only. Caller owns the transaction and durable acknowledgement."""
    profile = db.scalar(_profile_for_owner(state.owner_id).with_for_update(of=CommunityProfile)
                        .execution_options(include_all_tenants=True, populate_existing=True))
    if profile is None:
        return "no_profile"
    projection = db.get(CommunityAliasProjection, profile.id, populate_existing=True)
    if projection is not None and projection.owner_revision >= state.owner_revision:
        if (projection.owner_revision == state.owner_revision
                and (projection.alias, projection.slot_version) != (state.alias, state.slot_version)):
            raise ValueError("Conflicting snapshot for the same community alias revision")
        return "no_change"
    if projection is None:
        projection = CommunityAliasProjection(profile_id=profile.id)
        db.add(projection)
    projection.alias = state.alias
    projection.slot_version = state.slot_version
    projection.owner_revision = state.owner_revision
    db.flush()
    return "saved"


def publicly_visible_alias_profile(db: Session, state: CurrentAliasState) -> CommunityProfile | None:
    """Only the current verified owner and slot version may disclose a public profile."""
    if state.alias is None:
        return None
    return db.scalar(_profile_for_owner(state.owner_id)
                     .join(CommunityAliasProjection, CommunityAliasProjection.profile_id == CommunityProfile.id)
                     .where(Tenant.status == "active", CommunityProfile.profile_public.is_(True),
                            CommunityAliasProjection.alias == state.alias,
                            CommunityAliasProjection.owner_revision == state.owner_revision,
                            CommunityAliasProjection.slot_version == state.slot_version)
                     .execution_options(include_all_tenants=True, populate_existing=True))
