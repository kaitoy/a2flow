/** @module admin-nav — Shared, grouped admin navigation used by the admin sidebar and the welcome page. */
import {
  Activity,
  BookOpen,
  Building2,
  CheckCircle2,
  Database,
  FlaskConical,
  KeyRound,
  KeySquare,
  ListChecks,
  type LucideIcon,
  ScrollText,
  Server,
  Settings,
  Settings2,
  TableProperties,
  Tags,
  User,
  UsersRound,
  Wand2,
  Workflow,
} from "lucide-react";
import { hasRole, Role } from "@/lib/roles";
import { useAppSelector } from "@/store/hooks";

/** A single admin navigation entry: a route, its label, and its accent icon. */
export interface AdminNavItem {
  /** Route the item links to. */
  href: string;
  /** Human-readable label shown in the sidebar and welcome card. */
  label: string;
  /** Lucide icon rendered alongside the label. */
  icon: LucideIcon;
  /** Short description shown on the welcome page card. */
  description: string;
  /**
   * Roles that may use the section's write actions. The entry is hidden from
   * users holding none of them (a `super_admin` always sees everything). An
   * entry without `roles` is visible to every signed-in user.
   */
  roles?: Role[];
}

/** A titled run of {@link AdminNavItem}s shown together in the sidebar and on the welcome page. */
export interface AdminNavGroup {
  /** Catalog key of the group's heading, or `null` for the untitled leading group. */
  label: string | null;
  /** The group's entries, in display order. */
  items: AdminNavItem[];
}

/**
 * Admin section destinations, grouped, shared between the sidebar navigation
 * (`app/(admin)/layout.tsx`) and the welcome page quick-action cards
 * (`app/(admin)/page.tsx`) so the two stay in sync.
 *
 * Entries carrying `roles` are filtered per user by {@link useVisibleAdminNavGroups}.
 */
export const adminNavGroups: AdminNavGroup[] = [
  {
    label: null,
    items: [
      {
        href: "/dashboard",
        label: "common.dashboard",
        icon: Activity,
        description: "lib.watchRunsApprovalsAndFailuresLive",
        // The metrics are about runs and approvals, so the entry follows theirs.
        roles: [Role.ADMIN, Role.DEVELOPER, Role.REQUESTER, Role.APPROVER],
      },
    ],
  },
  {
    label: "common.workflows",
    items: [
      {
        href: "/workflows",
        label: "common.workflows",
        icon: Workflow,
        description: "lib.designMultiStepFlows",
        roles: [Role.DEVELOPER, Role.REVIEWER, Role.REQUESTER, Role.ADMIN],
      },
      {
        href: "/workflow-executions",
        label: "common.workflowExecutions",
        icon: ListChecks,
        description: "lib.trackWorkflowRuns",
        roles: [Role.ADMIN, Role.DEVELOPER, Role.REQUESTER, Role.APPROVER],
      },
      {
        href: "/approvals",
        label: "common.approvals",
        icon: CheckCircle2,
        description: "lib.reviewPendingApprovals",
        roles: [Role.ADMIN, Role.DEVELOPER, Role.REQUESTER, Role.APPROVER],
      },
      {
        href: "/data-records",
        label: "common.collectedData",
        icon: Database,
        description: "lib.browseTheDataRunsCollected",
        roles: [Role.ADMIN, Role.DEVELOPER, Role.REQUESTER, Role.APPROVER],
      },
    ],
  },
  {
    label: "lib.build",
    items: [
      {
        href: "/agent-skills",
        label: "common.agentSkills",
        icon: Wand2,
        description: "lib.configureAgentCapabilities",
        roles: [Role.DEVELOPER, Role.ADMIN, Role.REVIEWER],
      },
      {
        href: "/mcp-servers",
        label: "common.mcpServers",
        icon: Server,
        description: "lib.registerToolServers",
        roles: [Role.DEVELOPER, Role.ADMIN],
      },
      {
        href: "/mcp-tool-mocks",
        label: "common.toolMocks",
        icon: FlaskConical,
        description: "lib.stubToolsForDraftWorkflowRuns",
        roles: [Role.DEVELOPER, Role.ADMIN],
      },
      {
        href: "/knowledge-bases",
        label: "common.knowledgeBases",
        icon: BookOpen,
        description: "lib.buildWikisYourWorkflowsCanRead",
        roles: [Role.DEVELOPER, Role.ADMIN, Role.REVIEWER],
      },
      {
        href: "/data-schemas",
        label: "common.dataSchemas",
        icon: TableProperties,
        description: "lib.defineTheDataWorkflowsCollect",
        roles: [Role.DEVELOPER, Role.ADMIN],
      },
      {
        href: "/secrets",
        label: "common.secrets",
        icon: KeyRound,
        description: "lib.storeCredentialsForToolsAndRepos",
        roles: [Role.ADMIN, Role.DEVELOPER],
      },
    ],
  },
  {
    label: "lib.access",
    items: [
      {
        href: "/users",
        label: "common.users",
        icon: User,
        description: "lib.manageAccountsAndRoles",
        roles: [Role.ADMIN, Role.DEVELOPER, Role.REVIEWER],
      },
      {
        href: "/user-groups",
        label: "common.userGroups",
        icon: UsersRound,
        description: "lib.grantRolesToSeveralAccountsAtOnce",
        roles: [Role.ADMIN, Role.DEVELOPER, Role.REVIEWER],
      },
      {
        href: "/personal-access-tokens",
        label: "common.personalAccessTokens",
        icon: KeySquare,
        description: "lib.issueAndRevokeTokensForApiAccess",
        roles: [Role.ADMIN],
      },
    ],
  },
  {
    label: "lib.administration",
    items: [
      {
        href: "/tenants",
        label: "common.tenants",
        icon: Building2,
        description: "lib.manageTenantOrganizations",
        roles: [Role.SUPER_ADMIN],
      },
      {
        href: "/tags",
        label: "common.tags",
        icon: Tags,
        description: "lib.curateTheLabelsRecordsAreClassifiedBy",
        roles: [Role.ADMIN, Role.DEVELOPER],
      },
      {
        href: "/audit",
        label: "common.auditLogs",
        icon: ScrollText,
        description: "lib.traceToolCallsImpersonationCertificatesAndMail",
        roles: [Role.ADMIN],
      },
      {
        href: "/admin-settings",
        label: "common.adminSettings",
        icon: Settings,
        description: "lib.configureSettingsForAdmins",
        roles: [Role.ADMIN],
      },
      {
        href: "/system-settings",
        label: "common.systemSettings",
        icon: Settings2,
        description: "lib.configureSystemSettings",
        roles: [Role.SUPER_ADMIN],
      },
    ],
  },
];

/**
 * Return the admin nav groups holding the entries the signed-in user may act on.
 *
 * Entries without `roles` are always included; the rest require the user to
 * hold at least one of the listed roles (or `super_admin`). A group left with
 * no entries is dropped, heading and all.
 */
export function useVisibleAdminNavGroups(): AdminNavGroup[] {
  const user = useAppSelector((s) => s.auth.user);
  return adminNavGroups
    .map((g) => ({ ...g, items: g.items.filter((i) => !i.roles || hasRole(user, ...i.roles)) }))
    .filter((g) => g.items.length > 0);
}
