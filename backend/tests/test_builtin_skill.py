"""Tests for the built-in A2Flow agent skill.

Covers the seeding that gives every tenant one, the rules that keep it out of
reach of the API, and the skill store resolving it to the SKILL.md shipped with
the backend.
"""

from collections.abc import AsyncGenerator
from pathlib import Path

import pytest
import pytest_asyncio
from google.adk.skills import load_skill_from_dir
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from infrastructure.bootstrap import seed_builtin_agent_skills
from infrastructure.skill_manager import SkillManager
from models.agent_skill import (
    BUILTIN_SKILL_DIR,
    BUILTIN_SKILL_NAME,
    AgentSkill,
    AgentSkillUpdate,
    SkillSyncStatus,
)
from models.tenant import TenantCreate
from models.user import SYSTEM_USER_ID
from repositories.agent_skill import SqlAgentSkillRepository
from repositories.exceptions import AgentSkillValidationError
from repositories.secret import SqlSecretRepository
from repositories.tenant import SqlTenantRepository
from services.agent_skill import AgentSkillService
from tests._engine import make_test_engine
from tests._seed import DEFAULT_TEST_TENANT_ID, seed_tenant, seed_users


@pytest_asyncio.fixture()
async def engine() -> AsyncGenerator[AsyncEngine, None]:
    """A throwaway database with one tenant and its built-in skill."""
    eng = await make_test_engine()
    await seed_users(eng)
    await seed_tenant(eng)
    async with AsyncSession(eng) as db:
        await seed_builtin_agent_skills(db)
    yield eng
    await eng.dispose()


async def _builtins(eng: AsyncEngine) -> list[AgentSkill]:
    """Return every built-in skill row, across tenants."""
    async with AsyncSession(eng) as db:
        return list(
            (await db.exec(select(AgentSkill).where(col(AgentSkill.builtin)))).all()
        )


def _service(db: AsyncSession, store: Path) -> AgentSkillService:
    """Build the skill service over the default test tenant."""
    return AgentSkillService(
        SqlAgentSkillRepository(db, tenant_id=DEFAULT_TEST_TENANT_ID),
        SqlSecretRepository(db, tenant_id=DEFAULT_TEST_TENANT_ID),
        SkillManager(store, prune_grace_seconds=0),
    )


async def test_seeded_skill_is_ready_and_loads_from_the_bundled_dir(
    engine: AsyncEngine, tmp_path: Path
) -> None:
    [skill] = await _builtins(engine)
    assert skill.name == BUILTIN_SKILL_NAME
    assert skill.sync_status is SkillSyncStatus.ready
    assert skill.commit_sha is not None

    skill_dir = SkillManager(tmp_path, prune_grace_seconds=0).skill_dir(
        skill, skill.commit_sha
    )
    assert skill_dir == BUILTIN_SKILL_DIR
    assert load_skill_from_dir(skill_dir).frontmatter.name == "a2flow"

    async with AsyncSession(engine) as db:
        content = await _service(db, tmp_path).get_content(skill.id)
    assert content == (BUILTIN_SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")


async def test_builtin_skill_cannot_be_changed_pulled_or_deleted(
    engine: AsyncEngine, tmp_path: Path
) -> None:
    [skill] = await _builtins(engine)
    async with AsyncSession(engine) as db:
        service = _service(db, tmp_path)
        with pytest.raises(AgentSkillValidationError):
            await service.update(
                skill.id, AgentSkillUpdate(description="x"), user_id=SYSTEM_USER_ID
            )
        with pytest.raises(AgentSkillValidationError):
            await service.mark_pending(skill.id, user_id=SYSTEM_USER_ID)
        with pytest.raises(AgentSkillValidationError):
            await service.delete(skill.id)
        # Tags stay editable, so access-control tags can still gate it.
        await service.set_tags(skill.id, [])
    assert [s.id for s in await _builtins(engine)] == [skill.id]


async def test_seeding_is_idempotent_and_covers_every_tenant(
    engine: AsyncEngine,
) -> None:
    await seed_tenant(engine, "tenant-other")
    async with AsyncSession(engine) as db:
        await seed_builtin_agent_skills(db)
        await seed_builtin_agent_skills(db)
    assert len(await _builtins(engine)) == 2


async def test_seeding_skips_a_tenant_whose_skill_already_has_the_name(
    engine: AsyncEngine,
) -> None:
    await seed_tenant(engine, "tenant-other")
    async with AsyncSession(engine) as db:
        db.add(
            AgentSkill(
                name=BUILTIN_SKILL_NAME,
                repo_url="https://example.com/skills.git",
                tenant_id="tenant-other",
                created_by=SYSTEM_USER_ID,
                updated_by=SYSTEM_USER_ID,
            )
        )
        await db.commit()
        await seed_builtin_agent_skills(db)
    assert len(await _builtins(engine)) == 1


async def test_tenant_create_and_delete_carry_the_builtin_skill(
    engine: AsyncEngine,
) -> None:
    async with AsyncSession(engine) as db:
        tenant = await SqlTenantRepository(db).create(
            TenantCreate(name="acme", display_name="Acme"), user_id=SYSTEM_USER_ID
        )
        tenant_id = tenant.id
    assert len(await _builtins(engine)) == 2
    async with AsyncSession(engine) as db:
        await SqlTenantRepository(db).delete(tenant_id)
    assert len(await _builtins(engine)) == 1
