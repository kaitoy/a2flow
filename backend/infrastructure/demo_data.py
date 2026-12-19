"""Loading and clearing the optional demo dataset, one tenant at a time.

A tenant's ``admin`` loads the dataset into their tenant, or clears it out
again, from the Admin Settings page (``routers/demo_data.py``). It is a
small, self-contained example of everything three approval-gated, mutating
workflows need -- "launch an EC2 instance", "restart a GKE pod", and "rotate
an Azure Key Vault secret" -- all inside the one tenant it is loaded into:

* three Secrets -- one holding the AWS access key id and secret access key as
  two entries, one holding a Google Cloud credential JSON (a service
  account key, or the authorized-user JSON ``gcloud`` writes) as a single
  entry, and one holding an Azure service principal's tenant id, client id,
  and client secret as three entries, all described for the admin UI,
* six MCPServers -- one stdio server reaching the managed AWS MCP Server
  through the ``mcp-proxy-for-aws`` proxy launched with ``uvx``, referencing
  the AWS entries from its ``env`` via ``${secret:NAME/KEY}``, one
  ``streamable_http`` server reaching the Google-managed GKE (Google
  Kubernetes Engine) remote MCP server, sending an OAuth 2.0 access token
  minted from that credential as its ``Authorization: Bearer`` header via a
  ``${gcp-token:NAME/KEY}`` placeholder, one stdio server launching
  Microsoft's Azure MCP Server with ``npx``, limited to its Key Vault tools
  and referencing the Azure entries from its ``env``, and three read-only
  ``script`` servers showing off in-app scripts: the Python "EC2 Cost
  Estimator", pricing instance types through the AWS Price List Query API
  with ``boto3`` and the same AWS secret entries, the JavaScript
  "Kubernetes Manifest Toolkit", validating manifests and building
  rolling-restart patches with ``js-yaml``, and the JavaScript "Secret Value
  Generator", producing random secret values with ``node:crypto``; all six
  described,
* seven MCPToolMocks that stub the demo run's side-effecting tools so a
  ``draft`` workflow run plays through without reaching AWS, a real GKE
  cluster, a real Key Vault, or waiting on a human -- ``call_aws`` and
  ``run_script`` on the AWS MCP server, each returning a successful EC2
  launch, ``patch_k8s_resource`` and ``delete_k8s_resource`` on the GKE MCP
  server, returning a successful rolling restart and a successful pod
  deletion respectively, ``keyvault_secret_get`` and
  ``keyvault_secret_create`` on the Azure MCP server, returning a list of a
  vault's secrets and a new secret version respectively, and the built-in
  ``request_approval``,
  returning ``approved``,
* three AgentSkills pointing at ``sample_skills/aws-ec2-launch``,
  ``sample_skills/gke-pod-restart``, and
  ``sample_skills/azure-keyvault-secret-rotation`` in this repository,
* one KnowledgeBase, ``AWS EC2 Pricing``, holding one source: an EC2 price
  sheet PDF (``demo_assets/ec2-on-demand-pricing.pdf``) stored in the
  ``unread`` state, so the person trying the demo turns it into wiki pages
  themselves by pressing **Read** -- after which an EC2-launch workflow
  linked to it can answer what the requested instance costs,
* four Tags -- ``AWS`` (an **access-control** tag: visible, and its
  attachments usable, only to ``Demo AWS Group`` members and ``admin``/
  ``super_admin``; attached to the AWS secret, AWS MCP server, EC2 Cost
  Estimator, the EC2-launch agent skill, the pricing knowledge base, and the
  ``call_aws`` and ``run_script`` tool mocks, showing that one tag classifies
  across resource types), ``GCP`` (also access-control, gated the same way by
  ``Demo GCP Group``; attached to the Google Cloud secret, the GKE MCP
  server, the Kubernetes Manifest Toolkit, the pod-restart agent skill, and
  the ``patch_k8s_resource`` and ``delete_k8s_resource`` tool mocks -- GKE
  is a Google Cloud product, so the same provider tag still applies),
  ``Azure`` (also access-control, gated by ``Demo Azure Group``; attached to
  the Azure secret, the Azure MCP server, the Secret Value Generator, the
  secret-rotation agent skill, and the ``keyvault_secret_get`` and
  ``keyvault_secret_create`` tool mocks), and ``Approval Required`` (a plain, non-gating tag attached to all
  three agent skills, calling out their approval gate),
* eleven Users -- two managers, ``demo-approver-1`` and ``demo-approver-2``,
  either of whom the skill can ask for approval, an AWS trio
  (``demo-aws-developer``, ``demo-aws-reviewer``, ``demo-aws-requester``) who
  build, publish, and run the EC2-launch workflow, a GCP trio
  (``demo-gcp-developer``, ``demo-gcp-reviewer``, ``demo-gcp-requester``) who
  do the same for the GKE-pod-restart workflow, and an Azure trio
  (``demo-azure-developer``, ``demo-azure-reviewer``,
  ``demo-azure-requester``) who do the same for the secret-rotation
  workflow -- each holding **no direct role at all**,
* seven UserGroups -- ``Demo Approvers``, ``Demo Requesters``,
  ``Demo Developers``, and ``Demo Reviewers`` each grant one role to their
  members, so every demo account gets its role purely by inheritance
  (each of the four holds several accounts, showing that a group's
  membership need not be a single user). ``Demo AWS Group``,
  ``Demo GCP Group``, and ``Demo Azure Group`` grant no role at all -- they
  exist solely to hold the matching access-control tag, so their members
  (that provider's developer, reviewer, and requester) can see that
  provider's tagged records and everyone else cannot -- except
  ``admin``/``super_admin``, who bypass access-control tags entirely
  regardless of group membership (see
  ``dependencies.auth.get_access_tag_ids``). That makes both the
  role-inheritance and the access-control side of the group feature visible
  in the demo dataset itself: remove a user from their role group and their
  access disappears on the next request; remove one of a trio from their
  AC group instead and that provider's records disappear from what they can
  see.

The workflows the walkthrough has an operator generate are *not* seeded --
these records are the ingredients they are assembled from. What is seeded is
a set of four **display-only** workflows (``Provision Dev EC2 Instance``,
``Launch GPU Training Instance``, ``Restart Crashlooping GKE Pod``,
``Rotate Database Password``): published, but with no task templates or design
conversation, they exist so that ninety days of generated run history -- runs,
their tasks, and their approvals -- gives the operations dashboard something to
show. That history is generated once, when the dataset is loaded, laid out
backwards from that moment; the dashboard reads it through windows anchored on
now, so it drifts out of them as days pass, and clearing the dataset and
loading it again is how an admin brings it back up to date.

One more workflow is seeded ready to run: ``Prepare Business Trip Request``,
built on the tenant's built-in ``A2Flow`` skill as if it had been generated
and published -- a prompt, four task templates, and a published version 1. It
shows the document flow end to end: the agent gathers the trip details,
drafts the request as a Markdown session file the requester can edit, sends
that exact file for approval, and converts the approved file to PDF or Word
with the built-in MCP server's ``convert_session_file``. It has no run
history. No tag is attached to any workflow; an operator is free to attach
one.

Every record is identified by a fixed id rather than by name, which makes
loading and clearing exact and idempotent no matter how the rows were renamed
in the admin UI in between -- loading again restores whatever is missing, and
it cuts the other way too for the handful of fields this module itself
declares: an existing row (a demo user seeded under an older username, a tag
seeded before it became access-control) is brought back in line with the
current declaration, the same way a demo account's direct roles are stripped
back to none. The ids are fixed *per tenant* (:class:`_DemoTenant`): the
``Default`` tenant keeps the ``DEMO_*_ID`` constants below, which it was
seeded under before the dataset became per-tenant, and every other tenant
derives its own from them.

The demo accounts get a random password nobody knows: an ``admin`` reaches
them by impersonation, or sets a password from the Users page. The
``DEMO_AWS_*`` / ``DEMO_GCP_*`` / ``DEMO_AZURE_*`` credentials are stored
only when the dataset is loaded into the ``Default`` tenant -- they belong to
whoever runs the deployment, and any tenant, a self-signed-up one included,
may load the dataset. Everywhere else the secrets hold a placeholder.

Rows are built as table models directly, not through the ``...Create``
validation models the API uses. That is deliberate: ``AgentSkillCreate``'s
``repo_url`` runs an SSRF check that resolves the host over DNS, which would
make loading the dataset depend on working name resolution.
"""

import itertools
import logging
import random
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, TypeVar
from uuid import UUID, uuid5

from sqlalchemy.exc import IntegrityError
from sqlmodel import SQLModel, col, delete, select
from sqlmodel.ext.asyncio.session import AsyncSession

from config import get_settings
from infrastructure.bootstrap import DEFAULT_TENANT_NAME
from infrastructure.builtin_mcp import CONVERT_SESSION_FILE_TOOL
from infrastructure.locks import advisory_lock, demo_data_key
from infrastructure.password import hash_password
from infrastructure.tenant_cipher import TenantCiphers
from models.agent_skill import BUILTIN_SKILL_COMMIT_SHA, AgentSkill
from models.approval import Approval, ApprovalStatus
from models.knowledge import (
    KnowledgeBase,
    KnowledgeSource,
    KnowledgeSourceKind,
    KnowledgeSourceStatus,
)
from models.mcp_server import McpCommand, MCPServer, McpTransport, ScriptLanguage
from models.mcp_tool_mock import REQUEST_APPROVAL_TOOL, MCPToolMock
from models.secret import Secret, SecretType
from models.tag import (
    AgentSkillTag,
    KnowledgeBaseTag,
    McpServerTag,
    McpToolMockTag,
    SecretTag,
    Tag,
    TagColor,
    TagLink,
    UserGroupTag,
)
from models.tenant import Tenant
from models.user import SYSTEM_USER_ID, Role, User
from models.user_group import UserGroup, UserGroupMember
from models.workflow import Workflow, WorkflowStatus
from models.workflow_execution import WorkflowExecution, WorkflowExecutionStatus
from models.workflow_published_version import (
    WorkflowPublishedVersion,
    WorkflowPublishedVersionTemplate,
    dump_templates,
)
from models.workflow_task import (
    TaskErrorKind,
    ToolBinding,
    WorkflowTask,
    WorkflowTaskStatus,
)
from models.workflow_task_template import (
    WorkflowTaskTemplate,
    WorkflowTaskTemplateDependency,
    WorkflowTaskTemplateToolBinding,
)
from repositories.user import SqlUserRepository

logger = logging.getLogger(__name__)

#: Fixed identifier of the demo ``approver`` user (the manager the sample
#: skill requests approval from).
DEMO_APPROVER_USER_ID = "00000000-0000-0000-0000-00000000d001"

#: Fixed identifier of the demo AWS ``requester`` user (who runs the
#: EC2-launch workflow).
DEMO_AWS_REQUESTER_USER_ID = "00000000-0000-0000-0000-00000000d002"

#: Fixed identifier of the demo AWS ``developer`` user (who builds and
#: registers the EC2-launch workflow, MCP server, and agent skill).
DEMO_AWS_DEVELOPER_USER_ID = "00000000-0000-0000-0000-00000000d003"

#: Fixed identifier of the second demo ``approver`` user, showing that a
#: ``Demo Approvers`` membership need not be a single account.
DEMO_APPROVER_2_USER_ID = "00000000-0000-0000-0000-00000000d004"

#: Fixed identifier of the demo GCP ``requester`` user (who runs the
#: GKE-pod-restart workflow).
DEMO_GCP_REQUESTER_USER_ID = "00000000-0000-0000-0000-00000000d005"

#: Fixed identifier of the demo GCP ``developer`` user (who builds and
#: registers the GKE-pod-restart workflow, MCP server, and agent skill).
DEMO_GCP_DEVELOPER_USER_ID = "00000000-0000-0000-0000-00000000d006"

#: Fixed identifier of the demo AWS ``reviewer`` user (who publishes the
#: EC2-launch workflow the AWS developer built).
DEMO_AWS_REVIEWER_USER_ID = "00000000-0000-0000-0000-00000000d007"

#: Fixed identifier of the demo GCP ``reviewer`` user (who publishes the
#: GKE-pod-restart workflow the GCP developer built).
DEMO_GCP_REVIEWER_USER_ID = "00000000-0000-0000-0000-00000000d008"

#: Fixed identifier of the demo Azure ``developer`` user (who builds the
#: secret-rotation workflow).
DEMO_AZURE_DEVELOPER_USER_ID = "00000000-0000-0000-0000-00000000d009"

#: Fixed identifier of the demo Azure ``reviewer`` user (who publishes the
#: secret-rotation workflow the Azure developer built).
DEMO_AZURE_REVIEWER_USER_ID = "00000000-0000-0000-0000-00000000d00a"

#: Fixed identifier of the demo Azure ``requester`` user (who runs the
#: secret-rotation workflow).
DEMO_AZURE_REQUESTER_USER_ID = "00000000-0000-0000-0000-00000000d00b"

#: Fixed identifier of the demo ``Demo Approvers`` user group.
DEMO_APPROVERS_GROUP_ID = "00000000-0000-0000-0000-00000000d401"

#: Fixed identifier of the demo ``Demo Requesters`` user group.
DEMO_REQUESTERS_GROUP_ID = "00000000-0000-0000-0000-00000000d402"

#: Fixed identifier of the demo ``Demo Developers`` user group.
DEMO_DEVELOPERS_GROUP_ID = "00000000-0000-0000-0000-00000000d403"

#: Fixed identifier of the demo ``Demo AWS Group`` user group, which grants no
#: role and exists solely to hold the access-control ``AWS`` tag.
DEMO_AWS_GROUP_ID = "00000000-0000-0000-0000-00000000d404"

#: Fixed identifier of the demo ``Demo GCP Group`` user group, which grants no
#: role and exists solely to hold the access-control ``GCP`` tag.
DEMO_GCP_GROUP_ID = "00000000-0000-0000-0000-00000000d405"

#: Fixed identifier of the demo ``Demo Reviewers`` user group.
DEMO_REVIEWERS_GROUP_ID = "00000000-0000-0000-0000-00000000d406"

#: Fixed identifier of the demo ``Demo Azure Group`` user group, which grants
#: no role and exists solely to hold the access-control ``Azure`` tag.
DEMO_AZURE_GROUP_ID = "00000000-0000-0000-0000-00000000d407"

#: Fixed identifier of the demo Secret holding the AWS credentials.
DEMO_AWS_SECRET_ID = "00000000-0000-0000-0000-00000000d101"

#: Fixed identifier of the demo Secret holding the Google Cloud API key.
DEMO_GCP_SECRET_ID = "00000000-0000-0000-0000-00000000d102"

#: Fixed identifier of the demo Secret holding the Azure service principal.
DEMO_AZURE_SECRET_ID = "00000000-0000-0000-0000-00000000d103"

# The demo MCP servers' ids are random-looking rather than the zero-padded
# pattern of the other demo ids: the agents copy a server's id into every tool
# call they make, and a model copying ``00000000-0000-0000-0000-00000000d201``
# reliably drops one of the repeated ``0000-`` groups, which the gateway then
# refuses as a tool not bound to the task.

#: Fixed identifier of the demo AWS MCP server.
DEMO_MCP_SERVER_ID = "c4b0932b-0801-4a8d-8004-9e94250bf1c4"

#: Fixed identifier of the demo GKE MCP server.
DEMO_GKE_MCP_SERVER_ID = "27fb08ed-80b9-4d38-9c58-0507d60609b2"

#: Fixed identifier of the demo EC2 Cost Estimator script MCP server.
DEMO_COST_ESTIMATOR_MCP_SERVER_ID = "8eb9c328-d955-456e-bb7c-e80d789d75aa"

#: Fixed identifier of the demo Kubernetes Manifest Toolkit script MCP server.
DEMO_K8S_TOOLKIT_MCP_SERVER_ID = "f88cf7ae-8f22-4cb4-8b0d-04a7bfe5b3e2"

#: Fixed identifier of the demo Azure MCP server.
DEMO_AZURE_MCP_SERVER_ID = "551e6db2-d729-4131-995c-e6371785f607"

#: Fixed identifier of the demo Secret Value Generator script MCP server.
DEMO_SECRET_GENERATOR_MCP_SERVER_ID = "58e0b2fa-4b1e-4594-8710-18a0bd477dfc"

#: The ids earlier versions of this module seeded the demo MCP servers under,
#: in the order of the constants above. A row still under one of them is
#: removed on the next load (:func:`_retire_old_demo_mcp_servers`) so the
#: server is registered again under its new id.
_RETIRED_DEMO_MCP_SERVER_IDS = tuple(
    f"00000000-0000-0000-0000-00000000d20{n}" for n in range(1, 7)
)

#: Fixed identifier of the demo ``aws-ec2-launch`` agent skill.
DEMO_AGENT_SKILL_ID = "00000000-0000-0000-0000-00000000d301"

#: Fixed identifier of the demo ``gke-pod-restart`` agent skill.
DEMO_GKE_SKILL_ID = "00000000-0000-0000-0000-00000000d302"

#: Fixed identifier of the demo ``azure-keyvault-secret-rotation`` agent skill.
DEMO_AZURE_SKILL_ID = "00000000-0000-0000-0000-00000000d303"

#: Fixed identifier of the demo ``AWS`` tag.
DEMO_AWS_TAG_ID = "00000000-0000-0000-0000-00000000d501"

#: Fixed identifier of the demo ``Approval Required`` tag.
DEMO_APPROVAL_TAG_ID = "00000000-0000-0000-0000-00000000d502"

#: Fixed identifier of the demo ``GCP`` tag.
DEMO_GCP_TAG_ID = "00000000-0000-0000-0000-00000000d503"

#: Fixed identifier of the demo ``Azure`` tag.
DEMO_AZURE_TAG_ID = "00000000-0000-0000-0000-00000000d504"

#: Fixed identifier of the demo ``call_aws`` tool mock (AWS MCP server).
DEMO_CALL_AWS_MOCK_ID = "00000000-0000-0000-0000-00000000d601"

#: Fixed identifier of the demo ``run_script`` tool mock (AWS MCP server).
DEMO_RUN_SCRIPT_MOCK_ID = "00000000-0000-0000-0000-00000000d602"

#: Fixed identifier of the demo ``request_approval`` built-in tool mock.
DEMO_REQUEST_APPROVAL_MOCK_ID = "00000000-0000-0000-0000-00000000d603"

#: Fixed identifier of the demo ``delete_k8s_resource`` tool mock (GKE MCP server).
DEMO_DELETE_POD_MOCK_ID = "00000000-0000-0000-0000-00000000d604"

#: Fixed identifier of the demo ``patch_k8s_resource`` tool mock (GKE MCP server).
DEMO_PATCH_WORKLOAD_MOCK_ID = "00000000-0000-0000-0000-00000000d605"

#: Fixed identifier of the demo ``keyvault_secret_create`` tool mock (Azure MCP
#: server).
DEMO_SECRET_CREATE_MOCK_ID = "00000000-0000-0000-0000-00000000d606"

#: Fixed identifier of the demo ``keyvault_secret_get`` tool mock (Azure MCP
#: server).
DEMO_SECRET_LIST_MOCK_ID = "00000000-0000-0000-0000-00000000d607"

#: Fixed identifier of the demo ``AWS EC2 Pricing`` knowledge base.
DEMO_PRICING_KB_ID = "00000000-0000-0000-0000-00000000d701"

#: Fixed identifier of the price-sheet PDF registered as that knowledge base's
#: source.
DEMO_PRICING_SOURCE_ID = "00000000-0000-0000-0000-00000000d702"

#: Fixed identifier of the display-only ``Provision Dev EC2 Instance`` workflow.
DEMO_EC2_WORKFLOW_ID = "00000000-0000-0000-0000-00000000d801"

#: Fixed identifier of the display-only ``Launch GPU Training Instance`` workflow.
DEMO_GPU_WORKFLOW_ID = "00000000-0000-0000-0000-00000000d802"

#: Fixed identifier of the display-only ``Restart Crashlooping GKE Pod`` workflow.
DEMO_GKE_WORKFLOW_ID = "00000000-0000-0000-0000-00000000d803"

#: Fixed identifier of the display-only ``Rotate Database Password`` workflow.
DEMO_ROTATION_WORKFLOW_ID = "00000000-0000-0000-0000-00000000d804"

#: Fixed identifier of the runnable ``Prepare Business Trip Request`` workflow.
DEMO_DOCUMENT_WORKFLOW_ID = "00000000-0000-0000-0000-00000000d805"

#: Name of the runnable document workflow. Not the built-in skill's name, which
#: the Generate dialog proposes by default.
DEMO_DOCUMENT_WORKFLOW_NAME = "Prepare Business Trip Request"

#: Fixed identifiers of that workflow's four task templates, in order.
DEMO_DOCUMENT_TEMPLATE_IDS = (
    "00000000-0000-0000-0000-00000000d811",
    "00000000-0000-0000-0000-00000000d812",
    "00000000-0000-0000-0000-00000000d813",
    "00000000-0000-0000-0000-00000000d814",
)

#: Namespace the per-tenant demo ids are derived in (see :class:`_DemoTenant`).
#: Never change it: a tenant's existing demo rows would no longer be found.
_DEMO_ID_NAMESPACE = UUID("6b1f2a4e-3c7d-4e9a-9f0b-5d8c2e1a7b34")


@dataclass(frozen=True)
class _DemoTenant:
    """The tenant a load or clear acts on, and how its demo rows are identified.

    The ``DEMO_*_ID`` constants are *base* ids. The ``Default`` tenant uses
    them as they are -- it was seeded under them before the dataset became
    per-tenant, so its existing rows stay findable, and the scripts and tests
    importing a constant keep pointing at a real row. Every other tenant
    derives its own id from each base id with ``uuid5``, which keeps them
    stable from one load to the next and random-looking (see the note above
    the demo MCP server ids).

    Attributes:
        id: Id of the tenant.
        legacy_ids: Whether this is the ``Default`` tenant, which uses the
            base ids unchanged and is the only one given the ``DEMO_*``
            credentials from the environment.
    """

    id: str
    legacy_ids: bool

    def row_id(self, base_id: str) -> str:
        """Return this tenant's id for the demo row whose base id is ``base_id``.

        Args:
            base_id: One of the ``DEMO_*_ID`` constants.

        Returns:
            The row's primary key in this tenant.
        """
        if self.legacy_ids:
            return base_id
        return str(uuid5(_DEMO_ID_NAMESPACE, f"{self.id}/{base_id}"))


#: Name of the demo knowledge base as shown in the admin UI.
DEMO_PRICING_KB_NAME = "AWS EC2 Pricing"

#: File name the demo price sheet is registered under, and the file read for
#: its bytes (built by ``scripts/build_demo_pricing_pdf.py``).
DEMO_PRICING_FILE_NAME = "ec2-on-demand-pricing.pdf"
_DEMO_PRICING_FILE = (
    Path(__file__).resolve().parent / "demo_assets" / DEMO_PRICING_FILE_NAME
)

#: Description shown on the demo knowledge base, written for the agents that
#: decide from it whether this knowledge base can answer their question.
_DEMO_PRICING_KB_DESCRIPTION = (
    "Amazon EC2 On-Demand prices and specs (vCPU, memory) of the instance "
    "types offered for launch, in us-east-1, us-east-2, and us-west-2, plus "
    "storage and public IP charges. Use it to answer what an instance costs "
    "per hour or per month."
)

#: Name of the demo tag shared by the secret, MCP server, and agent skill.
DEMO_AWS_TAG_NAME = "AWS"

#: Name of the demo tag shared by the Google Cloud secret and MCP server.
DEMO_GCP_TAG_NAME = "GCP"

#: Name of the demo tag shared by the Azure secret, MCP servers, and skill.
DEMO_AZURE_TAG_NAME = "Azure"

#: Name of the demo tag attached only to the agent skill.
DEMO_APPROVAL_TAG_NAME = "Approval Required"

#: Name of the demo Secret holding both AWS credentials. Its two entries are
#: embedded in the demo MCP server's ``env`` as ``${secret:NAME/KEY}``
#: placeholders.
DEMO_AWS_SECRET_NAME = "demo-aws-credentials"

#: Entry key of the AWS access key id within :data:`DEMO_AWS_SECRET_NAME`.
DEMO_ACCESS_KEY_ENTRY_KEY = "AWS_ACCESS_KEY_ID"

#: Entry key of the AWS secret access key within :data:`DEMO_AWS_SECRET_NAME`.
DEMO_SECRET_KEY_ENTRY_KEY = "AWS_SECRET_ACCESS_KEY"

#: Name of the demo Secret holding the Google Cloud credential JSON. Its
#: single entry is referenced from the demo GKE MCP server's ``headers`` by a
#: ``${gcp-token:NAME/KEY}`` placeholder, which mints an access token from it.
DEMO_GCP_SECRET_NAME = "demo-gcp-credentials"

#: Entry key of the Google Cloud credential JSON within
#: :data:`DEMO_GCP_SECRET_NAME`.
DEMO_GCP_CREDENTIALS_ENTRY_KEY = "GOOGLE_CREDENTIALS_JSON"

#: Name of the demo Secret holding the Azure service principal. Its three
#: entries are embedded in the demo Azure MCP server's ``env`` as
#: ``${secret:NAME/KEY}`` placeholders, under the same names the Azure SDK's
#: ``EnvironmentCredential`` reads.
DEMO_AZURE_SECRET_NAME = "demo-azure-credentials"

#: Entry key of the Microsoft Entra tenant id within
#: :data:`DEMO_AZURE_SECRET_NAME`.
DEMO_AZURE_TENANT_ENTRY_KEY = "AZURE_TENANT_ID"

#: Entry key of the service principal's client id within
#: :data:`DEMO_AZURE_SECRET_NAME`.
DEMO_AZURE_CLIENT_ID_ENTRY_KEY = "AZURE_CLIENT_ID"

#: Entry key of the service principal's client secret within
#: :data:`DEMO_AZURE_SECRET_NAME`.
DEMO_AZURE_CLIENT_SECRET_ENTRY_KEY = "AZURE_CLIENT_SECRET"

#: Name of the demo MCP server as shown in the admin UI.
DEMO_MCP_SERVER_NAME = "AWS MCP Server"

#: Name of the demo GKE MCP server as shown in the admin UI.
DEMO_GKE_MCP_SERVER_NAME = "GKE MCP Server"

#: Name of the demo EC2 Cost Estimator script server as shown in the admin UI.
DEMO_COST_ESTIMATOR_MCP_SERVER_NAME = "EC2 Cost Estimator"

#: Name of the demo Kubernetes Manifest Toolkit script server in the admin UI.
DEMO_K8S_TOOLKIT_MCP_SERVER_NAME = "Kubernetes Manifest Toolkit"

#: Name of the demo Azure MCP server as shown in the admin UI.
DEMO_AZURE_MCP_SERVER_NAME = "Azure MCP Server"

#: Name of the demo Secret Value Generator script server in the admin UI.
DEMO_SECRET_GENERATOR_MCP_SERVER_NAME = "Secret Value Generator"

#: Name of the demo agent skill as shown in the admin UI.
DEMO_AGENT_SKILL_NAME = "Demo AWS EC2 Launch"

#: Name of the demo GKE pod-restart agent skill in the admin UI.
DEMO_GKE_SKILL_NAME = "Demo GKE Pod Restart"

#: Name of the demo Azure Key Vault secret-rotation agent skill in the admin UI.
DEMO_AZURE_SKILL_NAME = "Demo Azure Key Vault Secret Rotation"

#: Name of the demo ``call_aws`` tool mock as shown in the admin UI.
DEMO_CALL_AWS_MOCK_NAME = "Demo AWS call_aws (EC2 launch success)"

#: Name of the demo ``run_script`` tool mock as shown in the admin UI.
DEMO_RUN_SCRIPT_MOCK_NAME = "Demo AWS run_script (EC2 launch success)"

#: Name of the demo ``request_approval`` tool mock as shown in the admin UI.
DEMO_REQUEST_APPROVAL_MOCK_NAME = "Demo request_approval (always approved)"

#: Name of the demo ``delete_k8s_resource`` tool mock as shown in the admin UI.
DEMO_DELETE_POD_MOCK_NAME = "Demo GKE delete_k8s_resource (pod restart success)"

#: Name of the demo ``patch_k8s_resource`` tool mock as shown in the admin UI.
DEMO_PATCH_WORKLOAD_MOCK_NAME = "Demo GKE patch_k8s_resource (rolling restart success)"

#: Name of the demo ``keyvault_secret_create`` tool mock as shown in the admin UI.
DEMO_SECRET_CREATE_MOCK_NAME = "Demo Azure keyvault_secret_create (rotation success)"

#: Name of the demo ``keyvault_secret_get`` tool mock as shown in the admin UI.
DEMO_SECRET_LIST_MOCK_NAME = "Demo Azure keyvault_secret_get (secret list)"

#: Proxy package the demo MCP server is launched from. Pinned to an exact
#: version rather than ``@latest``, which is what the upstream migration guide
#: recommends.
_DEMO_MCP_PROXY_PACKAGE = "mcp-proxy-for-aws@1.6.4"

#: Managed AWS MCP Server endpoint the proxy forwards SigV4-signed requests to.
#: It replaces the deprecated self-hosted ``awslabs.aws-api-mcp-server``.
_DEMO_MCP_ENDPOINT = "https://aws-mcp.us-east-1.api.aws/mcp"

#: Region :data:`_DEMO_MCP_ENDPOINT` lives in, and therefore the region the
#: proxy must sign for. Deliberately independent of :data:`_DEMO_AWS_REGION`,
#: which selects the region the *tools* operate on: the proxy does not derive
#: the signing region from the endpoint URL, it falls back to ``AWS_REGION``,
#: so leaving it implicit would break signing as soon as the two differ.
_DEMO_MCP_ENDPOINT_REGION = "us-east-1"

#: Region the demo AWS MCP server's tools act on, and the EC2 Cost
#: Estimator's default region. A tenant wanting another one edits the
#: ``AWS_REGION`` entry of the server's environment.
_DEMO_AWS_REGION = "us-east-1"

#: Google-managed GKE (Google Kubernetes Engine) remote MCP endpoint the demo
#: ``streamable_http`` server connects to -- the full endpoint, not the
#: read-only or delete-only variants, so it also exposes mutating tools such
#: as ``delete_k8s_resource``.
_DEMO_GKE_MCP_ENDPOINT = "https://container.googleapis.com/mcp"

#: Request header the demo GKE MCP server sends its OAuth 2.0 access token
#: in. Its value is ``Bearer`` plus a ``${gcp-token:NAME/KEY}`` placeholder
#: resolved at connection time (see :mod:`infrastructure.google_token`), so
#: neither the credential nor a token ever lands in the ``mcp_servers`` row.
_DEMO_GCP_AUTH_HEADER = "Authorization"

#: Package the demo Azure MCP server is launched from, pinned for the same
#: reason as :data:`_DEMO_MCP_PROXY_PACKAGE`. npm publishes the 3.x line only
#: under prerelease versions, which ``latest`` points at.
_DEMO_AZURE_MCP_PACKAGE = "@azure/mcp@3.0.0-beta.50"

#: Arguments after ``-y <package>`` that start the demo Azure MCP server.
#: ``--namespace keyvault`` keeps it to the Key Vault tools; ``--mode all``
#: exposes each operation as its own tool (``keyvault_secret_create``,
#: ``keyvault_secret_get``, ...) rather than one ``keyvault`` tool taking a
#: command, so a tool mock or an approval can single out the write. The server
#: asks for consent before every operation that touches a secret (an MCP
#: elicitation), and that question is put to the run's initiator in the chat
#: (see :mod:`infrastructure.mcp_elicitation`) -- on top of the manager's
#: approval the sample skill waits for before it writes anything. The sample
#: skill tells the design agent to bind these tools with ``elicits``, so each
#: task using one waits for the initiator to resume it before it starts.
_DEMO_AZURE_MCP_ARGS = (
    "server",
    "start",
    "--namespace",
    "keyvault",
    "--mode",
    "all",
)

#: The flag earlier versions of this module launched the demo Azure MCP server
#: with, from before A2Flow could answer the server's consent questions. Taken
#: back out of an existing row on the next load.
_RETIRED_AZURE_MCP_FLAG = "--dangerously-disable-elicitation"

#: Azure SDK credential the demo Azure MCP server is told to use. Pinning it to
#: ``EnvironmentCredential`` makes the server read the service principal from
#: its ``env`` and nothing else, instead of probing a developer sign-in
#: (Azure CLI, Visual Studio Code, a browser) that a headless sandbox lacks.
_DEMO_AZURE_TOKEN_CREDENTIALS = "EnvironmentCredential"

#: Repository the demo agent skills are cloned from, and the path within it to
#: each one's ``SKILL.md``.
_DEMO_SKILL_REPO_URL = "https://github.com/kaitoy/a2flow"
_DEMO_AWS_SKILL_REPO_PATH = "sample_skills/aws-ec2-launch"
_DEMO_GKE_SKILL_REPO_PATH = "sample_skills/gke-pod-restart"
_DEMO_AZURE_SKILL_REPO_PATH = "sample_skills/azure-keyvault-secret-rotation"

#: Stored in place of an AWS credential or Google Cloud credential JSON when
#: the matching ``DEMO_*`` variable is unset. The demo is then complete in shape
#: but cannot reach the provider until an operator edits the secret in the
#: admin UI.
_PLACEHOLDER_SECRET_VALUE = "REPLACE_ME"

#: Description shown on the demo AWS secret in the admin UI.
_DEMO_AWS_SECRET_DESCRIPTION = (
    "AWS access key and secret key used by the demo MCP server to sign "
    "requests to the managed AWS MCP endpoint."
)

#: Description shown on the demo Google Cloud secret in the admin UI.
_DEMO_GCP_SECRET_DESCRIPTION = (
    "Google Cloud credential JSON (a service account key, or the authorized-user "
    "JSON written by gcloud auth application-default login) the demo GKE MCP "
    "server mints its OAuth 2.0 access token from."
)

#: Description shown on the demo Azure secret in the admin UI.
_DEMO_AZURE_SECRET_DESCRIPTION = (
    "Azure service principal (tenant id, client id, and client secret) the "
    "demo Azure MCP server authenticates to Key Vault with."
)

#: Description shown on the demo MCP server in the admin UI.
_DEMO_MCP_SERVER_DESCRIPTION = (
    "Managed AWS MCP Server reached through the mcp-proxy-for-aws bridge, "
    "providing tools to launch and manage AWS resources such as EC2 "
    "instances."
)

#: Description shown on the demo GKE MCP server in the admin UI.
_DEMO_GKE_MCP_SERVER_DESCRIPTION = (
    "Google-managed GKE (Google Kubernetes Engine) remote MCP server, "
    "providing tools to manage GKE clusters and their Kubernetes resources -- "
    "including mutating tools such as rolling-restarting a workload or "
    "deleting a pod."
)

#: Description shown on the demo Azure MCP server in the admin UI.
_DEMO_AZURE_MCP_SERVER_DESCRIPTION = (
    "Microsoft's Azure MCP Server, limited to its Key Vault tools, for "
    "listing and writing Key Vault secrets, keys, and certificates. Asks the "
    "run's initiator to confirm in the chat before each operation on a secret, "
    "so bind its tools as asking the initiator."
)

#: Description shown on the demo EC2 Cost Estimator server in the admin UI.
_DEMO_COST_ESTIMATOR_DESCRIPTION = (
    "Python script server that estimates the monthly On-Demand cost of EC2 "
    "instance types in a region, from prices fetched live from the AWS Price "
    "List. Read-only."
)

#: Description shown on the demo Kubernetes Manifest Toolkit server in the
#: admin UI.
_DEMO_K8S_TOOLKIT_DESCRIPTION = (
    "JavaScript script server that validates Kubernetes manifests and builds "
    "the patch that rolling-restarts a workload. Computes only; it never "
    "reaches a cluster."
)

#: Description shown on the demo Secret Value Generator server in the admin UI.
_DEMO_SECRET_GENERATOR_DESCRIPTION = (
    "JavaScript script server that generates a cryptographically random "
    "secret value. Computes only; it never reaches Azure."
)

#: Packages the EC2 Cost Estimator installs, pinned for the same reason as
#: :data:`_DEMO_MCP_PROXY_PACKAGE`.
_DEMO_COST_ESTIMATOR_PACKAGES = ["boto3==1.43.103"]

#: Packages the Kubernetes Manifest Toolkit installs, pinned likewise.
_DEMO_K8S_TOOLKIT_PACKAGES = ["js-yaml@5.4.2"]

#: Source of the EC2 Cost Estimator. It prices through the Price List Query
#: API, which needs AWS credentials (with ``pricing:GetProducts``) but returns
#: only the matching products -- the unauthenticated bulk offer file for EC2
#: runs to gigabytes per region.
_DEMO_COST_ESTIMATOR_SOURCE = '''\
"""Estimate EC2 On-Demand costs from the AWS Price List Query API."""

import json

import boto3

#: Average days in a month (365 / 12).
_DAYS_PER_MONTH = 30.42


def _hourly_usd(instance_type: str, region: str) -> float:
    # The Price List Query API is served from us-east-1 whatever region is priced.
    client = boto3.client("pricing", region_name="us-east-1")
    filters = {
        "instanceType": instance_type,
        "regionCode": region,
        "operatingSystem": "Linux",
        "tenancy": "Shared",
        "preInstalledSw": "NA",
        "capacitystatus": "Used",
    }
    response = client.get_products(
        ServiceCode="AmazonEC2",
        Filters=[
            {"Type": "TERM_MATCH", "Field": field, "Value": value}
            for field, value in filters.items()
        ],
        MaxResults=1,
    )
    if not response["PriceList"]:
        raise ValueError(f"No On-Demand Linux price for {instance_type} in {region}")
    product = json.loads(response["PriceList"][0])
    term = next(iter(product["terms"]["OnDemand"].values()))
    dimension = next(iter(term["priceDimensions"].values()))
    return float(dimension["pricePerUnit"]["USD"])


def estimate_monthly_cost(
    instance_type: str, region: str = "us-east-1", hours_per_day: float = 24
) -> dict:
    """Estimate the monthly On-Demand cost of one EC2 instance, in USD.

    Prices a Linux instance on shared tenancy with no pre-installed software,
    fetched live from the AWS Price List. Storage and data transfer are not
    included.

    Args:
        instance_type: Instance type, such as t3.micro.
        region: Region code, such as ap-northeast-1.
        hours_per_day: Hours per day the instance runs.
    """
    hourly = _hourly_usd(instance_type, region)
    return {
        "instance_type": instance_type,
        "region": region,
        "hourly_usd": hourly,
        "hours_per_day": hours_per_day,
        "monthly_usd": round(hourly * hours_per_day * _DAYS_PER_MONTH, 2),
        "assumptions": (
            "Linux, shared tenancy, On-Demand; excludes EBS and data transfer"
        ),
    }


def compare_instance_types(
    instance_types: list[str], region: str = "us-east-1"
) -> list[dict]:
    """Compare the monthly On-Demand cost of EC2 instance types, cheapest first.

    Args:
        instance_types: Instance types to compare, such as ["t3.micro", "t3.small"].
        region: Region code, such as ap-northeast-1.
    """
    estimates = [estimate_monthly_cost(t, region) for t in instance_types]
    return sorted(estimates, key=lambda estimate: estimate["monthly_usd"])
'''

#: Source of the Kubernetes Manifest Toolkit. Each exported function takes the
#: call's arguments object and carries its own ``description`` and
#: ``inputSchema`` (see ``infrastructure/script_runners/node_runner.mjs``).
_DEMO_K8S_TOOLKIT_SOURCE = """\
import { loadAll } from "js-yaml";

const RESTARTABLE_KINDS = ["Deployment", "StatefulSet", "DaemonSet"];

export function validate_manifest({ manifest }) {
  let documents;
  try {
    documents = loadAll(manifest).filter((doc) => doc != null);
  } catch (error) {
    return { valid: false, error: String(error.message ?? error), documents: [] };
  }
  const results = documents.map((doc) => {
    if (typeof doc !== "object" || Array.isArray(doc)) {
      return { errors: ["document is not a mapping"] };
    }
    const errors = [];
    if (!doc.apiVersion) errors.push("missing apiVersion");
    if (!doc.kind) errors.push("missing kind");
    if (!doc.metadata?.name) errors.push("missing metadata.name");
    return {
      kind: doc.kind,
      name: doc.metadata?.name,
      namespace: doc.metadata?.namespace ?? "default",
      errors,
    };
  });
  return { valid: results.every((r) => r.errors.length === 0), documents: results };
}
validate_manifest.description =
  "Parse a Kubernetes manifest (one or more YAML documents) and check that " +
  "each document has apiVersion, kind, and metadata.name.";
validate_manifest.inputSchema = {
  type: "object",
  properties: { manifest: { type: "string", description: "The manifest YAML." } },
  required: ["manifest"],
};

export function build_restart_patch({ kind, name, namespace = "default" }) {
  if (!RESTARTABLE_KINDS.includes(kind)) {
    throw new Error(
      `${kind} cannot be rolling-restarted; use one of ${RESTARTABLE_KINDS.join(", ")}`,
    );
  }
  const restartedAt = new Date().toISOString();
  return {
    kind,
    name,
    namespace,
    patchType: "strategic-merge",
    patch: {
      spec: {
        template: {
          metadata: {
            annotations: { "kubectl.kubernetes.io/restartedAt": restartedAt },
          },
        },
      },
    },
  };
}
build_restart_patch.description =
  "Build the patch that rolling-restarts a Deployment, StatefulSet, or " +
  "DaemonSet -- the same one `kubectl rollout restart` applies.";
build_restart_patch.inputSchema = {
  type: "object",
  properties: {
    kind: { type: "string", enum: RESTARTABLE_KINDS },
    name: { type: "string", description: "The workload's name." },
    namespace: { type: "string", default: "default" },
  },
  required: ["kind", "name"],
};
"""

#: Source of the Secret Value Generator. Like the Kubernetes Manifest Toolkit,
#: the exported function takes the call's arguments object and carries its own
#: ``description`` and ``inputSchema``. It needs no packages: ``node:crypto``
#: is built in.
_DEMO_SECRET_GENERATOR_SOURCE = """\
import { randomBytes } from "node:crypto";

export function generate_secret_value({ length = 32 }) {
  if (!Number.isInteger(length) || length < 16 || length > 256) {
    throw new Error("length must be an integer from 16 to 256");
  }
  // base64url of ceil(length * 3 / 4) random bytes, cut to the exact length.
  const value = randomBytes(Math.ceil((length * 3) / 4))
    .toString("base64url")
    .slice(0, length);
  return { value, length, alphabet: "base64url (A-Z a-z 0-9 - _)" };
}
generate_secret_value.description =
  "Generate a cryptographically random secret value of the given length, " +
  "using URL-safe base64 characters.";
generate_secret_value.inputSchema = {
  type: "object",
  properties: {
    length: { type: "integer", minimum: 16, maximum: 256, default: 32 },
  },
};
"""

#: Description shown on the demo ``AWS`` tag in the admin UI.
_DEMO_AWS_TAG_DESCRIPTION = (
    "Resources that talk to AWS: credentials, MCP servers, and agent skills "
    "scoped to the AWS provider."
)

#: Description shown on the demo ``GCP`` tag in the admin UI.
_DEMO_GCP_TAG_DESCRIPTION = (
    "Resources that talk to Google Cloud: credentials, MCP servers, and agent "
    "skills scoped to the GCP provider."
)

#: Description shown on the demo ``Azure`` tag in the admin UI.
_DEMO_AZURE_TAG_DESCRIPTION = (
    "Resources that talk to Azure: credentials, MCP servers, and agent skills "
    "scoped to the Azure provider."
)

#: Description shown on the demo ``Approval Required`` tag in the admin UI.
_DEMO_APPROVAL_TAG_DESCRIPTION = (
    "Marks an agent skill whose workflow must pause for a manager's approval "
    "before it proceeds."
)

_RowT = TypeVar("_RowT", bound=SQLModel)


@dataclass(frozen=True)
class _DemoUserSpec:
    """The fixed identity of one demo user, minus its password.

    Carries no role: every demo account is granted its role through the
    matching :class:`_DemoGroupSpec` instead.

    Attributes:
        id: Fixed primary key, so the user can be found again for removal.
        username: Login name, unique within the tenant.
        first_name: Given name shown in the UI.
        last_name: Family name shown in the UI.
    """

    id: str
    username: str
    first_name: str
    last_name: str


@dataclass(frozen=True)
class _DemoGroupSpec:
    """One demo user group: at most one role granted to one or more members.

    Attributes:
        id: Fixed primary key, so the group can be found again for removal.
        name: Group name shown in the admin UI, unique within the tenant.
        description: Sentence shown on the group list and detail pages.
        role: The one role this group grants to its members, or ``None`` for
            a group that grants no role at all -- used for a group whose only
            purpose is to hold an access-control tag (see
            :data:`DEMO_AWS_GROUP_ID` / :data:`DEMO_GCP_GROUP_ID`).
        member_ids: Ids of the demo users placed in the group.
    """

    id: str
    name: str
    description: str
    role: Role | None
    member_ids: tuple[str, ...]


#: The demo accounts, in creation order. Each is created with an empty
#: ``roles`` list and gets its role, and separately its access-control tag,
#: from whichever entries of :data:`_DEMO_GROUPS` list it among their members.
_DEMO_USERS = (
    _DemoUserSpec(
        id=DEMO_APPROVER_USER_ID,
        username="demo-approver-1",
        first_name="Alice",
        last_name="Anderson",
    ),
    _DemoUserSpec(
        id=DEMO_AWS_REQUESTER_USER_ID,
        username="demo-aws-requester",
        first_name="Bob",
        last_name="Martinez",
    ),
    _DemoUserSpec(
        id=DEMO_AWS_DEVELOPER_USER_ID,
        username="demo-aws-developer",
        first_name="Carol",
        last_name="Bennett",
    ),
    _DemoUserSpec(
        id=DEMO_AWS_REVIEWER_USER_ID,
        username="demo-aws-reviewer",
        first_name="Grace",
        last_name="Holloway",
    ),
    _DemoUserSpec(
        id=DEMO_APPROVER_2_USER_ID,
        username="demo-approver-2",
        first_name="Diana",
        last_name="Foster",
    ),
    _DemoUserSpec(
        id=DEMO_GCP_REQUESTER_USER_ID,
        username="demo-gcp-requester",
        first_name="Ethan",
        last_name="Cole",
    ),
    _DemoUserSpec(
        id=DEMO_GCP_DEVELOPER_USER_ID,
        username="demo-gcp-developer",
        first_name="Fiona",
        last_name="Grant",
    ),
    _DemoUserSpec(
        id=DEMO_GCP_REVIEWER_USER_ID,
        username="demo-gcp-reviewer",
        first_name="Henry",
        last_name="Ito",
    ),
    _DemoUserSpec(
        id=DEMO_AZURE_DEVELOPER_USER_ID,
        username="demo-azure-developer",
        first_name="Isabel",
        last_name="Novak",
    ),
    _DemoUserSpec(
        id=DEMO_AZURE_REVIEWER_USER_ID,
        username="demo-azure-reviewer",
        first_name="Jonas",
        last_name="Keller",
    ),
    _DemoUserSpec(
        id=DEMO_AZURE_REQUESTER_USER_ID,
        username="demo-azure-requester",
        first_name="Kai",
        last_name="Lindqvist",
    ),
)

#: The demo user groups. ``Demo Approvers``, ``Demo Requesters``,
#: ``Demo Developers``, and ``Demo Reviewers`` each grant one role to their
#: members -- the sample skill looks for a user holding ``approver`` to route
#: its approval request to; ``requester`` is the role that may execute a
#: workflow; ``developer`` is the role that may build and register a
#: workflow, MCP server, or agent skill; ``reviewer`` is the role that may
#: publish or deactivate one. Granting each through a group rather than
#: directly is what makes the demo exercise role inheritance; every one of
#: the four holds several members, showing that a group's role reaches every
#: one of its members, not just a single account.
#:
#: ``Demo AWS Group``, ``Demo GCP Group``, and ``Demo Azure Group`` grant no
#: role at all (``role=None``) -- their only purpose is to hold the matching
#: access-control tag (see :func:`_seed_demo_tags`), so their members, and
#: only their members, can see that provider's tagged records. Each demo
#: developer/requester/reviewer therefore belongs to two groups: one for
#: their role, one for their provider's access.
_DEMO_GROUPS = (
    _DemoGroupSpec(
        id=DEMO_APPROVERS_GROUP_ID,
        name="Demo Approvers",
        description="Managers who can be designated as workflow approvers.",
        role=Role.approver,
        member_ids=(DEMO_APPROVER_USER_ID, DEMO_APPROVER_2_USER_ID),
    ),
    _DemoGroupSpec(
        id=DEMO_REQUESTERS_GROUP_ID,
        name="Demo Requesters",
        description="People who can run published workflows.",
        role=Role.requester,
        member_ids=(
            DEMO_AWS_REQUESTER_USER_ID,
            DEMO_GCP_REQUESTER_USER_ID,
            DEMO_AZURE_REQUESTER_USER_ID,
        ),
    ),
    _DemoGroupSpec(
        id=DEMO_DEVELOPERS_GROUP_ID,
        name="Demo Developers",
        description="People who can build workflows, MCP servers, and agent skills.",
        role=Role.developer,
        member_ids=(
            DEMO_AWS_DEVELOPER_USER_ID,
            DEMO_GCP_DEVELOPER_USER_ID,
            DEMO_AZURE_DEVELOPER_USER_ID,
        ),
    ),
    _DemoGroupSpec(
        id=DEMO_REVIEWERS_GROUP_ID,
        name="Demo Reviewers",
        description="People who can publish or deactivate a workflow.",
        role=Role.reviewer,
        member_ids=(
            DEMO_AWS_REVIEWER_USER_ID,
            DEMO_GCP_REVIEWER_USER_ID,
            DEMO_AZURE_REVIEWER_USER_ID,
        ),
    ),
    _DemoGroupSpec(
        id=DEMO_AWS_GROUP_ID,
        name="Demo AWS Group",
        description=("Holds the access-control 'AWS' tag; grants no role of its own."),
        role=None,
        member_ids=(
            DEMO_AWS_DEVELOPER_USER_ID,
            DEMO_AWS_REQUESTER_USER_ID,
            DEMO_AWS_REVIEWER_USER_ID,
        ),
    ),
    _DemoGroupSpec(
        id=DEMO_GCP_GROUP_ID,
        name="Demo GCP Group",
        description=("Holds the access-control 'GCP' tag; grants no role of its own."),
        role=None,
        member_ids=(
            DEMO_GCP_DEVELOPER_USER_ID,
            DEMO_GCP_REQUESTER_USER_ID,
            DEMO_GCP_REVIEWER_USER_ID,
        ),
    ),
    _DemoGroupSpec(
        id=DEMO_AZURE_GROUP_ID,
        name="Demo Azure Group",
        description=(
            "Holds the access-control 'Azure' tag; grants no role of its own."
        ),
        role=None,
        member_ids=(
            DEMO_AZURE_DEVELOPER_USER_ID,
            DEMO_AZURE_REQUESTER_USER_ID,
            DEMO_AZURE_REVIEWER_USER_ID,
        ),
    ),
)

#: The tool of the demo AWS MCP server that runs one AWS CLI command.
_DEMO_CALL_AWS_TOOL = "aws___call_aws"

#: The tool of the demo AWS MCP server that runs a script (AWS CLI + boto3).
_DEMO_RUN_SCRIPT_TOOL = "aws___run_script"

#: The tool of the demo GKE MCP server that patches a Kubernetes resource --
#: used here to trigger a rolling restart of a Deployment/StatefulSet by
#: bumping a restart-timestamp annotation on its pod template. Connected
#: directly over ``streamable_http`` with no proxy in between, so the tool
#: carries the bare name the Google-managed server itself declares, unlike
#: the AWS tools above (bridged, and namespaced, through
#: ``mcp-proxy-for-aws``).
_DEMO_PATCH_WORKLOAD_TOOL = "patch_k8s_resource"

#: The tool of the demo GKE MCP server that deletes a Kubernetes resource --
#: used here as the single-pod fallback restart path. Connected the same way
#: as :data:`_DEMO_PATCH_WORKLOAD_TOOL`.
_DEMO_DELETE_POD_TOOL = "delete_k8s_resource"

#: The tool of the demo Azure MCP server that writes a Key Vault secret.
#: Writing under an existing name adds a new version, which is how the sample
#: skill rotates one. Launched with ``--mode all`` and connected over stdio
#: with no proxy in between, so the tool carries the bare name the server
#: itself declares.
_DEMO_SECRET_CREATE_TOOL = "keyvault_secret_create"

#: The tool of the demo Azure MCP server that reads Key Vault secrets. Called
#: with no ``secret`` name it lists the vault's secrets, which is the only way
#: the sample skill uses it -- named, it would return the value.
_DEMO_SECRET_LIST_TOOL = "keyvault_secret_get"

#: Secret name shared by the Azure mocks' list and write results, so the story
#: they tell is self-consistent: the secret the run picks from the list is the
#: one that gets a new version.
_DEMO_MOCK_SECRET_NAME = "db-password"

#: Instance id shared by the ``call_aws`` and ``run_script`` mock results, so a
#: run that happens to call both still tells one consistent story.
_DEMO_MOCK_INSTANCE_ID = "i-0a1b2c3d4e5f67890"

#: Structured result of the demo ``call_aws`` mock: the JSON an
#: ``aws ec2 run-instances`` call prints, trimmed to the fields the sample skill
#: reads back to the user (the instance id and its state).
_DEMO_CALL_AWS_RESULT: dict[str, Any] = {
    "Instances": [
        {
            "InstanceId": _DEMO_MOCK_INSTANCE_ID,
            "ImageId": "ami-0demoamazonlinux2023",
            "InstanceType": "t3.medium",
            "State": {"Code": 0, "Name": "pending"},
            "PrivateIpAddress": "10.0.12.34",
            "SubnetId": "subnet-0demo1234567890",
            "KeyName": "demo-keypair",
            "SecurityGroups": [
                {"GroupId": "sg-0demo1234567890", "GroupName": "demo-sg"}
            ],
            "Placement": {"AvailabilityZone": "us-east-1a"},
            "Tags": [{"Key": "Name", "Value": "demo-instance"}],
            "LaunchTime": "2026-01-01T00:00:00+00:00",
        }
    ],
    "OwnerId": "123456789012",
    "ReservationId": "r-0demo1234567890",
}

#: Structured result of the demo ``run_script`` mock: the exit status, captured
#: output, and a small parsed result a script-runner tool returns.
_DEMO_RUN_SCRIPT_RESULT: dict[str, Any] = {
    "status": "success",
    "exit_code": 0,
    "stdout": f"Launched {_DEMO_MOCK_INSTANCE_ID} in us-east-1a; state: pending\n",
    "stderr": "",
    "result": {
        "instance_id": _DEMO_MOCK_INSTANCE_ID,
        "instance_type": "t3.medium",
        "availability_zone": "us-east-1a",
        "state": "pending",
    },
}

#: Workload and pod identity shared by the demo GKE mocks' requests and
#: results, so the story they tell is self-consistent: the pod belongs to the
#: Deployment.
_DEMO_MOCK_WORKLOAD_KIND = "Deployment"
_DEMO_MOCK_WORKLOAD_NAME = "api"
_DEMO_MOCK_POD_NAME = "api-7d4f8-abc12"
_DEMO_MOCK_POD_NAMESPACE = "prod"

#: Structured result of the demo ``patch_k8s_resource`` mock: the workload
#: identity and rollout status a real pod-template patch against the GKE MCP
#: server would report back.
_DEMO_PATCH_WORKLOAD_RESULT: dict[str, Any] = {
    "kind": _DEMO_MOCK_WORKLOAD_KIND,
    "name": _DEMO_MOCK_WORKLOAD_NAME,
    "namespace": _DEMO_MOCK_POD_NAMESPACE,
    "status": "patched",
    "message": (
        f"{_DEMO_MOCK_WORKLOAD_KIND} {_DEMO_MOCK_WORKLOAD_NAME} pod template "
        "patched; rolling restart in progress (3/3 pods replaced)."
    ),
}

#: Structured result of the demo ``delete_k8s_resource`` mock: the pod
#: identity and status a real deletion call against the GKE MCP server would
#: report back.
_DEMO_DELETE_POD_RESULT: dict[str, Any] = {
    "kind": "Pod",
    "name": _DEMO_MOCK_POD_NAME,
    "namespace": _DEMO_MOCK_POD_NAMESPACE,
    "status": "deleted",
    "message": (
        f"Pod {_DEMO_MOCK_POD_NAME} deleted; its owning ReplicaSet is recreating it."
    ),
}

#: Structured result of the demo ``keyvault_secret_create`` mock: the shape
#: the real Azure MCP Server reports for a successful write -- the secret's
#: name and attributes, with no version id. The real result also echoes the
#: written value; the mock leaves it out, since it cannot know the value the run
#: generated and has no reason to make one up.
_DEMO_SECRET_CREATE_RESULT: dict[str, Any] = {
    "name": _DEMO_MOCK_SECRET_NAME,
    "enabled": True,
    "createdOn": "2026-01-01T00:00:00+00:00",
    "updatedOn": "2026-01-01T00:00:00+00:00",
}

#: Structured result of the demo ``keyvault_secret_get`` mock: what the real
#: Azure MCP Server returns when listing a vault -- secret names only, with no
#: attributes or values -- so a draft run has something to pick the secret to
#: rotate from.
_DEMO_SECRET_LIST_RESULT: dict[str, Any] = {
    "secrets": [
        _DEMO_MOCK_SECRET_NAME,
        "storage-connection-string",
        "third-party-api-key",
    ]
}

#: Description shown on the demo ``call_aws`` tool mock in the admin UI.
_DEMO_CALL_AWS_MOCK_DESCRIPTION = (
    "Stubs the AWS MCP Server's call_aws tool with a successful ec2 "
    "run-instances result, so a draft run of the demo workflow completes its "
    "launch step without reaching AWS."
)

#: Description shown on the demo ``run_script`` tool mock in the admin UI.
_DEMO_RUN_SCRIPT_MOCK_DESCRIPTION = (
    "Stubs the AWS MCP Server's run_script tool with a successful EC2 launch, "
    "so a draft run of the demo workflow completes its launch step without "
    "reaching AWS."
)

#: Description shown on the demo ``keyvault_secret_create`` tool mock in the
#: admin UI.
_DEMO_SECRET_CREATE_MOCK_DESCRIPTION = (
    "Stubs the Azure MCP Server's keyvault_secret_create tool with a "
    "successful write, so a draft run of the demo workflow completes its "
    "rotation step without reaching a real Key Vault."
)

#: Description shown on the demo ``keyvault_secret_get`` tool mock in the
#: admin UI.
_DEMO_SECRET_LIST_MOCK_DESCRIPTION = (
    "Stubs the Azure MCP Server's keyvault_secret_get tool with a made-up list "
    "of a vault's secrets, so a draft run of the demo workflow can choose the "
    "secret to rotate without reaching a real Key Vault."
)

#: Description shown on the demo ``request_approval`` tool mock in the admin UI.
_DEMO_REQUEST_APPROVAL_MOCK_DESCRIPTION = (
    "Stubs the built-in request_approval tool as approved, so a draft run of "
    "the demo workflow plays through without waiting on a manager's decision."
)

#: Description shown on the demo ``patch_k8s_resource`` tool mock in the admin UI.
_DEMO_PATCH_WORKLOAD_MOCK_DESCRIPTION = (
    "Stubs the GKE MCP Server's patch_k8s_resource tool with a successful "
    "rolling restart, so a draft run of the demo workflow completes its "
    "restart step without reaching a real GKE cluster."
)

#: Description shown on the demo ``delete_k8s_resource`` tool mock in the admin UI.
_DEMO_DELETE_POD_MOCK_DESCRIPTION = (
    "Stubs the GKE MCP Server's delete_k8s_resource tool with a successful "
    "pod deletion, so a draft run of the demo workflow can still complete "
    "the single-pod fallback restart path without reaching a real GKE "
    "cluster."
)


@dataclass(frozen=True)
class _DemoToolMockSpec:
    """One demo tool mock: a single constant response standing in for one tool.

    Attributes:
        id: Fixed primary key, so the mock can be found again for removal.
        name: Mock name shown in the admin UI, unique within the tenant.
        description: Sentence shown on the mock list and the Run dialog.
        mcp_server_id: Id of the registered MCP server the mocked tool belongs
            to, or ``None`` for a built-in agent tool.
        tool_name: The tool this mock stands in for.
        response: The single ``{"kind", "value"}`` response entry, returned for
            every call the run makes to the tool.
    """

    id: str
    name: str
    description: str
    mcp_server_id: str | None
    tool_name: str
    response: dict[str, Any]


#: The demo tool mocks, all in the tenant the dataset is loaded into. The first two stub
#: tools of the demo AWS MCP server (see :func:`_seed_demo_mcp_server`); the
#: third and fourth stub the demo GKE MCP server's tools (see
#: :func:`_seed_demo_gke_mcp_server`) -- rolling-restarting a Deployment/
#: StatefulSet, and, as a fallback, deleting a single pod; the fifth stubs the
#: demo Azure MCP server's secret listing and write (see
#: :func:`_seed_demo_azure_mcp_server`); the seventh stubs the built-in
#: :data:`~models.mcp_tool_mock.REQUEST_APPROVAL_TOOL`. Checked in a draft
#: run's Run dialog, together they let any of the three sample workflows run
#: end to end without reaching AWS, a real GKE cluster, a real Key Vault, or
#: an approver.
_DEMO_TOOL_MOCKS = (
    _DemoToolMockSpec(
        id=DEMO_CALL_AWS_MOCK_ID,
        name=DEMO_CALL_AWS_MOCK_NAME,
        description=_DEMO_CALL_AWS_MOCK_DESCRIPTION,
        mcp_server_id=DEMO_MCP_SERVER_ID,
        tool_name=_DEMO_CALL_AWS_TOOL,
        response={"kind": "structured", "value": _DEMO_CALL_AWS_RESULT},
    ),
    _DemoToolMockSpec(
        id=DEMO_RUN_SCRIPT_MOCK_ID,
        name=DEMO_RUN_SCRIPT_MOCK_NAME,
        description=_DEMO_RUN_SCRIPT_MOCK_DESCRIPTION,
        mcp_server_id=DEMO_MCP_SERVER_ID,
        tool_name=_DEMO_RUN_SCRIPT_TOOL,
        response={"kind": "structured", "value": _DEMO_RUN_SCRIPT_RESULT},
    ),
    _DemoToolMockSpec(
        id=DEMO_PATCH_WORKLOAD_MOCK_ID,
        name=DEMO_PATCH_WORKLOAD_MOCK_NAME,
        description=_DEMO_PATCH_WORKLOAD_MOCK_DESCRIPTION,
        mcp_server_id=DEMO_GKE_MCP_SERVER_ID,
        tool_name=_DEMO_PATCH_WORKLOAD_TOOL,
        response={"kind": "structured", "value": _DEMO_PATCH_WORKLOAD_RESULT},
    ),
    _DemoToolMockSpec(
        id=DEMO_DELETE_POD_MOCK_ID,
        name=DEMO_DELETE_POD_MOCK_NAME,
        description=_DEMO_DELETE_POD_MOCK_DESCRIPTION,
        mcp_server_id=DEMO_GKE_MCP_SERVER_ID,
        tool_name=_DEMO_DELETE_POD_TOOL,
        response={"kind": "structured", "value": _DEMO_DELETE_POD_RESULT},
    ),
    _DemoToolMockSpec(
        id=DEMO_SECRET_CREATE_MOCK_ID,
        name=DEMO_SECRET_CREATE_MOCK_NAME,
        description=_DEMO_SECRET_CREATE_MOCK_DESCRIPTION,
        mcp_server_id=DEMO_AZURE_MCP_SERVER_ID,
        tool_name=_DEMO_SECRET_CREATE_TOOL,
        response={"kind": "structured", "value": _DEMO_SECRET_CREATE_RESULT},
    ),
    _DemoToolMockSpec(
        id=DEMO_SECRET_LIST_MOCK_ID,
        name=DEMO_SECRET_LIST_MOCK_NAME,
        description=_DEMO_SECRET_LIST_MOCK_DESCRIPTION,
        mcp_server_id=DEMO_AZURE_MCP_SERVER_ID,
        tool_name=_DEMO_SECRET_LIST_TOOL,
        response={"kind": "structured", "value": _DEMO_SECRET_LIST_RESULT},
    ),
    _DemoToolMockSpec(
        id=DEMO_REQUEST_APPROVAL_MOCK_ID,
        name=DEMO_REQUEST_APPROVAL_MOCK_NAME,
        description=_DEMO_REQUEST_APPROVAL_MOCK_DESCRIPTION,
        mcp_server_id=None,
        tool_name=REQUEST_APPROVAL_TOOL,
        response={"kind": "structured", "value": {"status": "approved"}},
    ),
)


async def load_demo_data(session: AsyncSession, tenant_id: str) -> list[str]:
    """Create every missing demo record in one tenant.

    Loading again is harmless: whatever already exists is left alone (bar the
    few fields this module reconciles) and whatever is missing is created. The
    run history counts as one record here: it is generated only when the
    tenant has none, so loading again does not move it; clear and load to
    regenerate it ending now. Serialized per tenant, so two admins pressing
    **Load** together cannot write the history twice.

    Args:
        session: Database session used to read and insert records.
        tenant_id: Id of the tenant to load the dataset into.

    Returns:
        The ids of the demo AgentSkills this call freshly registered, whose
        repositories have not been cloned yet and whose sync the caller should
        schedule. Empty when every demo skill already existed or none could be
        registered.
    """
    t = await _demo_tenant(session, tenant_id)
    async with advisory_lock(demo_data_key(tenant_id), wait_seconds=60):
        if t.legacy_ids:
            await _retire_old_demo_mcp_servers(session, t)
        await _seed_demo_users(session, t)
        await _seed_demo_groups(session, t)
        await _seed_demo_secrets(session, t)
        await _seed_demo_mcp_server(session, t)
        await _seed_demo_gke_mcp_server(session, t)
        await _seed_demo_cost_estimator_mcp_server(session, t)
        await _seed_demo_k8s_toolkit_mcp_server(session, t)
        await _seed_demo_azure_mcp_server(session, t)
        await _seed_demo_secret_generator_mcp_server(session, t)
        await _seed_demo_tool_mocks(session, t)
        await _seed_demo_knowledge_base(session, t)
        new_skill_ids = [
            skill_id
            for skill_id in (
                await _seed_demo_agent_skill(session, t),
                await _seed_demo_gke_agent_skill(session, t),
                await _seed_demo_azure_agent_skill(session, t),
            )
            if skill_id is not None
        ]
        await _seed_demo_tags(session, t)
        await _seed_demo_workflows(session, t)
        await _seed_demo_document_workflow(session, t)
        await _seed_demo_run_history(session, t)
    return new_skill_ids


async def clear_demo_data(session: AsyncSession, tenant_id: str) -> int:
    """Delete every demo record still present in one tenant.

    Deletion follows the direction of the foreign keys — the generated run
    history first, then :data:`_REMOVAL_ORDER` (the demo workflows, tool
    mocks, agent skills, MCP servers, secrets, the knowledge base with its
    source and workflow links, tags, user groups), then users — so a record is
    never orphaned by the removal of something it points at. A record that
    other data has come to depend on (a Workflow built on a demo skill, a task
    tool binding on one of the demo MCP servers) cannot be deleted; it is kept
    and counted rather than failing the whole clear.

    Deleting a tag has no such protection — the join tables cascade rather
    than restrict, by design (see the module docstring of ``models.tag``) —
    so it also detaches the tag from any of an operator's own records that
    happen to carry it, the same as deleting it by hand in the admin UI would.

    Groups go before their members: the membership rows cascade away with the
    group, so the users are then free of them and the roles they granted are
    gone from the accounts' effective roles immediately. Nothing has to be
    recomputed, since inherited roles are never stored on the user. A demo
    user who has created records is soft-deleted rather than removed, so
    their name still resolves on those records; that does not count as kept.

    Args:
        session: Database session used to read and delete records.
        tenant_id: Id of the tenant to clear the dataset from.

    Returns:
        How many demo records were kept because other records reference them.
    """
    t = await _demo_tenant(session, tenant_id)
    kept = 0
    async with advisory_lock(demo_data_key(tenant_id), wait_seconds=60):
        # The generated runs go first: a run restricts the deletion of its
        # initiator, and of the workflow it ran.
        await _delete_demo_run_history(session, t)
        if t.legacy_ids:
            await _retire_old_demo_mcp_servers(session, t)
        for model, base_id, label in _REMOVAL_ORDER:
            kept += await _delete_demo_row(session, t, model, base_id, label=label)
        for spec in _DEMO_USERS:
            await _delete_demo_user(session, t.row_id(spec.id))
    return kept


async def has_demo_data(session: AsyncSession, tenant_id: str) -> bool:
    """Report whether any demo record is present in one tenant.

    Users are not looked at: a demo user left soft-deleted by a clear is
    still a row, but no longer part of the dataset.

    Args:
        session: Database session used to read the records.
        tenant_id: Id of the tenant to look in.

    Returns:
        ``True`` when at least one record of :data:`_REMOVAL_ORDER` exists.
    """
    t = await _demo_tenant(session, tenant_id)
    for model, base_id, _ in _REMOVAL_ORDER:
        if await session.get(model, t.row_id(base_id)) is not None:
            return True
    return False


async def _demo_tenant(session: AsyncSession, tenant_id: str) -> _DemoTenant:
    """Describe ``tenant_id`` for a load or clear.

    Args:
        session: Database session used to read the tenant.
        tenant_id: Id of the tenant.

    Returns:
        The tenant, flagged as using the legacy ids when it is ``Default``.
    """
    tenant = await session.get(Tenant, tenant_id)
    return _DemoTenant(
        id=tenant_id,
        legacy_ids=tenant is not None and tenant.name == DEFAULT_TENANT_NAME,
    )


async def _retire_old_demo_mcp_servers(session: AsyncSession, t: _DemoTenant) -> None:
    """Remove demo MCP servers still stored under a retired id.

    Only ever relevant to the ``Default`` tenant, the one tenant the dataset
    was seeded into while those ids were in use. A demo tool mock pointing at
    one goes first -- it restricts the server's deletion, and loading
    registers it again against the server's new id. A retired server that
    something else has come to reference (a workflow's tool binding) is kept
    and logged like any referenced demo row; its new namesake is then skipped
    as a name collision until it is removed.

    Args:
        session: Database session used to read and delete the rows.
        t: The tenant, whose ids are the legacy ones.
    """
    for old_id in _RETIRED_DEMO_MCP_SERVER_IDS:
        if await session.get(MCPServer, old_id) is None:
            continue
        for mock_spec in _DEMO_TOOL_MOCKS:
            mock = await session.get(MCPToolMock, t.row_id(mock_spec.id))
            if mock is not None and mock.mcp_server_id == old_id:
                await _delete_demo_row(
                    session,
                    t,
                    MCPToolMock,
                    mock_spec.id,
                    label=f"tool mock {mock_spec.name!r}",
                )
        await _delete_demo_row(
            session, t, MCPServer, old_id, label=f"MCP server under retired id {old_id}"
        )


async def _insert(session: AsyncSession, row: SQLModel, *, label: str) -> bool:
    """Insert one demo row, skipping it when it collides with existing data.

    The demo names (``demo-approver-1``, ``AWS MCP Server``, ...) are not reserved,
    so an operator may already have a record of their own under one of them.
    The per-tenant unique constraint catches that; the collision is reported
    and the remaining demo records are still registered, rather than the
    ``IntegrityError`` failing the whole load.

    Args:
        session: Database session used to insert the row.
        row: The fully populated table model to persist.
        label: Human-readable description of the row used in the log message.

    Returns:
        ``True`` when the row was inserted, ``False`` when it was skipped.
    """
    session.add(row)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        logger.warning(
            "Skipped registering the demo %s: it conflicts with an existing "
            "record (most likely one of the same name).",
            label,
        )
        return False
    return True


async def _delete_demo_row(
    session: AsyncSession,
    t: _DemoTenant,
    model: type[_RowT],
    base_id: str,
    *,
    label: str,
) -> bool:
    """Delete one demo row by id, tolerating both absence and references.

    Args:
        session: Database session used to read and delete the row.
        t: The tenant the row belongs to.
        model: Table model class the row belongs to.
        base_id: Base id of the demo row (see :class:`_DemoTenant`).
        label: Human-readable description of the row used in the log message.

    Returns:
        ``True`` when the row is still there because other records reference
        it, ``False`` when it is gone (or never existed).
    """
    row = await session.get(model, t.row_id(base_id))
    if row is None:
        return False
    try:
        await session.delete(row)
        await session.commit()
    except IntegrityError:
        await session.rollback()
        logger.warning(
            "Could not remove the demo %s from tenant %s: other records still "
            "reference it. Delete those first, then clear again, or remove it "
            "in the admin UI.",
            label,
            t.id,
        )
        return True
    return False


async def _seed_demo_users(session: AsyncSession, t: _DemoTenant) -> None:
    """Create the demo accounts, reviving them if soft-deleted.

    Each new account gets its own random password that is never shown or
    stored anywhere else, so nobody can sign in as it: an ``admin`` uses the
    account through impersonation, or sets a password on the Users page.

    A previous clear may have left an account *soft*-deleted rather than
    gone (see :meth:`repositories.user.SqlUserRepository.delete`), because it
    was still referenced through ``created_by`` / ``updated_by``. Loading the
    demo data again revives such an account instead of leaving it disabled.

    Args:
        session: Database session used to read, insert, and update users.
        t: The tenant the accounts belong to.
    """
    for spec in _DEMO_USERS:
        existing = await session.get(User, t.row_id(spec.id))
        if existing is not None:
            await _revive_demo_user(session, existing, spec)
            continue
        await _insert(
            session,
            User(
                id=t.row_id(spec.id),
                username=spec.username,
                first_name=spec.first_name,
                last_name=spec.last_name,
                password=hash_password(secrets.token_urlsafe(32)),
                email=f"{spec.username}@example.com",
                enabled=True,
                email_verified=False,
                # No direct roles: every demo account inherits its role from
                # the matching group seeded by _seed_demo_groups.
                roles=[],
                tenant_id=t.id,
                created_by=SYSTEM_USER_ID,
                updated_by=SYSTEM_USER_ID,
            ),
            label=f"user '{spec.username}'",
        )


async def _revive_demo_user(
    session: AsyncSession, user: User, spec: _DemoUserSpec
) -> None:
    """Normalize an existing demo user back to this module's declared shape.

    Clears a soft delete, re-enables the account, and — for a database seeded
    by an older version of this module, which granted each demo account its
    role directly — strips the direct roles so the account gets them from its
    group instead. Without that last step, a database upgraded with the demo
    data in place would have the role granted twice over, and removing a user
    from their demo group would visibly fail to revoke anything.

    Also brings the account's identity fields back in line with ``spec``: a
    row seeded under an older version of this module may still carry a
    previous generation's username (e.g. ``demo-developer`` before this
    module split it into a per-provider ``demo-aws-developer`` /
    ``demo-gcp-developer`` pair), which would otherwise never be corrected by
    a later load.

    Args:
        session: Database session used to update the user.
        user: The existing demo user row.
        spec: This account's current declared identity.
    """
    if (
        user.deleted_at is None
        and user.enabled
        and not user.roles
        and user.username == spec.username
        and user.first_name == spec.first_name
        and user.last_name == spec.last_name
    ):
        return
    previous_username = user.username
    user.deleted_at = None
    user.enabled = True
    user.roles = []
    user.username = spec.username
    user.first_name = spec.first_name
    user.last_name = spec.last_name
    user.updated_by = SYSTEM_USER_ID
    session.add(user)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        logger.warning(
            "Could not rename demo user %r to %r: the new username conflicts "
            "with an existing record.",
            previous_username,
            spec.username,
        )


async def _delete_demo_user(session: AsyncSession, user_id: str) -> None:
    """Delete one demo user, falling back to a soft delete when referenced.

    Goes through :class:`repositories.user.SqlUserRepository` rather than
    deleting the row here, to reuse its hard-delete-then-soft-delete fallback:
    a demo user that has signed in and created records cannot be removed
    outright, and must keep resolving as a name on those records.

    Args:
        session: Database session used to read and delete the user.
        user_id: Fixed identifier of the demo user.
    """
    if await session.get(User, user_id) is None:
        return
    await SqlUserRepository(session).delete(user_id)


async def _seed_demo_groups(session: AsyncSession, t: _DemoTenant) -> None:
    """Create the demo user groups and place each demo account in its group(s).

    Must run after :func:`_seed_demo_users`: the membership rows reference
    ``users.id``. A group whose row already exists is left alone, but its
    membership is re-asserted, so a member removed by hand in the admin UI
    comes back on the next load — matching what a load does for every other
    record.

    Nothing needs recomputing afterwards: a member's inherited roles are
    resolved from these rows on every request rather than stored on the user.

    Args:
        session: Database session used to read and insert groups and members.
        t: The tenant the groups belong to.
    """
    for spec in _DEMO_GROUPS:
        group_id = t.row_id(spec.id)
        if await session.get(UserGroup, group_id) is None:
            await _insert(
                session,
                UserGroup(
                    id=group_id,
                    tenant_id=t.id,
                    name=spec.name,
                    description=spec.description,
                    roles=[spec.role.value] if spec.role is not None else [],
                    created_by=SYSTEM_USER_ID,
                    updated_by=SYSTEM_USER_ID,
                ),
                label=f"user group '{spec.name}'",
            )
        if await session.get(UserGroup, group_id) is None:
            # The insert collided with an operator's own group of that name;
            # there is nothing to attach a membership to.
            continue
        for member_base_id in spec.member_ids:
            member_id = t.row_id(member_base_id)
            if await session.get(UserGroupMember, (group_id, member_id)) is None:
                await _insert(
                    session,
                    UserGroupMember(group_id=group_id, user_id=member_id),
                    label=f"membership of user group '{spec.name}'",
                )


async def _seed_demo_secrets(session: AsyncSession, t: _DemoTenant) -> None:
    """Create the demo AWS, Google Cloud, and Azure credential secrets.

    The AWS access key and secret key live in a single secret as two entries,
    the way a Vault KV path holds several keys; the Google Cloud credential
    JSON is a second secret with a single entry; the Azure service
    principal's tenant id, client id, and client secret are a third secret
    with three entries. In the ``Default`` tenant the values come from
    ``DEMO_AWS_ACCESS_KEY_ID`` / ``DEMO_AWS_SECRET_ACCESS_KEY`` /
    ``DEMO_GCP_CREDENTIALS_JSON`` / ``DEMO_AZURE_TENANT_ID`` /
    ``DEMO_AZURE_CLIENT_ID`` / ``DEMO_AZURE_CLIENT_SECRET`` when set, so the
    deployment's operator gets a fully working demo; every other tenant, and
    every unset variable, gets a placeholder its admin replaces on the Secrets
    page. The deployment's credentials are never handed to another tenant.
    They are stored as Fernet ciphertext under the tenant's data key, the same
    as any secret created through the API — the encryption lives in the
    service layer, which this out-of-request caller cannot use, so the cipher
    is applied directly here. Each secret is guarded by its own id check, so an
    operator's own record under one demo name never blocks seeding the other.
    The data key is unwrapped only when a secret is actually missing: a
    load that finds all three must not depend on it.

    Args:
        session: Database session used to read and insert secrets.
        t: The tenant the secrets belong to.
    """
    settings = get_settings()

    def value(configured: str | None) -> str:
        return (configured if t.legacy_ids else None) or _PLACEHOLDER_SECRET_VALUE

    missing = {
        secret_id
        for secret_id in (DEMO_AWS_SECRET_ID, DEMO_GCP_SECRET_ID, DEMO_AZURE_SECRET_ID)
        if await session.get(Secret, t.row_id(secret_id)) is None
    }
    if not missing:
        return
    cipher = await TenantCiphers(session).for_tenant(t.id)
    if DEMO_AWS_SECRET_ID in missing:
        await _insert(
            session,
            Secret(
                id=t.row_id(DEMO_AWS_SECRET_ID),
                tenant_id=t.id,
                name=DEMO_AWS_SECRET_NAME,
                description=_DEMO_AWS_SECRET_DESCRIPTION,
                type=SecretType.local,
                entries={
                    DEMO_ACCESS_KEY_ENTRY_KEY: cipher.encrypt(
                        value(settings.demo_aws_access_key_id)
                    ),
                    DEMO_SECRET_KEY_ENTRY_KEY: cipher.encrypt(
                        value(settings.demo_aws_secret_access_key)
                    ),
                },
                created_by=SYSTEM_USER_ID,
                updated_by=SYSTEM_USER_ID,
            ),
            label=f"secret '{DEMO_AWS_SECRET_NAME}'",
        )
    if DEMO_GCP_SECRET_ID in missing:
        await _insert(
            session,
            Secret(
                id=t.row_id(DEMO_GCP_SECRET_ID),
                tenant_id=t.id,
                name=DEMO_GCP_SECRET_NAME,
                description=_DEMO_GCP_SECRET_DESCRIPTION,
                type=SecretType.local,
                entries={
                    DEMO_GCP_CREDENTIALS_ENTRY_KEY: cipher.encrypt(
                        value(settings.demo_gcp_credentials_json)
                    ),
                },
                created_by=SYSTEM_USER_ID,
                updated_by=SYSTEM_USER_ID,
            ),
            label=f"secret '{DEMO_GCP_SECRET_NAME}'",
        )
    if DEMO_AZURE_SECRET_ID in missing:
        await _insert(
            session,
            Secret(
                id=t.row_id(DEMO_AZURE_SECRET_ID),
                tenant_id=t.id,
                name=DEMO_AZURE_SECRET_NAME,
                description=_DEMO_AZURE_SECRET_DESCRIPTION,
                type=SecretType.local,
                entries={
                    DEMO_AZURE_TENANT_ENTRY_KEY: cipher.encrypt(
                        value(settings.demo_azure_tenant_id)
                    ),
                    DEMO_AZURE_CLIENT_ID_ENTRY_KEY: cipher.encrypt(
                        value(settings.demo_azure_client_id)
                    ),
                    DEMO_AZURE_CLIENT_SECRET_ENTRY_KEY: cipher.encrypt(
                        value(settings.demo_azure_client_secret)
                    ),
                },
                created_by=SYSTEM_USER_ID,
                updated_by=SYSTEM_USER_ID,
            ),
            label=f"secret '{DEMO_AZURE_SECRET_NAME}'",
        )


async def _seed_demo_mcp_server(session: AsyncSession, t: _DemoTenant) -> None:
    """Create the demo AWS MCP server.

    The AWS MCP Server is a managed remote endpoint rather than something to
    self-host, so the row is registered as a ``stdio`` server launching the
    ``mcp-proxy-for-aws`` bridge with ``uvx``, which the backend image already
    provides. The proxy signs every request to :data:`_DEMO_MCP_ENDPOINT` with
    SigV4 using the AWS credentials it finds in its environment; those are
    ``${secret:NAME/KEY}`` placeholders resolved at connection time by
    :class:`infrastructure.secret_resolver.SecretResolver`, so the plaintext
    never lands in the ``mcp_servers`` row.

    :data:`_DEMO_AWS_REGION` is carried in this row's own ``env`` (as
    ``AWS_REGION``) and referenced from ``args`` via ``${env:AWS_REGION}`` —
    the remote server reads that metadata value to pick the region its tools
    act on — kept apart from ``--region``, which only governs the signature
    and is not configurable through ``env``.

    Args:
        session: Database session used to read and insert the server.
        t: The tenant the server belongs to.
    """
    if await session.get(MCPServer, t.row_id(DEMO_MCP_SERVER_ID)) is not None:
        return
    await _insert(
        session,
        MCPServer(
            id=t.row_id(DEMO_MCP_SERVER_ID),
            tenant_id=t.id,
            name=DEMO_MCP_SERVER_NAME,
            description=_DEMO_MCP_SERVER_DESCRIPTION,
            transport=McpTransport.stdio,
            command=McpCommand.uvx,
            args=[
                _DEMO_MCP_PROXY_PACKAGE,
                _DEMO_MCP_ENDPOINT,
                "--region",
                _DEMO_MCP_ENDPOINT_REGION,
                "--metadata",
                "AWS_REGION=${env:AWS_REGION}",
            ],
            headers={},
            env={
                "AWS_ACCESS_KEY_ID": (
                    f"${{secret:{DEMO_AWS_SECRET_NAME}/{DEMO_ACCESS_KEY_ENTRY_KEY}}}"
                ),
                "AWS_SECRET_ACCESS_KEY": (
                    f"${{secret:{DEMO_AWS_SECRET_NAME}/{DEMO_SECRET_KEY_ENTRY_KEY}}}"
                ),
                "AWS_REGION": _DEMO_AWS_REGION,
            },
            created_by=SYSTEM_USER_ID,
            updated_by=SYSTEM_USER_ID,
        ),
        label=f"MCP server '{DEMO_MCP_SERVER_NAME}'",
    )


async def _seed_demo_gke_mcp_server(session: AsyncSession, t: _DemoTenant) -> None:
    """Create the demo GKE MCP server.

    Google runs the GKE MCP server as a managed remote endpoint, so the row is
    registered as a ``streamable_http`` server pointed straight at
    :data:`_DEMO_GKE_MCP_ENDPOINT` -- the full endpoint, not the read-only or
    delete-only variants Google also publishes. Google Cloud MCP servers do
    not accept API keys, so it authenticates with an OAuth 2.0 access token
    sent as the :data:`_DEMO_GCP_AUTH_HEADER` bearer header; the value is a
    ``${gcp-token:NAME/KEY}`` placeholder that
    :mod:`infrastructure.google_token` turns into a fresh token at connection
    time from the credential JSON in the demo secret, so neither the
    credential nor a token ever lands in the ``mcp_servers`` row. Like the AWS
    demo server, its tools can mutate real infrastructure --
    rolling-restarting a workload or deleting a Pod, in particular.

    Args:
        session: Database session used to read and insert the server.
        t: The tenant the server belongs to.
    """
    if await session.get(MCPServer, t.row_id(DEMO_GKE_MCP_SERVER_ID)) is not None:
        return
    await _insert(
        session,
        MCPServer(
            id=t.row_id(DEMO_GKE_MCP_SERVER_ID),
            tenant_id=t.id,
            name=DEMO_GKE_MCP_SERVER_NAME,
            description=_DEMO_GKE_MCP_SERVER_DESCRIPTION,
            transport=McpTransport.streamable_http,
            url=_DEMO_GKE_MCP_ENDPOINT,
            headers={
                _DEMO_GCP_AUTH_HEADER: (
                    "Bearer "
                    f"${{gcp-token:{DEMO_GCP_SECRET_NAME}/{DEMO_GCP_CREDENTIALS_ENTRY_KEY}}}"
                ),
            },
            created_by=SYSTEM_USER_ID,
            updated_by=SYSTEM_USER_ID,
        ),
        label=f"MCP server '{DEMO_GKE_MCP_SERVER_NAME}'",
    )


async def _seed_demo_cost_estimator_mcp_server(
    session: AsyncSession, t: _DemoTenant
) -> None:
    """Create the demo EC2 Cost Estimator, a Python script MCP server.

    Its tools price EC2 instance types through the AWS Price List Query API
    with ``boto3``, installed from the row's ``packages``. The credentials
    are the same ``${secret:NAME/KEY}`` placeholders as the AWS MCP server's
    (see :func:`_seed_demo_mcp_server`), and ``AWS_REGION`` carries
    ``DEMO_AWS_REGION`` so boto3 has a default region; the tools themselves
    take the region to price as an argument. Nothing it does mutates AWS, so
    it has no tool mocks.

    Args:
        session: Database session used to read and insert the server.
        t: The tenant the server belongs to.
    """
    if (
        await session.get(MCPServer, t.row_id(DEMO_COST_ESTIMATOR_MCP_SERVER_ID))
        is not None
    ):
        return
    await _insert(
        session,
        MCPServer(
            id=t.row_id(DEMO_COST_ESTIMATOR_MCP_SERVER_ID),
            tenant_id=t.id,
            name=DEMO_COST_ESTIMATOR_MCP_SERVER_NAME,
            description=_DEMO_COST_ESTIMATOR_DESCRIPTION,
            transport=McpTransport.script,
            language=ScriptLanguage.python,
            source=_DEMO_COST_ESTIMATOR_SOURCE,
            packages=list(_DEMO_COST_ESTIMATOR_PACKAGES),
            headers={},
            env={
                "AWS_ACCESS_KEY_ID": (
                    f"${{secret:{DEMO_AWS_SECRET_NAME}/{DEMO_ACCESS_KEY_ENTRY_KEY}}}"
                ),
                "AWS_SECRET_ACCESS_KEY": (
                    f"${{secret:{DEMO_AWS_SECRET_NAME}/{DEMO_SECRET_KEY_ENTRY_KEY}}}"
                ),
                "AWS_REGION": _DEMO_AWS_REGION,
            },
            created_by=SYSTEM_USER_ID,
            updated_by=SYSTEM_USER_ID,
        ),
        label=f"MCP server '{DEMO_COST_ESTIMATOR_MCP_SERVER_NAME}'",
    )


async def _seed_demo_k8s_toolkit_mcp_server(
    session: AsyncSession, t: _DemoTenant
) -> None:
    """Create the demo Kubernetes Manifest Toolkit, a JavaScript script MCP server.

    Its tools parse manifests with ``js-yaml``, installed from the row's
    ``packages``, and build rolling-restart patches. It needs no credentials
    and never reaches a cluster, so it has no tool mocks.

    Args:
        session: Database session used to read and insert the server.
        t: The tenant the server belongs to.
    """
    if (
        await session.get(MCPServer, t.row_id(DEMO_K8S_TOOLKIT_MCP_SERVER_ID))
        is not None
    ):
        return
    await _insert(
        session,
        MCPServer(
            id=t.row_id(DEMO_K8S_TOOLKIT_MCP_SERVER_ID),
            tenant_id=t.id,
            name=DEMO_K8S_TOOLKIT_MCP_SERVER_NAME,
            description=_DEMO_K8S_TOOLKIT_DESCRIPTION,
            transport=McpTransport.script,
            language=ScriptLanguage.javascript,
            source=_DEMO_K8S_TOOLKIT_SOURCE,
            packages=list(_DEMO_K8S_TOOLKIT_PACKAGES),
            headers={},
            created_by=SYSTEM_USER_ID,
            updated_by=SYSTEM_USER_ID,
        ),
        label=f"MCP server '{DEMO_K8S_TOOLKIT_MCP_SERVER_NAME}'",
    )


async def _seed_demo_azure_mcp_server(session: AsyncSession, t: _DemoTenant) -> None:
    """Create the demo Azure MCP server.

    Microsoft ships the Azure MCP Server as an npm package, so the row is a
    ``stdio`` server launched with ``npx`` (see :data:`_DEMO_AZURE_MCP_ARGS`
    for the flags). It authenticates
    as a service principal: the three ``env`` entries are
    ``${secret:NAME/KEY}`` placeholders resolved at connection time, under the
    variable names the Azure SDK's ``EnvironmentCredential`` reads, so the
    plaintext never lands in the ``mcp_servers`` row. Its Key Vault tools can
    write secrets, keys, and certificates, not only read them.

    An existing row still launched with :data:`_RETIRED_AZURE_MCP_FLAG` has it
    removed -- the same way :func:`_ensure_demo_tag` brings an older tag's
    flag in line -- so loading again starts asking for
    consent without a manual edit.

    Args:
        session: Database session used to read and insert the server.
        t: The tenant the server belongs to.
    """
    existing = await session.get(MCPServer, t.row_id(DEMO_AZURE_MCP_SERVER_ID))
    if existing is not None:
        if _RETIRED_AZURE_MCP_FLAG in existing.args:
            existing.args = [
                arg for arg in existing.args if arg != _RETIRED_AZURE_MCP_FLAG
            ]
            existing.description = _DEMO_AZURE_MCP_SERVER_DESCRIPTION
            existing.updated_by = SYSTEM_USER_ID
            session.add(existing)
            await session.commit()
        return
    await _insert(
        session,
        MCPServer(
            id=t.row_id(DEMO_AZURE_MCP_SERVER_ID),
            tenant_id=t.id,
            name=DEMO_AZURE_MCP_SERVER_NAME,
            description=_DEMO_AZURE_MCP_SERVER_DESCRIPTION,
            transport=McpTransport.stdio,
            command=McpCommand.npx,
            args=["-y", _DEMO_AZURE_MCP_PACKAGE, *_DEMO_AZURE_MCP_ARGS],
            headers={},
            env={
                key: f"${{secret:{DEMO_AZURE_SECRET_NAME}/{key}}}"
                for key in (
                    DEMO_AZURE_TENANT_ENTRY_KEY,
                    DEMO_AZURE_CLIENT_ID_ENTRY_KEY,
                    DEMO_AZURE_CLIENT_SECRET_ENTRY_KEY,
                )
            }
            | {"AZURE_TOKEN_CREDENTIALS": _DEMO_AZURE_TOKEN_CREDENTIALS},
            created_by=SYSTEM_USER_ID,
            updated_by=SYSTEM_USER_ID,
        ),
        label=f"MCP server '{DEMO_AZURE_MCP_SERVER_NAME}'",
    )


async def _seed_demo_secret_generator_mcp_server(
    session: AsyncSession, t: _DemoTenant
) -> None:
    """Create the demo Secret Value Generator, a JavaScript script MCP server.

    Its one tool draws a random value with the built-in ``node:crypto``, so
    the row declares no packages. It needs no credentials and never reaches
    Azure, so it has no tool mocks.

    Args:
        session: Database session used to read and insert the server.
        t: The tenant the server belongs to.
    """
    if (
        await session.get(MCPServer, t.row_id(DEMO_SECRET_GENERATOR_MCP_SERVER_ID))
        is not None
    ):
        return
    await _insert(
        session,
        MCPServer(
            id=t.row_id(DEMO_SECRET_GENERATOR_MCP_SERVER_ID),
            tenant_id=t.id,
            name=DEMO_SECRET_GENERATOR_MCP_SERVER_NAME,
            description=_DEMO_SECRET_GENERATOR_DESCRIPTION,
            transport=McpTransport.script,
            language=ScriptLanguage.javascript,
            source=_DEMO_SECRET_GENERATOR_SOURCE,
            packages=[],
            headers={},
            created_by=SYSTEM_USER_ID,
            updated_by=SYSTEM_USER_ID,
        ),
        label=f"MCP server '{DEMO_SECRET_GENERATOR_MCP_SERVER_NAME}'",
    )


async def _seed_demo_tool_mocks(session: AsyncSession, t: _DemoTenant) -> None:
    """Create the demo tool mocks that let a draft run play through unattended.

    Seven stubs, all in the tenant the dataset is loaded into: ``call_aws`` and
    ``run_script`` on the demo AWS MCP server, each returning a successful EC2
    launch, ``patch_k8s_resource`` and ``delete_k8s_resource`` on the demo GKE
    MCP server, returning a successful rolling restart and a successful pod
    deletion respectively, ``keyvault_secret_get`` and
    ``keyvault_secret_create`` on the demo Azure MCP server, returning a list
    of a vault's secrets and a new secret version respectively, and the
    built-in
    :data:`~models.mcp_tool_mock.REQUEST_APPROVAL_TOOL`, returning ``approved``.
    Selected in a draft run's Run dialog, they let any of the three sample
    workflows run end to end without reaching AWS, a real GKE cluster, a real
    Key Vault, or waiting on an approver.

    Must run after :func:`_seed_demo_mcp_server`,
    :func:`_seed_demo_gke_mcp_server`, and :func:`_seed_demo_azure_mcp_server`:
    the first six mocks reference ``mcp_servers.id``. Each mock defines a
    single response, so it behaves as a constant however many times the run
    calls the tool. ``responses`` is stored
    as plain ``{"kind", "value"}`` dicts because the table column cannot carry
    the :class:`~models.mcp_tool_mock.MockResponse` type (see
    :class:`~models.mcp_tool_mock.MCPToolMock`).

    Args:
        session: Database session used to read and insert the mocks.
        t: The tenant the mocks belong to.
    """
    for spec in _DEMO_TOOL_MOCKS:
        if await session.get(MCPToolMock, t.row_id(spec.id)) is not None:
            continue
        await _insert(
            session,
            MCPToolMock(
                id=t.row_id(spec.id),
                tenant_id=t.id,
                name=spec.name,
                description=spec.description,
                mcp_server_id=spec.mcp_server_id and t.row_id(spec.mcp_server_id),
                tool_name=spec.tool_name,
                responses=[spec.response],
                created_by=SYSTEM_USER_ID,
                updated_by=SYSTEM_USER_ID,
            ),
            label=f"tool mock {spec.name!r}",
        )


async def _seed_demo_agent_skill(session: AsyncSession, t: _DemoTenant) -> str | None:
    """Create the demo agent skill pointing at the ``aws-ec2-launch`` sample.

    The repository is public, so no ``repo_auth_password`` is needed. The row is
    left ``pending``: cloning is the caller's job, since it is a network
    operation that must not hold up the load.

    Args:
        session: Database session used to read and insert the skill.
        t: The tenant the skill belongs to.

    Returns:
        The skill's id when this call created it, else ``None``.
    """
    if await session.get(AgentSkill, t.row_id(DEMO_AGENT_SKILL_ID)) is not None:
        return None
    created = await _insert(
        session,
        AgentSkill(
            id=t.row_id(DEMO_AGENT_SKILL_ID),
            tenant_id=t.id,
            name=DEMO_AGENT_SKILL_NAME,
            repo_url=_DEMO_SKILL_REPO_URL,
            repo_path=_DEMO_AWS_SKILL_REPO_PATH,
            description=(
                "Launch an AWS EC2 instance through a registered MCP tool, "
                "gated by a manager's explicit approval."
            ),
            created_by=SYSTEM_USER_ID,
            updated_by=SYSTEM_USER_ID,
        ),
        label=f"agent skill '{DEMO_AGENT_SKILL_NAME}'",
    )
    return t.row_id(DEMO_AGENT_SKILL_ID) if created else None


async def _seed_demo_gke_agent_skill(
    session: AsyncSession, t: _DemoTenant
) -> str | None:
    """Create the demo agent skill pointing at the ``gke-pod-restart`` sample.

    A second sample skill, this one restarting workloads on a GKE cluster: by
    default it rolling-restarts a Deployment or StatefulSet through the GKE
    MCP server, falling back to deleting a single named pod when that is what
    the user wants gone, gated by a manager's explicit approval of the exact
    target. Registered exactly like :func:`_seed_demo_agent_skill` -- built as
    a table model directly, left ``pending`` for the caller to clone.

    Args:
        session: Database session used to read and insert the skill.
        t: The tenant the skill belongs to.

    Returns:
        The skill's id when this call created it, else ``None``.
    """
    if await session.get(AgentSkill, t.row_id(DEMO_GKE_SKILL_ID)) is not None:
        return None
    created = await _insert(
        session,
        AgentSkill(
            id=t.row_id(DEMO_GKE_SKILL_ID),
            tenant_id=t.id,
            name=DEMO_GKE_SKILL_NAME,
            repo_url=_DEMO_SKILL_REPO_URL,
            repo_path=_DEMO_GKE_SKILL_REPO_PATH,
            description=(
                "Rolling-restart a Deployment or StatefulSet on a GKE "
                "cluster through the GKE MCP server -- or, when only one "
                "pod should go, delete that pod -- gated by a manager's "
                "explicit approval of the exact target."
            ),
            created_by=SYSTEM_USER_ID,
            updated_by=SYSTEM_USER_ID,
        ),
        label=f"agent skill '{DEMO_GKE_SKILL_NAME}'",
    )
    return t.row_id(DEMO_GKE_SKILL_ID) if created else None


async def _seed_demo_azure_agent_skill(
    session: AsyncSession, t: _DemoTenant
) -> str | None:
    """Create the demo agent skill pointing at the ``azure-keyvault-secret-rotation`` sample.

    A third sample skill: it agrees the Key Vault and the existing secret to
    rotate with the user, gets a manager's explicit approval of that exact
    target, then writes a freshly generated value as the secret's new version
    through the Azure MCP server -- never repeating the value in the chat.
    Registered exactly like :func:`_seed_demo_agent_skill` -- built as a table
    model directly, left ``pending`` for the caller to clone.

    Args:
        session: Database session used to read and insert the skill.
        t: The tenant the skill belongs to.

    Returns:
        The skill's id when this call created it, else ``None``.
    """
    if await session.get(AgentSkill, t.row_id(DEMO_AZURE_SKILL_ID)) is not None:
        return None
    created = await _insert(
        session,
        AgentSkill(
            id=t.row_id(DEMO_AZURE_SKILL_ID),
            tenant_id=t.id,
            name=DEMO_AZURE_SKILL_NAME,
            repo_url=_DEMO_SKILL_REPO_URL,
            repo_path=_DEMO_AZURE_SKILL_REPO_PATH,
            description=(
                "Rotate an Azure Key Vault secret to a freshly generated value "
                "through the Azure MCP server, gated by a manager's explicit "
                "approval of the exact vault and secret."
            ),
            created_by=SYSTEM_USER_ID,
            updated_by=SYSTEM_USER_ID,
        ),
        label=f"agent skill '{DEMO_AZURE_SKILL_NAME}'",
    )
    return t.row_id(DEMO_AZURE_SKILL_ID) if created else None


async def _seed_demo_knowledge_base(session: AsyncSession, t: _DemoTenant) -> None:
    """Create the demo ``AWS EC2 Pricing`` knowledge base and its one source.

    The source is the EC2 price sheet PDF shipped with this module, stored as
    an uploaded document in the ``unread`` state: no ingest job is started,
    so the wiki stays empty until someone presses **Read** on it -- the
    walkthrough has the AWS developer do that, which is how it shows a
    document turning into knowledge base pages. Each row is checked on its
    own, so a source deleted in the admin UI is registered again on the next
    load while a knowledge base renamed there is left alone.

    Args:
        session: Database session used to read and insert the rows.
        t: The tenant the rows belong to.
    """
    if await session.get(KnowledgeBase, t.row_id(DEMO_PRICING_KB_ID)) is None and not (
        await _insert(
            session,
            KnowledgeBase(
                id=t.row_id(DEMO_PRICING_KB_ID),
                tenant_id=t.id,
                name=DEMO_PRICING_KB_NAME,
                description=_DEMO_PRICING_KB_DESCRIPTION,
                created_by=SYSTEM_USER_ID,
                updated_by=SYSTEM_USER_ID,
            ),
            label=f"knowledge base '{DEMO_PRICING_KB_NAME}'",
        )
    ):
        return
    if await session.get(KnowledgeSource, t.row_id(DEMO_PRICING_SOURCE_ID)) is not None:
        return
    data = _DEMO_PRICING_FILE.read_bytes()
    await _insert(
        session,
        KnowledgeSource(
            id=t.row_id(DEMO_PRICING_SOURCE_ID),
            tenant_id=t.id,
            knowledge_base_id=t.row_id(DEMO_PRICING_KB_ID),
            kind=KnowledgeSourceKind.file,
            file_name=DEMO_PRICING_FILE_NAME,
            content_type="application/pdf",
            size_bytes=len(data),
            data=data,
            status=KnowledgeSourceStatus.unread,
            created_by=SYSTEM_USER_ID,
            updated_by=SYSTEM_USER_ID,
        ),
        label=f"knowledge source '{DEMO_PRICING_FILE_NAME}'",
    )


async def _seed_demo_tags(session: AsyncSession, t: _DemoTenant) -> None:
    """Create the demo tags and attach them across six of the seven taggable kinds.

    ``AWS`` lands on the AWS secret, AWS MCP server, EC2 Cost Estimator, the
    EC2-launch agent skill, the ``AWS EC2 Pricing`` knowledge base, and the
    ``call_aws`` and ``run_script`` tool mocks;
    ``GCP`` lands on the Google Cloud secret, the GKE MCP server, the
    Kubernetes Manifest Toolkit, the pod-restart agent skill, and the
    ``patch_k8s_resource`` and ``delete_k8s_resource`` tool mocks; ``Azure``
    lands on the Azure secret, the Azure MCP server, the Secret Value
    Generator, the secret-rotation agent skill, and the
    ``keyvault_secret_get`` and ``keyvault_secret_create`` tool mocks; ``Approval Required`` lands on all
    three agent skills. ``AWS``, ``GCP``, and ``Azure`` are also each
    attached to their matching user group (``Demo AWS Group`` /
    ``Demo GCP Group`` / ``Demo Azure Group``) as access-control tags, which
    is what gates the records above to that group's members. All three are
    additionally attached to ``Demo Approvers`` directly, so either demo
    approver is an eligible destination for a request_approval call whose
    session carries any of them, regardless of which of the three demo skills
    the workflow came from.

    Must run after :func:`_seed_demo_secrets`, :func:`_seed_demo_mcp_server`,
    :func:`_seed_demo_gke_mcp_server`, :func:`_seed_demo_azure_mcp_server`,
    :func:`_seed_demo_secret_generator_mcp_server`,
    :func:`_seed_demo_agent_skill`, :func:`_seed_demo_gke_agent_skill`,
    :func:`_seed_demo_azure_agent_skill`, :func:`_seed_demo_tool_mocks`,
    :func:`_seed_demo_knowledge_base`, and :func:`_seed_demo_groups`: attaching a tag looks up the record it attaches
    to, including the two user groups. The demo Workflow does not exist — see
    the module docstring — so no tag is attached to one; an operator is free
    to attach one once they build a workflow from these records themselves.

    Args:
        session: Database session used to read and insert tags and their
            attachments.
        t: The tenant the tags belong to.
    """
    if await _ensure_demo_tag(
        session,
        t,
        DEMO_AWS_TAG_ID,
        DEMO_AWS_TAG_NAME,
        TagColor.cyan,
        _DEMO_AWS_TAG_DESCRIPTION,
        access_control=True,
    ):
        await _link_tag(
            session,
            t,
            SecretTag,
            resource_model=Secret,
            resource_id=DEMO_AWS_SECRET_ID,
            tag_id=DEMO_AWS_TAG_ID,
            label=f"tag '{DEMO_AWS_TAG_NAME}' on secret '{DEMO_AWS_SECRET_NAME}'",
        )
        await _link_tag(
            session,
            t,
            McpServerTag,
            resource_model=MCPServer,
            resource_id=DEMO_MCP_SERVER_ID,
            tag_id=DEMO_AWS_TAG_ID,
            label=f"tag '{DEMO_AWS_TAG_NAME}' on MCP server '{DEMO_MCP_SERVER_NAME}'",
        )
        await _link_tag(
            session,
            t,
            McpServerTag,
            resource_model=MCPServer,
            resource_id=DEMO_COST_ESTIMATOR_MCP_SERVER_ID,
            tag_id=DEMO_AWS_TAG_ID,
            label=(
                f"tag '{DEMO_AWS_TAG_NAME}' on MCP server "
                f"'{DEMO_COST_ESTIMATOR_MCP_SERVER_NAME}'"
            ),
        )
        await _link_tag(
            session,
            t,
            AgentSkillTag,
            resource_model=AgentSkill,
            resource_id=DEMO_AGENT_SKILL_ID,
            tag_id=DEMO_AWS_TAG_ID,
            label=f"tag '{DEMO_AWS_TAG_NAME}' on agent skill '{DEMO_AGENT_SKILL_NAME}'",
        )
        await _link_tag(
            session,
            t,
            McpToolMockTag,
            resource_model=MCPToolMock,
            resource_id=DEMO_CALL_AWS_MOCK_ID,
            tag_id=DEMO_AWS_TAG_ID,
            label=f"tag '{DEMO_AWS_TAG_NAME}' on tool mock '{DEMO_CALL_AWS_MOCK_NAME}'",
        )
        await _link_tag(
            session,
            t,
            McpToolMockTag,
            resource_model=MCPToolMock,
            resource_id=DEMO_RUN_SCRIPT_MOCK_ID,
            tag_id=DEMO_AWS_TAG_ID,
            label=(
                f"tag '{DEMO_AWS_TAG_NAME}' on tool mock '{DEMO_RUN_SCRIPT_MOCK_NAME}'"
            ),
        )
        await _link_tag(
            session,
            t,
            KnowledgeBaseTag,
            resource_model=KnowledgeBase,
            resource_id=DEMO_PRICING_KB_ID,
            tag_id=DEMO_AWS_TAG_ID,
            label=(
                f"tag '{DEMO_AWS_TAG_NAME}' on knowledge base '{DEMO_PRICING_KB_NAME}'"
            ),
        )
        await _link_tag(
            session,
            t,
            UserGroupTag,
            resource_model=UserGroup,
            resource_id=DEMO_AWS_GROUP_ID,
            tag_id=DEMO_AWS_TAG_ID,
            label=f"tag '{DEMO_AWS_TAG_NAME}' on user group 'Demo AWS Group'",
        )
        await _link_tag(
            session,
            t,
            UserGroupTag,
            resource_model=UserGroup,
            resource_id=DEMO_APPROVERS_GROUP_ID,
            tag_id=DEMO_AWS_TAG_ID,
            label=f"tag '{DEMO_AWS_TAG_NAME}' on user group 'Demo Approvers'",
        )
    if await _ensure_demo_tag(
        session,
        t,
        DEMO_GCP_TAG_ID,
        DEMO_GCP_TAG_NAME,
        TagColor.indigo,
        _DEMO_GCP_TAG_DESCRIPTION,
        access_control=True,
    ):
        await _link_tag(
            session,
            t,
            SecretTag,
            resource_model=Secret,
            resource_id=DEMO_GCP_SECRET_ID,
            tag_id=DEMO_GCP_TAG_ID,
            label=f"tag '{DEMO_GCP_TAG_NAME}' on secret '{DEMO_GCP_SECRET_NAME}'",
        )
        await _link_tag(
            session,
            t,
            McpServerTag,
            resource_model=MCPServer,
            resource_id=DEMO_GKE_MCP_SERVER_ID,
            tag_id=DEMO_GCP_TAG_ID,
            label=(
                f"tag '{DEMO_GCP_TAG_NAME}' on MCP server '{DEMO_GKE_MCP_SERVER_NAME}'"
            ),
        )
        await _link_tag(
            session,
            t,
            McpServerTag,
            resource_model=MCPServer,
            resource_id=DEMO_K8S_TOOLKIT_MCP_SERVER_ID,
            tag_id=DEMO_GCP_TAG_ID,
            label=(
                f"tag '{DEMO_GCP_TAG_NAME}' on MCP server "
                f"'{DEMO_K8S_TOOLKIT_MCP_SERVER_NAME}'"
            ),
        )
        await _link_tag(
            session,
            t,
            AgentSkillTag,
            resource_model=AgentSkill,
            resource_id=DEMO_GKE_SKILL_ID,
            tag_id=DEMO_GCP_TAG_ID,
            label=(f"tag '{DEMO_GCP_TAG_NAME}' on agent skill '{DEMO_GKE_SKILL_NAME}'"),
        )
        await _link_tag(
            session,
            t,
            McpToolMockTag,
            resource_model=MCPToolMock,
            resource_id=DEMO_PATCH_WORKLOAD_MOCK_ID,
            tag_id=DEMO_GCP_TAG_ID,
            label=(
                f"tag '{DEMO_GCP_TAG_NAME}' on tool mock "
                f"'{DEMO_PATCH_WORKLOAD_MOCK_NAME}'"
            ),
        )
        await _link_tag(
            session,
            t,
            McpToolMockTag,
            resource_model=MCPToolMock,
            resource_id=DEMO_DELETE_POD_MOCK_ID,
            tag_id=DEMO_GCP_TAG_ID,
            label=(
                f"tag '{DEMO_GCP_TAG_NAME}' on tool mock '{DEMO_DELETE_POD_MOCK_NAME}'"
            ),
        )
        await _link_tag(
            session,
            t,
            UserGroupTag,
            resource_model=UserGroup,
            resource_id=DEMO_GCP_GROUP_ID,
            tag_id=DEMO_GCP_TAG_ID,
            label=f"tag '{DEMO_GCP_TAG_NAME}' on user group 'Demo GCP Group'",
        )
        await _link_tag(
            session,
            t,
            UserGroupTag,
            resource_model=UserGroup,
            resource_id=DEMO_APPROVERS_GROUP_ID,
            tag_id=DEMO_GCP_TAG_ID,
            label=f"tag '{DEMO_GCP_TAG_NAME}' on user group 'Demo Approvers'",
        )
    if await _ensure_demo_tag(
        session,
        t,
        DEMO_AZURE_TAG_ID,
        DEMO_AZURE_TAG_NAME,
        TagColor.violet,
        _DEMO_AZURE_TAG_DESCRIPTION,
        access_control=True,
    ):
        await _link_tag(
            session,
            t,
            SecretTag,
            resource_model=Secret,
            resource_id=DEMO_AZURE_SECRET_ID,
            tag_id=DEMO_AZURE_TAG_ID,
            label=f"tag '{DEMO_AZURE_TAG_NAME}' on secret '{DEMO_AZURE_SECRET_NAME}'",
        )
        for server_id, server_name in (
            (DEMO_AZURE_MCP_SERVER_ID, DEMO_AZURE_MCP_SERVER_NAME),
            (
                DEMO_SECRET_GENERATOR_MCP_SERVER_ID,
                DEMO_SECRET_GENERATOR_MCP_SERVER_NAME,
            ),
        ):
            await _link_tag(
                session,
                t,
                McpServerTag,
                resource_model=MCPServer,
                resource_id=server_id,
                tag_id=DEMO_AZURE_TAG_ID,
                label=f"tag '{DEMO_AZURE_TAG_NAME}' on MCP server '{server_name}'",
            )
        await _link_tag(
            session,
            t,
            AgentSkillTag,
            resource_model=AgentSkill,
            resource_id=DEMO_AZURE_SKILL_ID,
            tag_id=DEMO_AZURE_TAG_ID,
            label=f"tag '{DEMO_AZURE_TAG_NAME}' on agent skill '{DEMO_AZURE_SKILL_NAME}'",
        )
        for mock_id, mock_name in (
            (DEMO_SECRET_CREATE_MOCK_ID, DEMO_SECRET_CREATE_MOCK_NAME),
            (DEMO_SECRET_LIST_MOCK_ID, DEMO_SECRET_LIST_MOCK_NAME),
        ):
            await _link_tag(
                session,
                t,
                McpToolMockTag,
                resource_model=MCPToolMock,
                resource_id=mock_id,
                tag_id=DEMO_AZURE_TAG_ID,
                label=f"tag '{DEMO_AZURE_TAG_NAME}' on tool mock '{mock_name}'",
            )
        for group_id, group_name in (
            (DEMO_AZURE_GROUP_ID, "Demo Azure Group"),
            (DEMO_APPROVERS_GROUP_ID, "Demo Approvers"),
        ):
            await _link_tag(
                session,
                t,
                UserGroupTag,
                resource_model=UserGroup,
                resource_id=group_id,
                tag_id=DEMO_AZURE_TAG_ID,
                label=f"tag '{DEMO_AZURE_TAG_NAME}' on user group '{group_name}'",
            )
    if await _ensure_demo_tag(
        session,
        t,
        DEMO_APPROVAL_TAG_ID,
        DEMO_APPROVAL_TAG_NAME,
        TagColor.amber,
        _DEMO_APPROVAL_TAG_DESCRIPTION,
    ):
        await _link_tag(
            session,
            t,
            AgentSkillTag,
            resource_model=AgentSkill,
            resource_id=DEMO_AGENT_SKILL_ID,
            tag_id=DEMO_APPROVAL_TAG_ID,
            label=(
                f"tag '{DEMO_APPROVAL_TAG_NAME}' on agent skill "
                f"'{DEMO_AGENT_SKILL_NAME}'"
            ),
        )
        await _link_tag(
            session,
            t,
            AgentSkillTag,
            resource_model=AgentSkill,
            resource_id=DEMO_GKE_SKILL_ID,
            tag_id=DEMO_APPROVAL_TAG_ID,
            label=(
                f"tag '{DEMO_APPROVAL_TAG_NAME}' on agent skill '{DEMO_GKE_SKILL_NAME}'"
            ),
        )
        await _link_tag(
            session,
            t,
            AgentSkillTag,
            resource_model=AgentSkill,
            resource_id=DEMO_AZURE_SKILL_ID,
            tag_id=DEMO_APPROVAL_TAG_ID,
            label=(
                f"tag '{DEMO_APPROVAL_TAG_NAME}' on agent skill "
                f"'{DEMO_AZURE_SKILL_NAME}'"
            ),
        )


async def _ensure_demo_tag(
    session: AsyncSession,
    t: _DemoTenant,
    tag_id: str,
    name: str,
    color: TagColor,
    description: str,
    *,
    access_control: bool = False,
) -> bool:
    """Create one demo tag if missing, and report whether it now exists.

    An existing row's ``access_control`` flag is reconciled with the
    requested value on every call, the same way :func:`_revive_demo_user`
    brings an existing user's identity fields back in line with its spec —
    without this, a tag seeded by an older version of this module before it
    became access-control would never pick up the flag on a later restart.

    Args:
        session: Database session used to read and insert the tag.
        t: The tenant the tag belongs to.
        tag_id: Fixed identifier of the demo tag.
        name: Name shown in the admin UI.
        color: Palette slot the tag's chip is drawn in.
        description: Sentence shown on the tag in the admin UI.
        access_control: Whether this tag should gate visibility of the
            records it labels to only the user groups that hold it.

    Returns:
        ``True`` when the tag is present after this call (already existed or
        was just created), ``False`` when creation was skipped by a name
        collision with an operator's own tag.
    """
    existing = await session.get(Tag, t.row_id(tag_id))
    if existing is not None:
        if existing.access_control != access_control:
            existing.access_control = access_control
            existing.updated_by = SYSTEM_USER_ID
            session.add(existing)
            await session.commit()
        return True
    return await _insert(
        session,
        Tag(
            id=t.row_id(tag_id),
            tenant_id=t.id,
            name=name,
            color=color,
            description=description,
            access_control=access_control,
            created_by=SYSTEM_USER_ID,
            updated_by=SYSTEM_USER_ID,
        ),
        label=f"tag '{name}'",
    )


async def _link_tag(
    session: AsyncSession,
    t: _DemoTenant,
    link_model: type[TagLink],
    *,
    resource_model: type[SQLModel],
    resource_id: str,
    tag_id: str,
    label: str,
) -> None:
    """Attach one tag to one record, unless already attached or the record is missing.

    The record may be missing because its own seeding step was skipped by a
    name collision (see :func:`_insert`); attaching to a nonexistent id would
    fail the join table's foreign key, so this checks for it first rather
    than letting that failure propagate.

    Args:
        session: Database session used to read and insert the join row.
        t: The tenant both records belong to.
        link_model: The join table model, e.g. :class:`~models.tag.SecretTag`.
        resource_model: Table model class the record belongs to.
        resource_id: Base id of the record the tag attaches to.
        tag_id: Base id of the tag to attach.
        label: Human-readable description of the attachment, used in the log
            message.
    """
    resource_id, tag_id = t.row_id(resource_id), t.row_id(tag_id)
    if await session.get(resource_model, resource_id) is None:
        return
    if await session.get(link_model, (resource_id, tag_id)) is not None:
        return
    await _insert(
        session, link_model(resource_id=resource_id, tag_id=tag_id), label=label
    )


# ---------- workflows and run history (for the operations dashboard) ----------

#: ``session_id`` prefix marking a demo history run. Clearing the history
#: deletes only runs carrying it, so a run someone really started on one of the
#: demo workflows survives a clear.
_HISTORY_SESSION_PREFIX = "demo-history-"

#: How far back the generated history reaches -- the dashboard's longest range.
_HISTORY_DAYS = 90

#: Seed of the history's random generator, so every load draws the same
#: shape; only the dates move, since they are laid out backwards from the load.
_HISTORY_SEED = 20261117

#: How much of a run's lead time the approval step takes, relative to one for
#: every other task: waiting on a person dominates any run that needs one.
_APPROVAL_WEIGHT = 4

#: Weekend days carry this fraction of a weekday's volume.
_WEEKEND_FACTOR = 0.3


@dataclass(frozen=True)
class _DemoWorkflowSpec:
    """One display-only demo workflow and the shape of its generated history.

    The workflow has no task templates and no design conversation: it exists
    so its runs group under a name on the dashboard. Each run copies
    :attr:`tasks` as its task list, one of which (:attr:`approval_task`) waits
    on an approval.

    Attributes:
        id: Fixed primary key, so the workflow can be found again for removal.
        name: Workflow name, unique within the tenant. Deliberately not a demo
            skill's name, which the Generate dialog proposes by default.
        description: Sentence shown on the workflow list.
        skill_id: Id of the demo agent skill the workflow is built on.
        skill_name: That skill's name, snapshotted onto every run.
        skill_repo_path: That skill's path in the repository, likewise.
        developer_id: Demo developer recorded as the workflow's author.
        requester_id: Demo requester recorded as every run's initiator.
        tasks: Titles of the tasks every run works through, in order.
        approval_task: Index into :attr:`tasks` of the step that waits on an
            approval; never the first.
        approval_title: Title of that approval request.
        runs_per_day: Average weekday runs at the end of the history window.
        lead_minutes: Median start-to-finish minutes of a run.
        failure_rate: Fraction of runs that end ``failed``.
    """

    id: str
    name: str
    description: str
    skill_id: str
    skill_name: str
    skill_repo_path: str
    developer_id: str
    requester_id: str
    tasks: tuple[str, ...]
    approval_task: int
    approval_title: str
    runs_per_day: float
    lead_minutes: float
    failure_rate: float


_DEMO_EC2_WORKFLOW = _DemoWorkflowSpec(
    id=DEMO_EC2_WORKFLOW_ID,
    name="Provision Dev EC2 Instance",
    description="Launch a development EC2 instance once a manager approves the cost.",
    skill_id=DEMO_AGENT_SKILL_ID,
    skill_name=DEMO_AGENT_SKILL_NAME,
    skill_repo_path=_DEMO_AWS_SKILL_REPO_PATH,
    developer_id=DEMO_AWS_DEVELOPER_USER_ID,
    requester_id=DEMO_AWS_REQUESTER_USER_ID,
    tasks=(
        "Estimate the monthly cost",
        "Get manager approval",
        "Launch the EC2 instance",
        "Report the instance details",
    ),
    approval_task=1,
    approval_title="Approve launching a t3.medium in us-east-1",
    runs_per_day=3.0,
    lead_minutes=45,
    failure_rate=0.08,
)

_DEMO_GPU_WORKFLOW = _DemoWorkflowSpec(
    id=DEMO_GPU_WORKFLOW_ID,
    name="Launch GPU Training Instance",
    description="Launch a GPU instance for a model-training job, after approval.",
    skill_id=DEMO_AGENT_SKILL_ID,
    skill_name=DEMO_AGENT_SKILL_NAME,
    skill_repo_path=_DEMO_AWS_SKILL_REPO_PATH,
    developer_id=DEMO_AWS_DEVELOPER_USER_ID,
    requester_id=DEMO_AWS_REQUESTER_USER_ID,
    tasks=(
        "Check GPU capacity in the region",
        "Estimate the monthly cost",
        "Get manager approval",
        "Launch the GPU instance",
    ),
    approval_task=2,
    approval_title="Approve launching a g5.2xlarge for model training",
    runs_per_day=0.7,
    lead_minutes=180,
    failure_rate=0.18,
)

_DEMO_GKE_WORKFLOW = _DemoWorkflowSpec(
    id=DEMO_GKE_WORKFLOW_ID,
    name="Restart Crashlooping GKE Pod",
    description="Rolling-restart the deployment behind a crashlooping pod.",
    skill_id=DEMO_GKE_SKILL_ID,
    skill_name=DEMO_GKE_SKILL_NAME,
    skill_repo_path=_DEMO_GKE_SKILL_REPO_PATH,
    developer_id=DEMO_GCP_DEVELOPER_USER_ID,
    requester_id=DEMO_GCP_REQUESTER_USER_ID,
    tasks=(
        "Find the crashlooping pods",
        "Get manager approval",
        "Rolling-restart the deployment",
        "Verify the pods are ready",
    ),
    approval_task=1,
    approval_title="Approve restarting deployment api in prod",
    runs_per_day=4.0,
    lead_minutes=20,
    failure_rate=0.06,
)

_DEMO_ROTATION_WORKFLOW = _DemoWorkflowSpec(
    id=DEMO_ROTATION_WORKFLOW_ID,
    name="Rotate Database Password",
    description="Rotate the database password kept in Azure Key Vault.",
    skill_id=DEMO_AZURE_SKILL_ID,
    skill_name=DEMO_AZURE_SKILL_NAME,
    skill_repo_path=_DEMO_AZURE_SKILL_REPO_PATH,
    developer_id=DEMO_AZURE_DEVELOPER_USER_ID,
    requester_id=DEMO_AZURE_REQUESTER_USER_ID,
    tasks=(
        "List the vault's secrets",
        "Generate a new password",
        "Get manager approval",
        "Write the new secret version",
    ),
    approval_task=2,
    approval_title="Approve rotating db-password",
    runs_per_day=1.5,
    lead_minutes=90,
    failure_rate=0.1,
)

#: The display-only demo workflows, in creation order.
_DEMO_WORKFLOWS = (
    _DEMO_EC2_WORKFLOW,
    _DEMO_GPU_WORKFLOW,
    _DEMO_GKE_WORKFLOW,
    _DEMO_ROTATION_WORKFLOW,
)

#: Where an approval request goes, in turn: one of the two demo approvers, or
#: the ``Demo Approvers`` group. As ``(approver, approver_group_id)``.
_APPROVAL_DESTINATIONS: tuple[tuple[str | None, str | None], ...] = (
    (DEMO_APPROVER_USER_ID, None),
    (DEMO_APPROVER_2_USER_ID, None),
    (None, DEMO_APPROVERS_GROUP_ID),
)

#: How a random failure is distributed over causes, with the messages each
#: may carry. ``rejected`` fails the approval step; every other kind fails one
#: of the other steps.
_FAILURES: tuple[tuple[TaskErrorKind, int, tuple[str, ...]], ...] = (
    (
        TaskErrorKind.api_error,
        4,
        (
            "The provider API answered 503 Service Unavailable.",
            "InsufficientInstanceCapacity: not enough capacity in the zone.",
        ),
    ),
    (
        TaskErrorKind.timeout,
        3,
        ("Timed out after 300 s waiting for the operation to finish.",),
    ),
    (TaskErrorKind.rejected, 3, ("The approver rejected the request.",)),
    (
        TaskErrorKind.permission_denied,
        1,
        ("The credential lacks permission for this operation (403 Forbidden).",),
    ),
    (TaskErrorKind.script_error, 1, ("The script exited with status 1.",)),
    (
        TaskErrorKind.invalid_input,
        1,
        ("The requested instance type is not offered in this region.",),
    ),
)


@dataclass(frozen=True)
class _Failure:
    """How a run fails: which task, and why.

    Attributes:
        task: Index of the failing task.
        kind: The error kind recorded on it.
        message: The error message recorded on it.
    """

    task: int
    kind: TaskErrorKind
    message: str


#: Runs placed by hand on top of the random history, so the "right now"
#: figures are never zero: two waiting on an approval (one well past the
#: 24-hour backlog threshold), one mid-way through, and two recent failures.
#: As ``(workflow, started hours ago, lead hours, failure)``.
_NOW_SCENARIO: tuple[tuple[_DemoWorkflowSpec, float, float, _Failure | None], ...] = (
    (_DEMO_EC2_WORKFLOW, 25 / 60, 1, None),
    (_DEMO_ROTATION_WORKFLOW, 45, 60, None),
    (_DEMO_GKE_WORKFLOW, 20 / 60, 25 / 60, None),
    (
        _DEMO_GPU_WORKFLOW,
        5,
        2,
        _Failure(
            3,
            TaskErrorKind.api_error,
            "InsufficientInstanceCapacity: no g5.2xlarge capacity in us-east-1a.",
        ),
    ),
    (
        _DEMO_GKE_WORKFLOW,
        3,
        0.25,
        _Failure(
            2,
            TaskErrorKind.permission_denied,
            "The service account lacks container.deployments.update in prod.",
        ),
    ),
)

#: Every demo record but the users and the run history, in the order
#: :func:`clear_demo_data` deletes them, as ``(model, base id, label)``. The
#: order follows the foreign keys: a workflow restricts the deletion of its
#: agent skill, and a tool mock -- ``call_aws`` and ``run_script`` on the AWS
#: MCP server, for instance -- that of its MCP server. Groups come last, just
#: before their members (see :func:`clear_demo_data`).
_REMOVAL_ORDER: tuple[tuple[type[SQLModel], str, str], ...] = (
    *((Workflow, s.id, f"workflow {s.name!r}") for s in _DEMO_WORKFLOWS),
    (Workflow, DEMO_DOCUMENT_WORKFLOW_ID, f"workflow {DEMO_DOCUMENT_WORKFLOW_NAME!r}"),
    *((MCPToolMock, s.id, f"tool mock {s.name!r}") for s in _DEMO_TOOL_MOCKS),
    (AgentSkill, DEMO_AGENT_SKILL_ID, "EC2-launch agent skill"),
    (AgentSkill, DEMO_GKE_SKILL_ID, "GKE pod-restart agent skill"),
    (AgentSkill, DEMO_AZURE_SKILL_ID, "Azure secret-rotation agent skill"),
    (MCPServer, DEMO_MCP_SERVER_ID, "AWS MCP server"),
    (MCPServer, DEMO_GKE_MCP_SERVER_ID, "GKE MCP server"),
    (MCPServer, DEMO_COST_ESTIMATOR_MCP_SERVER_ID, "EC2 Cost Estimator MCP server"),
    (
        MCPServer,
        DEMO_K8S_TOOLKIT_MCP_SERVER_ID,
        "Kubernetes Manifest Toolkit MCP server",
    ),
    (MCPServer, DEMO_AZURE_MCP_SERVER_ID, "Azure MCP server"),
    (
        MCPServer,
        DEMO_SECRET_GENERATOR_MCP_SERVER_ID,
        "Secret Value Generator MCP server",
    ),
    (Secret, DEMO_AWS_SECRET_ID, "AWS credentials secret"),
    (Secret, DEMO_GCP_SECRET_ID, "Google Cloud credentials secret"),
    (Secret, DEMO_AZURE_SECRET_ID, "Azure credentials secret"),
    (KnowledgeBase, DEMO_PRICING_KB_ID, f"knowledge base '{DEMO_PRICING_KB_NAME}'"),
    (Tag, DEMO_AWS_TAG_ID, f"tag '{DEMO_AWS_TAG_NAME}'"),
    (Tag, DEMO_GCP_TAG_ID, f"tag '{DEMO_GCP_TAG_NAME}'"),
    (Tag, DEMO_AZURE_TAG_ID, f"tag '{DEMO_AZURE_TAG_NAME}'"),
    (Tag, DEMO_APPROVAL_TAG_ID, f"tag '{DEMO_APPROVAL_TAG_NAME}'"),
    *((UserGroup, g.id, f"user group {g.name!r}") for g in _DEMO_GROUPS),
)


async def _seed_demo_workflows(session: AsyncSession, t: _DemoTenant) -> None:
    """Create the display-only demo workflows, already published.

    Args:
        session: Database session used to read and insert the workflows.
        t: The tenant the workflows belong to.
    """
    for spec in _DEMO_WORKFLOWS:
        if await session.get(Workflow, t.row_id(spec.id)) is not None:
            continue
        await _insert(
            session,
            Workflow(
                id=t.row_id(spec.id),
                tenant_id=t.id,
                name=spec.name,
                description=spec.description,
                agent_skill_id=t.row_id(spec.skill_id),
                session_id=f"demo-workflow-design-{spec.id[-4:]}",
                # ponytail: no clone exists at seed time and nothing runs this
                # design, so a placeholder pin; a real run pins the skill's own.
                agent_skill_commit_sha="0" * 40,
                status=WorkflowStatus.published,
                created_by=t.row_id(spec.developer_id),
                updated_by=t.row_id(spec.developer_id),
            ),
            label=f"workflow {spec.name!r}",
        )


#: The document workflow's prompt, as the design session's summary would read.
_DEMO_DOCUMENT_PROMPT = """\
Help the requester prepare a business trip request, get it approved, and \
deliver the approved form as a PDF or Word file.

1. Ask the requester for the trip details in a form: destination, departure \
and return dates, purpose, and estimated costs (transport, lodging, other).
2. Draft the request as a Markdown session file named \
business-trip-request.md: a title, the requester, the itinerary, the purpose, \
and a cost table with a total. Let the requester review it, and revise it, or \
let them edit it in the chat, until they are satisfied.
3. Ask a manager in the Demo Approvers group to approve the final version, \
naming that exact file. If it is returned, revise the form as a new file and \
ask again.
4. Once it is approved, ask whether they want a PDF or a Word file, convert the \
approved file, and tell them the copy is ready.
"""

#: The document workflow's task templates, as ``(title, description)``, in
#: order; each depends on the one before it. The last binds the built-in
#: server's ``convert_session_file``.
_DEMO_DOCUMENT_TASKS: tuple[tuple[str, str], ...] = (
    (
        "Gather the trip details",
        "Ask the requester for the destination, the departure and return "
        "dates, the purpose, and the estimated transport, lodging, and other "
        "costs, in one form.",
    ),
    (
        "Draft the request form",
        "Write the request as the Markdown session file "
        "business-trip-request.md, with the itinerary, the purpose, and a cost "
        "table with a total. Let the requester review it and edit it in the "
        "chat until they are satisfied.",
    ),
    (
        "Get manager approval",
        "Ask the Demo Approvers group to approve the final version of the "
        "request, naming that exact file. If it is returned, revise it as a "
        "new file and ask again.",
    ),
    (
        "Deliver as PDF or Word",
        "Ask whether the requester wants a PDF or a Word file, convert the "
        "approved Markdown file into it, and tell them the copy is ready.",
    ),
)


async def _seed_demo_document_workflow(session: AsyncSession, t: _DemoTenant) -> None:
    """Create the runnable document workflow, already generated and published.

    Unlike the display-only workflows it has task templates, a prompt, and a
    published version 1, so a requester can run it straight away: draft a
    business trip request with the agent, send it for approval, and get it as
    a PDF or Word file. It runs on the tenant's built-in skill and binds the
    built-in MCP server's ``convert_session_file``; both are looked up rather
    than fixed, since every tenant has its own, and the workflow is skipped
    when either is missing. Everything is inserted in one transaction, so a
    name collision leaves nothing half-made.

    Args:
        session: Database session used to read and insert the rows.
        t: The tenant the workflow belongs to.
    """
    workflow_id = t.row_id(DEMO_DOCUMENT_WORKFLOW_ID)
    if await session.get(Workflow, workflow_id) is not None:
        return
    skill = (
        await session.exec(
            select(AgentSkill).where(
                col(AgentSkill.tenant_id) == t.id, col(AgentSkill.builtin)
            )
        )
    ).first()
    server = (
        await session.exec(
            select(MCPServer).where(
                col(MCPServer.tenant_id) == t.id,
                col(MCPServer.transport) == McpTransport.builtin,
            )
        )
    ).first()
    if skill is None or server is None:
        logger.warning(
            "Skipped registering the demo workflow %r: tenant %s has no "
            "built-in agent skill or MCP server.",
            DEMO_DOCUMENT_WORKFLOW_NAME,
            t.id,
        )
        return
    author = t.row_id(DEMO_AWS_DEVELOPER_USER_ID)
    template_ids = [t.row_id(i) for i in DEMO_DOCUMENT_TEMPLATE_IDS]
    templates = [
        WorkflowTaskTemplate(
            id=template_id,
            tenant_id=t.id,
            workflow_id=workflow_id,
            title=title,
            description=description,
            created_by=author,
            updated_by=author,
        )
        for template_id, (title, description) in zip(
            template_ids, _DEMO_DOCUMENT_TASKS, strict=True
        )
    ]
    binding = ToolBinding(
        mcp_server_id=server.id,
        tool_name=CONVERT_SESSION_FILE_TOOL,
        requires_input_approval=False,
    )
    snapshot = [
        WorkflowPublishedVersionTemplate(
            id=row.id,
            title=row.title,
            description=row.description,
            depends_on_ids=[template_ids[i - 1]] if i else [],
            tool_bindings=[binding] if i == len(templates) - 1 else [],
            created_at=row.created_at,
            updated_at=row.updated_at,
            created_by=author,
            updated_by=author,
        )
        for i, row in enumerate(templates)
    ]
    rows: list[list[SQLModel]] = [
        [
            Workflow(
                id=workflow_id,
                tenant_id=t.id,
                name=DEMO_DOCUMENT_WORKFLOW_NAME,
                description=(
                    "Draft a business trip request with the agent, get it "
                    "approved, and receive it as a PDF or Word file."
                ),
                generated_prompt=_DEMO_DOCUMENT_PROMPT,
                agent_skill_id=skill.id,
                session_id=f"demo-workflow-design-{workflow_id}",
                agent_skill_commit_sha=skill.commit_sha or BUILTIN_SKILL_COMMIT_SHA,
                status=WorkflowStatus.published,
                created_by=author,
                updated_by=author,
            )
        ],
        list(templates),
        [
            WorkflowTaskTemplateDependency(template_id=after, depends_on_id=before)
            for before, after in itertools.pairwise(template_ids)
        ],
        [
            WorkflowTaskTemplateToolBinding(
                template_id=template_ids[-1],
                mcp_server_id=binding.mcp_server_id,
                tool_name=binding.tool_name,
                requires_input_approval=binding.requires_input_approval,
            ),
            WorkflowPublishedVersion(
                tenant_id=t.id,
                workflow_id=workflow_id,
                version=1,
                name=DEMO_DOCUMENT_WORKFLOW_NAME,
                prompt=_DEMO_DOCUMENT_PROMPT,
                templates=dump_templates(snapshot),
                created_by=author,
                updated_by=author,
            ),
        ],
    ]
    try:
        # One flush per layer, parents first: the models declare no ORM
        # relationships, so the unit of work cannot order the inserts itself.
        for layer in rows:
            session.add_all(layer)
            await session.flush()
        await session.commit()
    except IntegrityError:
        await session.rollback()
        logger.warning(
            "Skipped registering the demo workflow %r: it conflicts with an "
            "existing record (most likely one of the same name).",
            DEMO_DOCUMENT_WORKFLOW_NAME,
        )


async def _delete_demo_run_history(session: AsyncSession, t: _DemoTenant) -> None:
    """Delete one tenant's generated demo runs; their tasks and approvals cascade.

    Args:
        session: Database session used to delete the runs.
        t: The tenant whose runs are deleted.
    """
    await session.exec(
        delete(WorkflowExecution).where(
            col(WorkflowExecution.tenant_id) == t.id,
            col(WorkflowExecution.session_id).startswith(_HISTORY_SESSION_PREFIX),
        )
    )
    await session.commit()


async def _seed_demo_run_history(session: AsyncSession, t: _DemoTenant) -> None:
    """Generate the demo workflows' run history, ending now, if it has none.

    A tenant that already has a history keeps it: the dashboard reads it
    through windows anchored on the present ("today", "the last 24 hours",
    "the last 90 days"), so it drifts out of them as days pass, and an admin
    brings it up to date by clearing the dataset and loading it again. A fixed
    seed keeps the shape the same from one load to the next, and
    :data:`_NOW_SCENARIO` is added on top.

    Args:
        session: Database session used to read and insert the rows.
        t: The tenant the rows belong to.
    """
    existing = select(WorkflowExecution.id).where(
        col(WorkflowExecution.tenant_id) == t.id,
        col(WorkflowExecution.session_id).startswith(_HISTORY_SESSION_PREFIX),
    )
    if (await session.exec(existing.limit(1))).first() is not None:
        return
    specs = [s for s in _DEMO_WORKFLOWS if await session.get(Workflow, t.row_id(s.id))]
    if not specs:
        return
    rng = random.Random(_HISTORY_SEED)
    now = datetime.now(UTC)
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    destinations = itertools.cycle(_APPROVAL_DESTINATIONS)
    rows: list[SQLModel] = []

    def add(
        spec: _DemoWorkflowSpec,
        start: datetime,
        lead: timedelta,
        failure: _Failure | None,
    ) -> None:
        rows.extend(
            _demo_run(
                spec,
                t=t,
                serial=len(rows),
                start=start,
                lead=lead,
                now=now,
                destination=next(destinations),
                failure=failure,
            )
        )

    for days_ago in range(_HISTORY_DAYS, -1, -1):
        day = today - timedelta(days=days_ago)
        # Volume grows towards the present, so the trend has somewhere to go.
        growth = 0.6 + 0.4 * (1 - days_ago / _HISTORY_DAYS)
        weekend = _WEEKEND_FACTOR if day.weekday() >= 5 else 1.0
        for spec in specs:
            expected = spec.runs_per_day * growth * weekend * rng.uniform(0.6, 1.4)
            for _ in range(int(expected + rng.random())):
                start = day + timedelta(hours=min(max(rng.gauss(13, 3), 6), 22))
                lead = timedelta(minutes=spec.lead_minutes * rng.lognormvariate(0, 0.6))
                failure = _random_failure(spec, rng)
                if start < now:
                    add(spec, start, lead, failure)

    for spec, ago, lead_hours, failure in _NOW_SCENARIO:
        if spec in specs:
            add(spec, now - timedelta(hours=ago), timedelta(hours=lead_hours), failure)

    try:
        # One flush per table, parents first: the models declare no ORM
        # relationships, so the unit of work cannot order the inserts itself.
        for model in (WorkflowExecution, WorkflowTask, Approval):
            session.add_all(row for row in rows if isinstance(row, model))
            await session.flush()
        await session.commit()
    except IntegrityError:
        await session.rollback()
        logger.warning(
            "Skipped generating the demo run history: a demo user or group it "
            "refers to is missing."
        )


def _random_failure(spec: _DemoWorkflowSpec, rng: random.Random) -> _Failure | None:
    """Decide whether a generated run fails, and if so where and why.

    Args:
        spec: The workflow the run belongs to.
        rng: The history's random generator.

    Returns:
        The failure, or ``None`` for a run that completes.
    """
    if rng.random() >= spec.failure_rate:
        return None
    weights = [weight for _, weight, _ in _FAILURES]
    kind, _, messages = rng.choices(_FAILURES, weights=weights)[0]
    if kind is TaskErrorKind.rejected:
        task = spec.approval_task
    else:
        others = [i for i in range(len(spec.tasks)) if i != spec.approval_task]
        task = rng.choice(others)
    return _Failure(task, kind, rng.choice(messages))


def _demo_run(
    spec: _DemoWorkflowSpec,
    *,
    t: _DemoTenant,
    serial: int,
    start: datetime,
    lead: timedelta,
    now: datetime,
    destination: tuple[str | None, str | None],
    failure: _Failure | None,
) -> list[SQLModel]:
    """Build one demo run with its tasks and, once reached, its approval.

    The run's lead time is split across its tasks, the approval step taking
    :data:`_APPROVAL_WEIGHT` shares and every other step one. A run whose
    last step (or failing step) would end after ``now`` is still in progress:
    the steps already past are completed, the current one is in progress, and
    an approval it is waiting on is pending.

    Args:
        spec: The workflow the run belongs to.
        t: The tenant.
        serial: Number making the run's ``session_id`` unique.
        start: When the run started.
        lead: How long it takes from start to finish (or to failing).
        now: The present; steps ending later have not happened yet.
        destination: Who the approval goes to, as ``(approver, group id)``.
        failure: How the run fails, or ``None`` for a run that completes.

    Returns:
        The execution, its tasks, and its approval if any, in insert order.
    """
    weights = [
        _APPROVAL_WEIGHT if i == spec.approval_task else 1
        for i in range(len(spec.tasks))
    ]
    ends: list[datetime] = []
    elapsed = 0
    for weight in weights:
        elapsed += weight
        ends.append(start + lead * (elapsed / sum(weights)))
    last = len(spec.tasks) - 1 if failure is None else failure.task
    running = ends[last] > now
    if running:
        status = WorkflowExecutionStatus.running
    elif failure is None:
        status = WorkflowExecutionStatus.completed
    else:
        status = WorkflowExecutionStatus.failed

    execution = WorkflowExecution(
        tenant_id=t.id,
        workflow_id=t.row_id(spec.id),
        session_id=f"{_HISTORY_SESSION_PREFIX}{serial:06d}",
        name=spec.name,
        agent_skill_id=t.row_id(spec.skill_id),
        agent_skill_name=spec.skill_name,
        agent_skill_repo_url=_DEMO_SKILL_REPO_URL,
        agent_skill_repo_path=spec.skill_repo_path,
        initiator_id=t.row_id(spec.requester_id),
        workflow_version=1,
        status=status,
        finished_at=None if running else ends[last],
        created_at=start,
        updated_at=start if running else ends[last],
        created_by=t.row_id(spec.requester_id),
        updated_by=t.row_id(spec.requester_id),
    )
    tasks: list[WorkflowTask] = []
    for index, title in enumerate(spec.tasks):
        task_start = start if index == 0 else ends[index - 1]
        task_status = WorkflowTaskStatus.completed
        updated = ends[index]
        if running and ends[index] > now:
            if task_start <= now:
                task_status, updated = WorkflowTaskStatus.in_progress, task_start
            else:
                task_status, updated = WorkflowTaskStatus.pending, start
        elif failure is not None and index == failure.task:
            task_status = WorkflowTaskStatus.failed
        elif failure is not None and index > failure.task:
            task_status, updated = WorkflowTaskStatus.skipped, ends[failure.task]
        failed = task_status is WorkflowTaskStatus.failed and failure is not None
        tasks.append(
            WorkflowTask(
                tenant_id=t.id,
                workflow_execution_id=execution.id,
                title=title,
                status=task_status,
                error_kind=failure.kind if failed and failure else None,
                error_message=failure.message if failed and failure else None,
                created_at=start,
                updated_at=updated,
                created_by=t.row_id(spec.requester_id),
                updated_by=t.row_id(spec.requester_id),
            )
        )
    rows: list[SQLModel] = [execution, *tasks]

    step = spec.approval_task
    asked_at = ends[step - 1]
    if asked_at > now or (failure is not None and failure.task < step):
        return rows
    approver, group_id = (t.row_id(i) if i else None for i in destination)
    decider = approver or t.row_id(DEMO_APPROVER_USER_ID)
    decided = not (running and ends[step] > now)
    if not decided:
        approval_status = ApprovalStatus.pending
    elif failure is not None and failure.task == step:
        approval_status = ApprovalStatus.rejected
    else:
        approval_status = ApprovalStatus.approved
    rows.append(
        Approval(
            tenant_id=t.id,
            workflow_execution_id=execution.id,
            workflow_task_id=tasks[step].id,
            title=spec.approval_title,
            approver=approver,
            approver_group_id=group_id,
            status=approval_status,
            decided_at=ends[step] if decided else None,
            decided_by=decider if decided else None,
            created_at=asked_at,
            updated_at=ends[step] if decided else asked_at,
            created_by=t.row_id(spec.requester_id),
            updated_by=decider if decided else t.row_id(spec.requester_id),
        )
    )
    return rows
