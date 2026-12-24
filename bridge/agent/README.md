# Ubuntu Bridge Agent (optional development helper)

This agent is an **optional** outbound-HTTPS worker for an Ubuntu environment
(including Ubuntu under Termux/proot). It is not part of AUTOCLIP's production
cloud pipeline and does not require an inbound phone port, Cloudflare Tunnel,
or Termux in production.

## Safety model

- The agent polls the existing Cloudflare Worker Bridge over HTTPS.
- It accepts only the dedicated `ubuntu-dev-` agent ID prefix. The Worker
  routes only `agent_diagnostics`, `repo_status`, and `run_tests` tasks to
  this agent; normal `submit/status/fetch/list/process` jobs are left alone.
- It never executes a command, script path, shell fragment, or arbitrary
  payload supplied by a remote task.
- Supported operations are fixed in `agent.py`: basic diagnostics, read-only
  `git status`, and a finite test-suite allowlist.
- It does not edit files, commit, push, merge, deploy, access Drive, or process
  videos. No Drive credentials are needed.
- The Bridge shared secret is read from the local environment and is never
  printed. Do not paste it into chat, commit it, or put it in shell history.

## Deployment note

The Worker code and D1 schema change are staged only. Before using the agent, an authorized deployment must apply migration `0005_allow_ubuntu_agent_actions.sql` and deploy the matching Worker revision. Neither action is performed by this branch setup.

## Bootstrap and preflight

Clone the dedicated staging branch into a separate directory (do not overwrite an existing AUTOCLIP folder):

```sh
git clone --branch bridge/ubuntu-termux-agent-staging --single-branch https://github.com/zianrm36-netizen/autoclip-infinity.git ~/AUTOCLIP_INFINITY_AGENT
cd ~/AUTOCLIP_INFINITY_AGENT
```

Prepare the isolated Python environment:

```sh
bash bridge/agent/bootstrap.sh
source .venv/bin/activate
```

The bootstrap installs only the repository's declared Python runtime dependency into `.venv`; it does not touch system Python packages. It does not install Node.js. Install or provide Node.js 22.5+ (Node.js 24 recommended) for the full test preflight.

## Preflight

From the repository root, run:

```sh
bash bridge/agent/preflight.sh
```

This checks Python, Node.js, Git, the staged migration and Worker files, compiles the Python modules, and runs the complete Python regression suite, Bridge Worker integration tests, recovery preflight, and guarded deployment-order tests. It does not contact the live Worker, access Drive, modify tracked source files, or process videos. Python may create ignored bytecode cache files. Python 3.10+ and Node.js 22.5+ are required; Node.js 24 is recommended to match CI. The bootstrap installs the declared Python dependency (requests) into the isolated virtual environment.

## Configuration

Requires Python 3.10+ and an existing clone of this repository. Configure
these environment variables locally (use a private, non-synced environment
file with restrictive permissions if desired):

- `AUTCLIP_BRIDGE_URL`: deployed Worker base URL, HTTPS only.
- `AUTCLIP_BRIDGE_SECRET`: the same secret already configured in the Worker.
- `AUTCLIP_REPO_PATH`: absolute path to the repository clone.
- `AUTCLIP_AGENT_ID`: optional; must start with `ubuntu-dev-` (default
  `ubuntu-dev-01`).

Set the secret interactively so it is not written into shell history:

```sh
export AUTCLIP_BRIDGE_URL="https://autoclip-bridge.zian36.workers.dev"
export AUTCLIP_REPO_PATH="$PWD"
read -rsp "Bridge shared secret: " AUTCLIP_BRIDGE_SECRET
export AUTCLIP_BRIDGE_SECRET
echo
```

Do not paste the secret into chat, a command line, a synced file, or Git. After use, clear it with `unset AUTCLIP_BRIDGE_SECRET`.

Run:

```sh
python3 bridge/agent/agent.py --once
python3 bridge/agent/agent.py
```

The live agent can only connect after the matching Worker revision and D1 migration `0005_allow_ubuntu_agent_actions.sql` have been deployed with explicit approval. Do not attempt a live connection before that step.

The one-shot mode checks connectivity and handles at most one task. The
continuous mode polls every 15 seconds by default. It sends a lease heartbeat
while a test suite runs.

## Queue tasks

Create tasks through the authenticated Bridge API:

- `{"action":"agent_diagnostics","payload":{}}`
- `{"action":"repo_status","payload":{}}`
- `{"action":"run_tests","payload":{"suite":"router"}}`

Allowed test suites: `all`, `router`, `harp`, `pipeline`, `cli`, `bridge`, `agent`.
Only use a suite after its dependencies are installed in the Ubuntu clone.
