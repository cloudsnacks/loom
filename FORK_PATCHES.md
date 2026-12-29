# Fork patches

`cloudsnacks/loom` is a fork of [awslabs/loom](https://github.com/awslabs/loom). It stays as
close to upstream as it can and carries only the seams Kattle needs: the backend interface,
plugin loading, a frontend extension registry, branding from configuration and additive
database columns. Everything else lives in
[cloudsnacks/kattle](https://github.com/cloudsnacks/kattle), which references this fork at a
pinned commit. The design is `docs/design/0001-kattle.md` in that repository.

## Rules

- Change an upstream file only at a seam, and list it below with why.
- New code goes in new files.
- Database changes are additive: nullable columns and new tables, so upstream migrations keep
  applying.
- Every upstream file changed here carries a notice at its top that it was modified by
  cloudsnacks (Apache-2.0 section 4(b)).
- Each seam is written so it can be offered upstream as it is.

## Syncing with upstream

`.github/workflows/upstream-sync.yml` runs every Monday, and by hand. When `awslabs/loom` `main` has something new, it
merges that into a branch `sync/<date>`, opens a pull request and runs Loom's tests on it. The outcome is the commit's
status `tests`. If the merge conflicts, the pull request has upstream's commit as it is and names the files, and the run
fails: merge `main` into that branch and resolve them there. While a pull request from a `sync/` branch is open, no other
is offered.

If upstream adds or changes a file in `.github/workflows`, GitHub refuses the push, since a workflow's token may not do that.
The run fails and says so: make that merge by hand, and look at what the new workflow does.

A person merges every sync, with a merge commit. We never rebase or squash one: upstream's history would be lost, and the
next sync would meet the same changes again. After the merge, look at which issues and pull requests of this repository it
closed, and reopen them: GitHub reads "Closes #21" in one of upstream's commits as our number 21.

GitHub stops a schedule after 60 days without activity in the repository. The workflow's page then has a button to start it again.

## Patched upstream files

| File | Why | Offered upstream |
|---|---|---|
| `NOTICE` | Adds the cloudsnacks line for this fork | n/a |
| `.gitignore` | `.github/` is not ignored: the fork has workflows there (`tests.yml`, `upstream-sync.yml`) | n/a |
| `backend/app/models/agent.py` | `backend` and `backend_ref` columns: which backend an agent runs on, and its reference there | Yes, with `app/backends/` |
| `backend/app/db.py` | The two columns in `_migrate_add_columns`, so existing databases get them (`backend` defaults to `agentcore`). `init_db` writes the tag profiles named in `LOOM_TAG_PROFILES` (`services/tag_profiles_config.py`) and seeds the demo profiles only when none are named | Yes, with `app/backends/` |
| `backend/app/db.py` | On Postgres, a column is added with a lock timeout of one second and tried again, so a new version that starts while an older one serves can't stop both. Tests in `backend/tests/test_postgres_migration.py`; `test_rds.py` leaves the timeout's statement out of what it checks | Yes, on its own |
| `backend/app/main.py` | Registers `routers/backends.py` (`GET /api/backends`, `GET /api/agents/{id}/backend`), includes router plugins from the `loom.routers` entry point group after Loom's own routers, and applies the identity provider named in the environment at startup (`services/idp_config.py`), and registers `routers/registry_events.py` | Yes, with `app/backends/`, `app/plugins.py`, `services/idp_config.py` and `services/registry_db.py` |
| `frontend/src/App.tsx` | Both sign-out buttons call `logoutIdP`, so signing out ends the provider's session too (for Okta and Entra ID as well). After the sign-in callback the stored return path is followed only as a path on this site (`lib/oidcAutoSignIn.ts`) | Yes, with `AuthContext.tsx` |
| `frontend/src/pages/AgentListPage.tsx` | When another backend is registered, the new-agent chooser offers it and opens `BackendAgentForm`. "Add Agent" opens with the installation's default backend (`LOOM_DEFAULT_BACKEND`): its form when that is not AgentCore, with the others offered beside it | Yes, with `app/backends/` |
| `frontend/src/pages/AgentDetailPage.tsx` | Reads the agent's backend and disables the Evaluations tab, with the reason, when the backend lacks that capability. For an agent on another backend the details show the backend's name instead of AgentCore's region and account, and no AgentCore integration section (endpoint, IAM) | Yes, with `app/backends/` |
| `frontend/src/pages/{Login,Chat,Registry,CostDashboard,Catalog}Page.tsx` (the catalog also shows the registry's history at its end, for admins, where the registry keeps one), `frontend/src/components/{AgentCard,MemoryManagementPanel,IdentityProviderPanel,GuardrailDefaultSettings}.tsx`, `frontend/src/hooks/useAgents.ts` (which also polls an agent on another backend while it is created), `frontend/src/i18n/locales/{en,ja}.json` | The product name and logo shown to the user come from branding instead of the literal "Loom" | Yes, with `src/extensions/` |
| `frontend/src/contexts/AuthContext.tsx` | `logout` tells the extensions that the user signs out (`onSignOut`), on both sign-out buttons, on "Sign in as a different user" and when the login provider is switched. With no identity provider configured, the user carries the super-admin groups the backend already assumes for the local-dev bypass, so agents with a `loom:group` tag can be invoked For a generic OIDC provider (not Okta or Entra ID): a public client refreshes its tokens at the provider instead of ending the session when the access token expires, and "Sign in as a different user" goes to the provider's `end_session_endpoint`. One refresh runs at a time, for the timer and every request that got a 401, because a provider that rotates refresh tokens ends the session at the second use of one; only its refusal ends the session, not a missing answer, and then the tab tries `prompt=none` before it shows the login page. The refresh timer reads the current config and is forgotten when cleared, so it is set again under React StrictMode. The flag that makes the next sign-in send `prompt=login` is kept in localStorage, so a new tab asks too. A tab that loads without a session goes to the provider by itself, once, with `prompt=none` (`lib/oidcAutoSignIn.ts`): while the provider still has the person's session it sends them straight back signed in; its error answer (`login_required`, say) forgets the pending sign-in and shows the login page where the person was. Not after a sign-out, when the flag above is set; the loading screen stays while the tab is on its way | Yes |
| `frontend/src/api/auth.ts` | Reads the `prompt=login` flag from localStorage, where `AuthContext.tsx` now keeps it. `startOIDCLogin` takes an option for `prompt=none`, records the page the person was on (with its query) as where the callback returns to, never one of the `/oauth/` paths, and `forgetPendingOIDCLogin` drops a pending sign-in | Yes, with `AuthContext.tsx` |
| `frontend/src/api/types.ts` | `AgentResponse.source` can be `"backend"` | Yes, with `app/backends/` |
| `frontend/src/index.css` | Defines `destructive-foreground`, which the badge on the Evaluations tab, the button that cancels a queued chat message and the registry's rejected step use for text on red: undefined, it stayed dark | Yes, on its own |
| `backend/app/routers/invocations.py` | Invokes and resumes agents through `backend_for(agent).invoke` instead of `invoke_agent`, `invoke_harness_stream` and `resume_harness_stream` | Yes, with `app/backends/` |
| `backend/app/routers/agents.py` | Creates, updates, reads and deletes runtimes and harnesses through the agent's backend (`deploy`, `update`, `status`, `delete`) instead of `create_runtime`, `update_runtime`, `get_runtime`, `delete_runtime` and the harness equivalents. The preparation around those calls (IAM, artifacts, credential providers, endpoints) and the delete poll in `_delete_agent_background` are unchanged | Yes, with `app/backends/` |
| `backend/app/routers/agents.py`, `backend/app/routers/invocations.py` | Hand over to `app/backends/agents.py` when an agent's backend is not AgentCore: at the top of create (the request gains `backend` and `backend_options`), status, refresh and delete, and at the invoke dispatch. The agent response lists no deprecated models for such an agent: its backend names its own models. `GET /api/agents/{id}/integration` answers 404 for such an agent, since what it builds is AgentCore's endpoint, IAM policy and region | Yes, with `app/backends/` |
| `backend/app/routers/evaluations.py` | Test-case runs invoke the agent through its backend | Yes, with `app/backends/` |
| `backend/app/routers/evaluations.py`, `backend/app/models/evaluation.py`, `backend/app/db.py` | An agent on another backend with the capability `evaluations` is evaluated by that backend (`app/backends/evaluations.py`): each route hands over at its top, and AgentCore's path is as it was. New: `GET .../evaluations/setup` (who scores, the agent's tools, what to agree to before a run), `POST .../evaluations/suggest` (drafts of test cases, where the backend writes them), the columns `evaluation_test_cases.expected_tools` and `evaluation_runs.started_by`. `PUT .../runs/{id}/verdict` keeps a person's own verdict of an answer beside the scores (`person_verdict`, `_by`, `_at`) | Yes, with `app/backends/` |
| `frontend/src/components/{EvaluationTestCases,EvaluationRail}.tsx`, `frontend/src/pages/AgentDetailPage.tsx`, `frontend/src/api/{evaluations,types}.ts`, `frontend/src/lib/evaluations.ts` | For an agent that another backend evaluates: a run passes when every score reaches the threshold (AgentCore's by the average), its evaluators by name, a field for the expected tools, the agent's own models, a question before a run where the backend wants one, a person's own verdict beside the judge's, suggested test cases to check and keep, and no batch jobs, CloudWatch links or live traffic it doesn't have. It uses plain words for such an agent (Question, Right answer, Checks). When the backend can't name its checks, the page says so and still shows what was scored. For everyone: a narrow table of test cases leaves out two columns instead of the result, scores fit the box, and buttons wrap | Yes, with `app/backends/` |
| `backend/tests/test_invocations.py`, `test_evaluations.py`, `test_auth.py`, `test_guardrails.py`, `test_model_selection.py`, `test_approval_tool_input.py`, `test_browser_tool.py`, `test_caller_tools.py`, `test_run_limits.py`, `test_token_usage.py` | Patch targets only: the routers no longer import `invoke_agent` or `invoke_harness_stream`, so the mocks patch `app.backends.agentcore.agentcore_service` and `harness_service`. A made-up agent in a test names its backend (`backend="agentcore"`), and has a `harness_id` only when it is a managed one. A new upstream test that patches the old router names fails with `AttributeError`; retarget it the same way | Yes, with `app/backends/` |
| `test_agents_deploy.py`, `test_browser_tool.py`, `test_guardrails.py`, `test_harness.py`, `test_redeploy_provider.py`, `test_run_limits.py`, `test_tags.py` in `backend/tests/` | Patch targets only, for the lifecycle calls: `app.routers.agents.create_runtime` and friends became `app.backends.agentcore.deployment_service.*` and `harness_service.*` | Yes, with `app/backends/` |
| `backend/app/models/agent.py`, `services/cost_breakdown.py`, `routers/{agents,costs,invocations,backends}.py`; `frontend/src/pages/{SecurityAdmin,CostDashboard,Chat,Catalog}Page.tsx`, `frontend/src/components/AgentCard.tsx`, `frontend/src/api/{types,backends}.ts` | Usage limits, the cost breakdown and "My usage" are for agents whose backend reports usage (`Capability.USAGE`, which AgentCore has). They are shown where such an agent exists or the backend offered first reports usage (`GET /api/backends/usage`). AgentCore's CPU and memory rates are applied to AgentCore's agents only: a run on another backend has no such cost, and the cost page shows a dash for an agent without a price | Yes, with `app/backends/` |
| `backend/app/services/oidc.py`, `models/identity_provider.py`, `db.py`, `routers/identity_providers.py`, `routers/auth.py` | The provider's `end_session_endpoint` is read from discovery (https only), kept on the provider row and served by `GET /api/auth/config`, so the frontend can end the provider's session on sign-out | Yes, on its own |
| `backend/tests/test_identity_providers.py` | Tests for the above and for ES256 (`TestES256Validation`) | Yes, with `services/oidc.py` and `services/jwt_validator.py` |
| `backend/app/services/net_guard.py` | `LOOM_INTERNAL_IDP_HOSTS`: host names of identity providers inside the network. For these the strict level (`safe_get`, `safe_post`) skips the address check; https and the pinned connection stay. A self-hosted install's provider is often on a private address. Also: a port in the URL is sent in the `Host` header of a pinned request, since a provider that builds its discovery document from `Host` otherwise names the wrong port | Yes, on its own |
| `backend/app/services/jwt_validator.py` | Accepts ES256 next to RS256. The algorithm follows from the published key's type (`EC` on P-256, otherwise RSA), not from the token's header. Kanidm signs with ES256 by default | Yes, on its own |
| `backend/tests/test_litellm_ssrf.py` | One assertion expects the port in `Host` | Yes, with `services/net_guard.py` |
| `backend/tests/test_net_guard.py` | Tests for the above (`TestInternalIdpHosts`) | Yes, with `services/net_guard.py` |
| `backend/app/dependencies/auth.py` | When the access token of an external provider lacks the group claim or a user name (`preferred_username`, `email`, `name`), they come from its userinfo endpoint (`services/userinfo.py`). Kanidm puts both in the ID token and userinfo only; a provider whose access tokens carry them, Cognito included, is unchanged | Yes, with `services/userinfo.py` |
| `backend/app/services/registry.py` | `get_registry_client` and `configure_registry` return the database registry when `LOOM_REGISTRY=database` | Yes, with `services/registry_db.py` |
| `backend/app/routers/registry.py` | A router dependency that notes who is making the request, for the database registry's audit trail | Yes, with `services/registry_db.py` |
| `backend/app/models/__init__.py` | Imports the registry record models, so their tables are created | Yes, with `services/registry_db.py` |
| `backend/requirements.txt` | Adds `psycopg[binary]` next to `psycopg2-binary`. SQLAlchemy 2.1 maps a bare `postgresql://` URL to psycopg 3, so without it the backend exits at import unless the URL names `+psycopg2` | Yes, on its own |
| `backend/app/routers/admin.py`, `backend/tests/test_admin_audit.py` | An audit entry's user is the signed-in one and its time the server's; what the body says of them is ignored, so the console needs no change. Its texts are one line of at most 200 characters, and a page view lasts at most a day | Yes, on its own |
| `backend/app/main.py`, `backend/README.md` | `/api/docs`, `/api/redoc` and `/api/openapi.json` are served only with `LOOM_API_DOCS=true` | Yes, on its own |
| `backend/app/routers/auth.py` | `POST /api/auth/token` gives its database connection back before it asks the provider, and at most 10 exchanges wait for the provider at once; the next is answered 429. The provider's answer is escaped and cut in the log | Yes, on its own |
| `backend/app/routers/auth.py`, `frontend/src/contexts/AuthContext.tsx`, `backend/tests/test_auth.py`, `backend/README.md`, `frontend/README.md`, `frontend/SPECIFICATIONS.md` | `GET /api/auth/config` names the Cognito app client (`LOOM_COGNITO_USER_CLIENT_ID`), and the frontend signs in with it, so one build serves any user pool. Without one the frontend uses its build's `VITE_COGNITO_USER_CLIENT_ID`, as upstream does | Yes, on its own |
| `backend/app/services/jwt_validator.py`, `backend/app/dependencies/auth.py`, `frontend/src/contexts/AuthContext.tsx`, `frontend/src/lib/oidcSession.ts` | A Cognito user pool can be the OIDC provider, with its own sign-in pages. Its access token has no `aud`, so for a Cognito issuer the token has to be an access token (`token_use`) whose `client_id` is the configured client; nothing changes for another issuer. The person's name is Cognito's `username`, as on Loom's own sign-in page. Signing out goes to the pool's `/logout` with `logout_uri`. Tests in `backend/tests/test_cognito_hosted_pages.py` and `frontend/tests/oidcSession.test.ts` | Yes, on its own |
| `frontend/src/contexts/AuthContext.tsx`, `frontend/src/api/auth.ts` | Loom's own Cognito sign-in refreshes its tokens the way the generic provider's does: once at a time, and only Cognito's refusal ends the session, not a missing network or too many requests | Yes, on its own |
| `backend/app/dependencies/auth.py` | Why a token was refused is escaped and cut in the log, since the reason can repeat what the token says | Yes, on its own |
| `backend/app/services/net_guard.py`, `backend/tests/test_net_guard.py` | `guarded_get` and `guarded_post` follow a redirect only on the same scheme, host and port. A registered server that redirects elsewhere has to be registered at that address | Yes, on its own |

## Found in upstream and left as it is

Faults that we could offer a fix for:

- The Evaluations tab's list of earlier runs marks every finished run without errors PASS, even one whose score is below the threshold (`EarlierRunsList` in `frontend/src/components/EvaluationTestCases.tsx`).

## New files

| File | What it is |
|---|---|
| `backend/app/backends/` | The backend interface (`AgentBackend`, `Capabilities`, `BackendRef`, `AgentSpec`, `Deployment`, `InvokeRequest`, `Pause` with `ResumeRequest` for a turn that waits for a person, and `OptionField` with `OptionChoice` for options the create form should ask for, as text or as something to choose, tick or switch on; `options.py` checks what was chosen before the backend is called), the registry with `loom.backends` entry point plugins and `LOOM_DEFAULT_BACKEND` (the backend a new agent is offered first; an agent or request that names no backend is still AgentCore), and the AgentCore backend over the existing services |
| `backend/app/routers/backends.py` | Lists backends and an agent's backend with their capabilities, option fields and the models a backend offers (`models()`) |
| `backend/tests/test_backends.py` | Tests for all of the above |
| `backend/app/backends/usage.py`, `frontend/src/hooks/useUsageInUse.ts` | Which agents report usage, which are priced at AgentCore's rates, and whether the usage pages are shown |
| `backend/app/plugins.py` | Loads router plugins from the `loom.routers` entry point group |
| `backend/tests/test_plugins.py` | Tests for router plugins |
| `frontend/src/extensions/registry.ts` | What a build with a shell of its own tells Loom's pages: the product's name and logo, and what to do when the user signs out |
| `frontend/tests/extensions.test.ts` | Tests for the registry |
| `frontend/src/lib/oidcAutoSignIn.ts` | The rules of the automatic sign-in: when a tab tries by itself (no session, no callback in the URL, not twice, not after a sign-out) and where the round trip comes back to, which is only ever a path on this site, checked when recorded and when read |
| `frontend/tests/oidcAutoSignIn.test.ts` | Tests for `lib/oidcAutoSignIn.ts` |
| `frontend/src/lib/backends.ts`, `frontend/src/api/backends.ts` | Backends and their capabilities, which one "Add Agent" leads with, and the create request for an agent on a backend other than AgentCore |
| `frontend/src/components/BackendAgentForm.tsx` | The form that creates an agent on a backend other than AgentCore, with a field for each option the backend asks for (text, a choice of one or several with a line on each, or a switch) and a choice of the models it lists |
| `frontend/tests/backends.test.ts` | Tests for `lib/backends.ts` |
| `backend/app/backends/agents.py` | Create, status, delete and invoke for an agent on a backend other than AgentCore, through `AgentBackend` only. A `pause` chunk is put to the person through Loom's approval and elicitation events, and the turn continues with `AgentBackend.resume`. With a registry configured, an agent that becomes ready gets a draft record there, as an AgentCore agent does when it deploys, and loses it when deleted |
| `backend/app/backends/evaluations.py` | `EvaluationBackend`, what a backend with the capability `evaluations` offers (`evaluators`, `start_evaluations`, `stop_evaluations`, and `tools`, `before_run` and `suggest_test_cases` if it likes), and what its worker calls: `report_run`, `waiting_runs`, `begin_invocation`, `finish_invocation`, `forget_runs` |
| `backend/tests/test_backend_evaluations.py` | Tests for the above and its routes, against a backend that keeps what it is given |
| `frontend/src/components/SuggestTestCases.tsx` | Drafts of test cases that a model wrote, to check, change and keep |
| `frontend/src/components/ExpectedTools.tsx` | The field for the tools an agent should use, for both forms |
| `frontend/tests/evaluations.test.ts` | Tests for what a run passes by |
| `backend/tests/test_backend_agents.py` | Tests for the above, against a recording backend |
| `backend/app/services/idp_config.py` | The login identity provider from the environment, for an installation nobody can sign in to yet: `LOOM_OIDC_ISSUER_URL` and `LOOM_OIDC_CLIENT_ID` (a public client), with `LOOM_OIDC_NAME`, `LOOM_OIDC_PROVIDER_TYPE`, `LOOM_OIDC_SCOPES`, `LOOM_OIDC_AUDIENCE`, `LOOM_OIDC_GROUP_CLAIM` and `LOOM_OIDC_GROUP_MAPPINGS` (JSON), and `LOOM_OIDC_END_SESSION_ENDPOINT` for a provider whose discovery names no `end_session_endpoint` (Kanidm: `https://<host>/ui/logout`). It is written to `identity_providers` and made active at every start; a provider that is configured but cannot be discovered on a first start stops startup |
| `backend/tests/test_idp_config.py` | Tests for the above |
| `backend/app/services/registry_db.py`, `backend/app/models/registry_record.py` | The registry in Loom's own database, for an installation without AWS Agent Registry (`LOOM_REGISTRY=database`): `DatabaseRegistryClient` answers `RegistryClient`'s calls with the same dictionaries and botocore errors, keeps the lifecycle (draft, submit, approve or reject, deprecate) and writes every change to `registry_record_events` with who made it |
| `backend/app/routers/registry_events.py` | `GET /api/registry/events`: that audit trail |
| `backend/tests/test_registry_db.py` | Tests for the above, including the registry routes over the database registry |
| `backend/tests/test_postgres_driver.py` | A bare, a `+psycopg` and a `+psycopg2` URL each find their driver |
| `backend/app/services/tag_profiles_config.py` | Tag profiles from `LOOM_TAG_PROFILES` (JSON: profile name to tags), written at every start; each must have a value for every required tag. When set, the demo profiles `demo-user-1` to `demo-user-9` are not seeded and are removed |
| `backend/tests/test_tag_profiles_config.py` | Tests for the above |
| `frontend/src/components/RegistryHistory.tsx`, `frontend/src/lib/registryEvents.ts`, `frontend/src/api/registryEvents.ts` | The registry's audit trail as a table: when, which record, what, by whom and why. Renders nothing when there are no events, as with AWS Agent Registry |
| `frontend/tests/registryEvents.test.ts` | Tests for `lib/registryEvents.ts` |
| `backend/app/services/userinfo.py` | Reads the provider's `userinfo_endpoint` (https, from discovery) with the caller's access token, accepts the answer only for the token's own `sub`, and keeps it until the token expires. Any failure gives no claims: no groups, and the user name falls back to `sub` |
| `backend/tests/test_userinfo.py` | Tests for the above |
| `backend/tests/test_request_limits.py` | Tests for the code exchange, `LOOM_API_DOCS` and what a token leaves in the log |
