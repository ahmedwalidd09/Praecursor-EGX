export const CRON_DISPATCH_MAP = Object.freeze({
  "15 17 * * SUN-THU": Object.freeze({
    workflow: "model_learning.yml",
    inputs: Object.freeze({ scheduled: "true" }),
  }),
  "30 18 * * SAT,SUN,MON,TUE,WED": Object.freeze({
    workflow: "daily_scan.yml",
    inputs: Object.freeze({ scheduled: "true" }),
  }),
  "45 19,21 * * *": Object.freeze({
    workflow: "automation_watchdog.yml",
    inputs: Object.freeze({ scheduled: "true", dry_run: "false" }),
  }),
});

export function resolveDispatch(cron) {
  const target = CRON_DISPATCH_MAP[cron];
  if (!target) {
    throw new Error(`Unsupported cron expression: ${cron}`);
  }
  return target;
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

export async function dispatchWorkflow(env, target, fetchImpl = fetch) {
  const token = env?.GITHUB_TOKEN;
  if (!token) {
    throw new Error("Missing GITHUB_TOKEN secret");
  }
  const owner = env.GITHUB_OWNER || "ahmedwalidd09";
  const repo = env.GITHUB_REPO || "Praecursor-EGX";
  const ref = env.GITHUB_REF || "main";
  const url = `https://api.github.com/repos/${owner}/${repo}/actions/workflows/${target.workflow}/dispatches`;
  const headers = {
    Authorization: `Bearer ${token}`,
    Accept: "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
    "User-Agent": "praecursor-egx-scheduler",
    "Content-Type": "application/json",
  };
  const body = JSON.stringify({ ref, inputs: target.inputs });

  for (let attempt = 1; attempt <= 2; attempt += 1) {
    const response = await fetchImpl(url, { method: "POST", headers, body });
    if (response.status === 204) {
      return { workflow: target.workflow, status: 204, attempt };
    }
    const retryable = response.status === 429 || response.status >= 500;
    if (retryable && attempt === 1) {
      await sleep(1000);
      continue;
    }
    const detail = await response.text().catch(() => "");
    throw new Error(
      `GitHub workflow_dispatch failed for ${target.workflow} (HTTP ${response.status}): ${detail.slice(0, 200)}`
    );
  }
}

export default {
  async scheduled(controller, env, _ctx) {
    const target = resolveDispatch(controller.cron);
    const result = await dispatchWorkflow(env, target);
    console.log(
      JSON.stringify({
        event: "workflow_dispatched",
        cron: controller.cron,
        workflow: result.workflow,
        attempt: result.attempt,
      })
    );
  },

  async fetch() {
    return new Response("Method Not Allowed", { status: 405 });
  },
};
