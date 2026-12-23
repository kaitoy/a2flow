import { expect } from "e2e";
import { Api, uniq } from "./api.ts";
import { createEchoServer, createGroup, createUser, HOSTS_SCRIPT, type SeededUser } from "./seed.ts";

/**
 * Everything a workflow scenario needs in the Default tenant: one user per
 * role, a script MCP server exposing `echo` and `find_hosts`, a user group of approvers, and a
 * cloned agent skill.
 */
export interface Cast {
  /** Builds workflows; owns the echo server and the skill. */
  developer: SeededUser;
  /** Publishes and deactivates. */
  reviewer: SeededUser;
  /** Runs published workflows. */
  requester: SeededUser;
  /** A member of {@link Cast.approvers}. */
  approver: SeededUser;
  /** The approvers' user group. */
  approvers: { id: string; name: string };
  /** The echo server. */
  server: { id: string; name: string };
  /** A skill whose clone is `ready`. */
  skillId: string;
  /** The skill's name. */
  skillName: string;
}

/**
 * Creates a {@link Cast}. The skill is the demo AWS skill's directory of the
 * A2Flow repository on GitHub, so this needs network access, like the demo data.
 * The scripted LLM ignores what the skill says.
 */
export async function createCast(): Promise<Cast> {
  const admin = await Api.admin();
  const [developer, reviewer, requester, approver] = await Promise.all([
    createUser(admin, { roles: ["developer"], prefix: "e2e-dev" }),
    createUser(admin, { roles: ["reviewer"], prefix: "e2e-rev" }),
    createUser(admin, { roles: ["requester"], prefix: "e2e-req" }),
    createUser(admin, { roles: ["approver"], prefix: "e2e-appr" }),
  ]);
  const approvers = await createGroup(admin, { memberIds: [approver.id], prefix: "e2e-approvers" });
  const server = await createEchoServer(developer.api, HOSTS_SCRIPT);
  const skillName = uniq("e2e-skill");
  const skill = await developer.api.call<{ id: string }>("POST", "/agent-skills", {
    name: skillName,
    repoUrl: "https://github.com/kaitoy/a2flow",
    repoPath: "sample_skills/aws-ec2-launch",
  });
  await expect
    .poll(
      async () =>
        (await developer.api.call<{ syncStatus: string }>("GET", `/agent-skills/${skill.id}`))
          .syncStatus,
      { timeout: 120_000, interval: 2_000 }
    )
    .toBe("ready");
  return {
    developer,
    reviewer,
    requester,
    approver,
    approvers,
    server,
    skillId: skill.id,
    skillName,
  };
}

/** What a scenario does besides "approve, then echo". */
export interface ScenarioOptions {
  /** Make the design run end without task templates. */
  fail?: boolean;
  /** Id of a user group the run asks for a note before it asks for approval. */
  ask?: string;
  /** Have the run ask its initiator for a host name that a tool checks. */
  check?: boolean;
  /** Id of a data schema the run's three tasks collect data for, instead of approving and echoing. */
  collect?: string;
  /** With `collect`, id of the user group that enters the last field. */
  worker?: string;
}

/**
 * The marker that makes the scripted LLM play the echo scenario for `cast`
 * (see backend/scripts/e2e_server.py). Put it in the prompt a workflow is
 * generated with.
 *
 * @param options - What the scenario does; see {@link ScenarioOptions}.
 */
export function scenario(cast: Cast, options: ScenarioOptions = {}): string {
  return `[e2e:${JSON.stringify({
    server: cast.server.id,
    approvers: cast.approvers.id,
    ...options,
  })}]`;
}

/** A workflow and the status its generation ended in. */
export interface GeneratedWorkflow {
  /** The workflow's id. */
  id: string;
  /** Its name. */
  name: string;
  /** `draft` or `failed`. */
  status: string;
}

/**
 * Generates a workflow from the cast's skill through the API and waits for the
 * design run to finish.
 *
 * @param options - What the generated workflow does; see {@link ScenarioOptions}.
 */
export async function generateWorkflow(
  cast: Cast,
  options: ScenarioOptions = {}
): Promise<GeneratedWorkflow> {
  const name = uniq("e2e-workflow");
  const workflow = await cast.developer.api.call<{ id: string }>(
    "POST",
    `/agent-skills/${cast.skillId}/workflows`,
    { name, prompt: `Approve, then echo. ${scenario(cast, options)}` }
  );
  let status = "generating";
  await expect
    .poll(
      async () => {
        status = (
          await cast.developer.api.call<{ status: string }>("GET", `/workflows/${workflow.id}`)
        ).status;
        return status;
      },
      { timeout: 120_000, interval: 1_000 }
    )
    .not.toBe("generating");
  return { id: workflow.id, name, status };
}

/**
 * Waits for a run to reach `status`.
 *
 * @param api - A client that may read the run.
 * @param executionId - The run.
 * @param status - The status to wait for.
 */
export async function waitForRun(api: Api, executionId: string, status: string): Promise<void> {
  await expect
    .poll(
      async () =>
        (await api.call<{ status: string }>("GET", `/workflow-executions/${executionId}`)).status,
      { timeout: 120_000, interval: 1_000 }
    )
    .toBe(status);
}

/**
 * Waits for the pending approval of a run and returns its id.
 *
 * @param api - The approver's client.
 * @param executionId - The run.
 */
export async function waitForApproval(api: Api, executionId: string): Promise<string> {
  let id = "";
  await expect
    .poll(
      async () => {
        const approvals = await api.call<{ id: string; workflowExecutionId: string }[]>(
          "GET",
          "/approvals?limit=100"
        );
        id = approvals.find((a) => a.workflowExecutionId === executionId)?.id ?? "";
        return id;
      },
      { timeout: 120_000, interval: 1_000 }
    )
    .not.toBe("");
  return id;
}
