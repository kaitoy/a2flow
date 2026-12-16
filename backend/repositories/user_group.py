"""UserGroup repository: Protocol interface and SQLModel-backed implementation.

Groups are tenant-scoped, so every query filters on the repository's
``tenant_id`` and single-row fetches go through ``_get_scoped`` rather than
``session.get`` — a cross-tenant id therefore reads as "not found" instead of
"forbidden", matching the convention in
``.claude/rules/backend-patterns.md``.

Membership lives in :class:`~models.user_group.UserGroupMember` and is replaced
wholesale, the same shape as the tool bindings in
:mod:`repositories.workflow_task_template`. Members are validated against the
group's own tenant, which is what keeps a platform-scoped ``super_admin`` out
of every group and therefore keeps ``super_admin`` un-grantable through group
inheritance.

Tags are attached through :class:`~models.tag.UserGroupTag` and delegated to
:class:`repositories.tags.TagLinks`, the same helper every other taggable
repository composes; every read view this module builds carries them.
"""

from collections.abc import Collection, Sequence
from typing import Protocol

from sqlalchemy.exc import IntegrityError
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from models.tag import UserGroupTag
from models.user import SYSTEM_USER_ID
from models.user_group import (
    UserGroup,
    UserGroupCreate,
    UserGroupMember,
    UserGroupRead,
    UserGroupUpdate,
)
from repositories._integrity import is_foreign_key_error
from repositories._scoped import TenantScopedRepository
from repositories.exceptions import (
    ForeignKeyViolationError,
    NotFoundError,
    ReferencedError,
    UniqueViolationError,
)
from repositories.query import FilterSpec, SortSpec, apply_filters, apply_sort
from repositories.tags import TagLinks
from repositories.user import UserRepository

#: Aliases for the builtin generics used in return annotations below. Both
#: classes define a ``list`` method, which shadows the builtin for every
#: annotation that follows it in the class body — the same workaround
#: :mod:`repositories.workflow_task_template` uses.
_StrList = list[str]
_GroupList = list[UserGroupRead]
_RowList = list[UserGroup]


class UserGroupRepository(Protocol):
    """Interface for UserGroup persistence operations."""

    async def get(self, group_id: str) -> UserGroupRead | None: ...

    async def list(
        self,
        *,
        limit: int,
        offset: int,
        sort: Sequence[SortSpec] = (),
        filters: Sequence[FilterSpec] = (),
        tag_ids: Sequence[str] = (),
    ) -> _GroupList: ...

    async def create(self, data: UserGroupCreate, *, user_id: str) -> UserGroupRead: ...

    async def update(
        self, group_id: str, data: UserGroupUpdate, *, user_id: str
    ) -> UserGroupRead: ...

    async def delete(self, group_id: str) -> None: ...

    async def exists(self, group_id: str) -> bool: ...

    async def list_mapped(self) -> _RowList: ...

    async def sync_mapped_membership(
        self, user_id: str, idp_groups: Collection[str]
    ) -> None: ...

    async def set_tags(
        self, group_id: str, tag_ids: Sequence[str]
    ) -> UserGroupRead: ...

    async def group_ids_for_user(self, user_id: str) -> _StrList: ...

    async def list_for_user(self, user_id: str) -> _GroupList: ...

    async def set_groups_for_user(
        self, user_id: str, group_ids: Sequence[str]
    ) -> None: ...


class SqlUserGroupRepository(TenantScopedRepository[UserGroup]):
    """SQLModel-backed implementation of UserGroupRepository.

    Takes the user repository as a collaborator so membership can be validated
    against real, same-tenant users before insertion — the cross-entity foreign
    key pattern used by :class:`repositories.workflow.SqlWorkflowRepository`.
    """

    model = UserGroup

    def __init__(
        self, session: AsyncSession, users: UserRepository, *, tenant_id: str | None
    ) -> None:
        super().__init__(session, tenant_id=tenant_id)
        self._users = users
        self._tags = TagLinks(session, UserGroupTag, tenant_id=tenant_id)

    # -- group lookups -------------------------------------------------------

    async def get(self, group_id: str) -> UserGroupRead | None:
        group = await self._get_scoped(group_id)
        if group is None:
            return None
        return UserGroupRead.from_group(
            group,
            member_ids=await self._members_for(group_id),
            tag_ids=await self._tags.for_one(group_id),
        )

    async def list(
        self,
        *,
        limit: int,
        offset: int,
        sort: Sequence[SortSpec] = (),
        filters: Sequence[FilterSpec] = (),
        tag_ids: Sequence[str] = (),
    ) -> _GroupList:
        stmt = select(UserGroup)
        stmt = self._scoped(stmt)
        for clause in self._tags.filter_clauses(col(UserGroup.id), tag_ids):
            stmt = stmt.where(clause)
        stmt = apply_filters(stmt, UserGroup, filters, readable=UserGroupRead)
        stmt = apply_sort(
            stmt,
            UserGroup,
            sort,
            default=[col(UserGroup.created_at).desc()],
            readable=UserGroupRead,
        )
        groups = list((await self._db.exec(stmt.limit(limit).offset(offset))).all())
        return await self._project_many(groups)

    # -- writes --------------------------------------------------------------

    async def create(self, data: UserGroupCreate, *, user_id: str) -> UserGroupRead:
        """Create a group and place its initial members in it.

        Args:
            data: The validated creation payload.
            user_id: Id of the user performing the write, recorded as
                ``created_by`` / ``updated_by``.

        Returns:
            The stored group with its membership attached.

        Raises:
            ForeignKeyViolationError: If any member id is not a usable user of
                this tenant.
        """
        tenant_id = self._require_tenant()
        member_ids = list(data.member_ids or [])
        await self._validate_members(member_ids)
        group = UserGroup.model_validate(
            {
                **data.model_dump(exclude={"member_ids"}),
                "tenant_id": tenant_id,
                "created_by": user_id,
                "updated_by": user_id,
            }
        )
        self._db.add(group)
        for member_id in member_ids:
            self._db.add(UserGroupMember(group_id=group.id, user_id=member_id))
        await self._commit(user_id=user_id, name=data.name, idp_group=data.idp_group)
        await self._db.refresh(group)
        return UserGroupRead.from_group(
            group, member_ids=sorted(member_ids), tag_ids=[]
        )

    async def update(
        self, group_id: str, data: UserGroupUpdate, *, user_id: str
    ) -> UserGroupRead:
        """Apply a partial update, replacing membership wholesale when supplied.

        Args:
            group_id: Identifier of the group to update.
            data: Fields to change; a ``member_ids`` of ``None`` leaves
                membership untouched.
            user_id: Id of the user performing the write.

        Returns:
            The updated group with its membership attached.

        Raises:
            NotFoundError: If no group with that id exists in this tenant.
            ForeignKeyViolationError: If any member id is not a usable user of
                this tenant.
        """
        self._require_tenant()
        group = await self._get_scoped(group_id)
        if group is None:
            raise NotFoundError("UserGroup", group_id)
        group.sqlmodel_update(
            data.model_dump(exclude_unset=True, exclude={"member_ids"})
        )
        group.updated_by = user_id
        self._db.add(group)
        if data.member_ids is not None:
            await self._validate_members(data.member_ids)
            await self._replace_members(group_id, data.member_ids)
        await self._commit(
            user_id=user_id,
            name=data.name or group.name,
            idp_group=group.idp_group,
        )
        await self._db.refresh(group)
        return UserGroupRead.from_group(
            group,
            member_ids=await self._members_for(group_id),
            tag_ids=await self._tags.for_one(group_id),
        )

    async def delete(self, group_id: str) -> None:
        """Delete a group; its membership rows cascade away with it.

        Membership rows cascade, but an :class:`~models.approval.Approval` or
        an :class:`~models.input_request.InputRequest` addressed to the group
        references it with ``ON DELETE RESTRICT``, so a group that is still
        some request's destination cannot be deleted -- dropping it would
        leave a request nobody could ever resolve. The
        database refuses that with an ``IntegrityError``, which is translated
        here so the caller sees 409 ``CONFLICT_REFERENCED`` rather than a 500.

        Args:
            group_id: Identifier of the group to delete.

        Raises:
            NotFoundError: If no group with that id exists in this tenant.
            ReferencedError: If an approval or an input request is still
                addressed to the group.
        """
        self._require_tenant()
        group = await self._get_scoped(group_id)
        if group is None:
            raise NotFoundError("UserGroup", group_id)
        try:
            await self._db.delete(group)
            await self._db.commit()
        except IntegrityError as exc:
            await self._db.rollback()
            raise ReferencedError(
                f"UserGroup {group_id} is still referenced by an approval "
                "or an input request"
            ) from exc

    async def set_tags(self, group_id: str, tag_ids: Sequence[str]) -> UserGroupRead:
        """Replace a UserGroup's tag attachments wholesale.

        Args:
            group_id: Id of the group to retag.
            tag_ids: Ids of the tags it should carry; an empty sequence detaches
                every tag.

        Returns:
            The group with its membership and refreshed tags attached.

        Raises:
            NotFoundError: If no group with that id exists in this tenant.
            ForeignKeyViolationError: If any id does not name a tag of this
                tenant.
        """
        self._require_tenant()
        group = await self._get_scoped(group_id)
        if group is None:
            raise NotFoundError("UserGroup", group_id)
        await self._tags.validate(tag_ids)
        await self._tags.replace(group_id, tag_ids)
        await self._db.commit()
        await self._db.refresh(group)
        return UserGroupRead.from_group(
            group,
            member_ids=await self._members_for(group_id),
            tag_ids=await self._tags.for_one(group_id),
        )

    async def _commit(self, *, user_id: str, name: str, idp_group: str | None) -> None:
        """Commit, translating the constraint failures a group write can hit.

        An acting user who does not exist fails the ``created_by`` /
        ``updated_by`` foreign key; a name already taken in this tenant fails
        ``uq_user_groups_tenant_id_name``; an IdP group already mapped by another
        group of this tenant fails ``ix_user_groups_tenant_id_idp_group``.
        Everything else propagates.

        Args:
            user_id: The acting user id recorded on the row.
            name: The group name the write was attempting to store, echoed back
                in the conflict error.
            idp_group: The IdP group the write was attempting to map, echoed back
                in the conflict error when that mapping is the clash.

        Raises:
            ForeignKeyViolationError: If the acting user does not exist.
            UniqueViolationError: If the name or the IdP group is already used
                in this tenant.
        """
        try:
            await self._db.commit()
        except IntegrityError as e:
            await self._db.rollback()
            if is_foreign_key_error(e):
                raise ForeignKeyViolationError("User", user_id) from e
            if idp_group is not None and "idp_group" in str(e.orig):
                raise UniqueViolationError("UserGroup", "idpGroup", idp_group) from e
            raise UniqueViolationError("UserGroup", "name", name) from e

    # -- membership from the user side ---------------------------------------

    async def group_ids_for_user(self, user_id: str) -> _StrList:
        """Return the ids of this tenant's groups that ``user_id`` belongs to.

        Args:
            user_id: Identifier of the user whose memberships to list.

        Returns:
            The sorted group ids, restricted to this repository's tenant.
        """
        stmt = (
            select(UserGroupMember.group_id)
            .join(UserGroup, onclause=col(UserGroup.id) == UserGroupMember.group_id)
            .where(
                col(UserGroupMember.user_id) == user_id,
                col(UserGroup.tenant_id) == self._tenant_id,
            )
        )
        return sorted((await self._db.exec(stmt)).all())

    async def list_for_user(self, user_id: str) -> _GroupList:
        """Return this tenant's groups that ``user_id`` belongs to.

        The membership counterpart of :meth:`list`, used by the user detail
        page so it never has to page through every group looking for one
        member.

        Args:
            user_id: Identifier of the user whose memberships to list.

        Returns:
            The groups, ordered by name, each with its membership attached.
        """
        stmt = (
            select(UserGroup)
            .join(
                UserGroupMember,
                onclause=col(UserGroup.id) == UserGroupMember.group_id,
            )
            .where(
                col(UserGroupMember.user_id) == user_id,
                col(UserGroup.tenant_id) == self._tenant_id,
            )
            .order_by(col(UserGroup.name))
        )
        groups = list((await self._db.exec(stmt)).all())
        return await self._project_many(groups)

    async def set_groups_for_user(self, user_id: str, group_ids: Sequence[str]) -> None:
        """Replace the set of this tenant's groups ``user_id`` belongs to.

        A user can only ever be a member of their own tenant's groups (see
        :meth:`_validate_members`), so replacing this tenant's set replaces
        their memberships entirely.

        Args:
            user_id: Identifier of the user whose membership to set.
            group_ids: Ids of the groups the user should end up in.

        Raises:
            ForeignKeyViolationError: If the user is not a usable member of
                this tenant, or any group id is not a group of this tenant.
        """
        self._require_tenant()
        await self._validate_members([user_id])
        for group_id in group_ids:
            if await self._get_scoped(group_id) is None:
                raise ForeignKeyViolationError("UserGroup", group_id)
        existing = await self._db.exec(
            select(UserGroupMember)
            .join(UserGroup, onclause=col(UserGroup.id) == UserGroupMember.group_id)
            .where(
                col(UserGroupMember.user_id) == user_id,
                col(UserGroup.tenant_id) == self._tenant_id,
            )
        )
        for row in existing.all():
            await self._db.delete(row)
        await self._db.flush()
        for group_id in group_ids:
            self._db.add(UserGroupMember(group_id=group_id, user_id=user_id))
        await self._db.commit()

    async def list_mapped(self) -> _RowList:
        """Return this tenant's groups that are mapped to an IdP group.

        Returns:
            The groups whose ``idp_group`` is set, in no particular order.
        """
        stmt = self._scoped(select(UserGroup)).where(
            col(UserGroup.idp_group).is_not(None)
        )
        return list((await self._db.exec(stmt)).all())

    async def sync_mapped_membership(
        self, user_id: str, idp_groups: Collection[str]
    ) -> None:
        """Make ``user_id`` a member of exactly the mapped groups named by the IdP.

        Only this tenant's mapped groups are touched: a membership row is added
        for every one whose ``idp_group`` is in ``idp_groups`` and removed from
        every other, while unmapped groups keep whatever membership they have.
        Commits once.

        Args:
            user_id: Identifier of the user whose mapped memberships to sync.
            idp_groups: Group names the identity provider reported for the user.
        """
        self._require_tenant()
        mapped = await self.list_mapped()
        wanted = {g.id for g in mapped if g.idp_group in idp_groups}
        rows = await self._db.exec(
            select(UserGroupMember).where(
                col(UserGroupMember.user_id) == user_id,
                col(UserGroupMember.group_id).in_([g.id for g in mapped]),
            )
        )
        present = set()
        for row in rows.all():
            if row.group_id in wanted:
                present.add(row.group_id)
            else:
                await self._db.delete(row)
        for group_id in wanted - present:
            self._db.add(UserGroupMember(group_id=group_id, user_id=user_id))
        await self._db.commit()

    # -- projection helpers ------------------------------------------------

    async def _project_many(self, groups: Sequence[UserGroup]) -> _GroupList:
        """Attach each group's members and tags in one query apiece.

        Reading them per group would be an N+1; both list paths go through here.

        Args:
            groups: The persisted rows to project, in the order to return them.

        Returns:
            The read views, carrying members and tag ids.
        """
        ids = [g.id for g in groups]
        members = await self._members_for_many(ids)
        tags = await self._tags.for_many(ids)
        return [
            UserGroupRead.from_group(
                g, member_ids=members.get(g.id, []), tag_ids=tags.get(g.id, [])
            )
            for g in groups
        ]

    # -- membership helpers --------------------------------------------------

    async def _members_for(self, group_id: str) -> _StrList:
        """Return the sorted member ids of one group."""
        stmt = select(UserGroupMember.user_id).where(
            col(UserGroupMember.group_id) == group_id
        )
        return sorted((await self._db.exec(stmt)).all())

    async def _members_for_many(self, group_ids: Sequence[str]) -> dict[str, _StrList]:
        """Return a mapping of group id to its sorted member ids, in one query."""
        out: dict[str, _StrList] = {gid: [] for gid in group_ids}
        if not group_ids:
            return out
        stmt = select(UserGroupMember).where(
            col(UserGroupMember.group_id).in_(group_ids)
        )
        for row in (await self._db.exec(stmt)).all():
            out.setdefault(row.group_id, []).append(row.user_id)
        return {gid: sorted(members) for gid, members in out.items()}

    async def _replace_members(self, group_id: str, member_ids: Sequence[str]) -> None:
        """Delete every membership row of ``group_id`` and insert ``member_ids`` afresh."""
        existing = await self._db.exec(
            select(UserGroupMember).where(col(UserGroupMember.group_id) == group_id)
        )
        for row in existing.all():
            await self._db.delete(row)
        # Flush the deletes before the inserts: re-adding a member that is
        # already present would otherwise collide on the composite primary key
        # when SQLAlchemy orders the INSERT ahead of the DELETE.
        await self._db.flush()
        for member_id in member_ids:
            self._db.add(UserGroupMember(group_id=group_id, user_id=member_id))

    async def _validate_members(self, member_ids: Sequence[str]) -> None:
        """Reject member ids that are not usable users of this group's tenant.

        A user qualifies only when they exist, are not soft-deleted, are not
        the seeded system user, and belong to this repository's tenant. The
        tenant check is what keeps platform-scoped users — every ``super_admin``
        and the system user — out of groups, and therefore keeps ``super_admin``
        un-grantable through group inheritance.

        A user of another tenant is reported as a missing foreign key rather
        than a forbidden one, so membership never confirms that an id exists
        somewhere else.

        Args:
            member_ids: The proposed member ids (deduplicated by the payload
                model).

        Raises:
            ForeignKeyViolationError: For the first id that does not qualify.
        """
        if not member_ids:
            return
        usable = {
            user.id
            for user in await self._users.get_many(list(member_ids))
            if user.deleted_at is None
            and user.id != SYSTEM_USER_ID
            and user.tenant_id == self._tenant_id
        }
        for member_id in member_ids:
            if member_id not in usable:
                raise ForeignKeyViolationError("User", member_id)
