# Demonstration · Aster Launch

Avery Vale, Jordan Finch, and Casey Rowan are fictional. Aster is a fictional pilot launch. Use a local isolated environment and Mailpit for these accounts. The deterministic fixture provider returns an example launch plan and selects an excerpt from the fictional handbook. It does not call a live AI provider. The application uses its ordinary registration, invitation, tenant authorization, approval, file processing, retrieval, and background job paths.

## Start the automated demo

Install the [project prerequisites](../README.md#install-and-run-locally), then install Python and browser test dependencies once.

```sh
cd backend
python3.13 -m venv .venv
.venv/bin/python -m pip install --upgrade 'pip>=26.2'
.venv/bin/python -m pip install -r requirements-dev.txt
cd ../frontend
npm ci
npx playwright install chromium
cd ..
bash scripts/demo.sh
```

Choose a demo-only password at the hidden prompt. The script uses a separate Docker project, a new PostgreSQL database, and loopback-only ports. It prints the workspace URL and the fictional sign-in emails after the scenario passes. Use these accounts in separate browser profiles or private windows to keep their sessions independent. The app is on port 3300 and [the local demo inbox](http://127.0.0.1:58026) is on port 58026. Stop the script with Ctrl+C. The Docker database and retained files stay available on this machine. Each launch creates a new workspace in a separate fixture database.

| Fictional person | Workspace role | Demonstration role |
| --- | --- | --- |
| Avery Vale | Owner | Registers the workspace, requests the plan and mitigation, uploads the handbook. |
| Jordan Finch | Manager | Independently reviews and approves the plan, then revises and approves the mitigation. |
| Casey Rowan | Member | Accepts the second invitation and appears in the fictional meeting notes. |

The seed creates **Aster pilot launch**, **Aster support handoff**, a three-task dependency chain, an independently approved mitigation, two private project documents, and two timestamped meeting transcripts. The automated run leaves the final state visible. You can repeat the workflow with a new workspace to demonstrate the transitions from an empty project list.

## Presentation script

| Step | Action | What to show |
| --- | --- | --- |
| 1 | Sign up as Avery and create **DEMO — Aster Launch** in Workspaces. | The new workspace has no projects. |
| 2 | Invite Jordan as **Manager** and Casey as **Member**. Register them separately and use each addressed Mailpit link to accept. | The Team page lists the three members and their roles. |
| 3 | Open **Projects → Plan with AI** and enter the messy brief below. In the fixture run, use December 7–11, 2026 and team size 3. | The planner collects delivery constraints separately from the free-text brief. |
| 4 | Generate the draft, change the project name to **Aster pilot launch**, and preview dependencies. | The draft contains a milestone, two tasks, criteria, risks, and assumptions. |
| 5 | Submit the draft and open the shared approval in Jordan's session. Approve the exact revision. | The project appears after execution. Avery has no approval control on their own request. |
| 6 | Inspect the two published tasks. Add **Record pilot launch decision** with **Review launch checklist** as its prerequisite. | The graph displays Prepare → Review → Record. Create **Aster support handoff** as a companion project if demonstrating multiple projects. |
| 7 | In **AI Insights**, select **Prepare launch checklist**, enter two workdays, and analyze impact. | This is a simulation. The saved task version does not change. |
| 8 | Inspect the critical path, downstream tasks, and blocked work. | The review and decision are blocked by the unfinished chain. |
| 9 | In **Agent Activity**, start the **Risk Agent** for Aster and check **Propose a mitigation task for approval**. | The agent creates a typed task proposal from project risk evidence. |
| 10 | Wait for **Waiting for approval**. | The workflow is paused at its checkpoint and the task list has no mitigation yet. |
| 11 | As Jordan, open the approval and revise the task title to **Confirm backup reviewer and publish rollback checklist**. Approve the new revision. | Saving a revision leaves the request pending. You can reject or request changes in a separate run to demonstrate the other outcomes. |
| 12 | Return to Agent Activity and wait for the worker to resume. | Approval drives resumption. The UI has no manual resume button. |
| 13 | Open the execution receipt and return to Tasks. | Exactly one mitigation task exists. The original dependencies and simulated dates remain as they were. |
| 14 | Upload the handbook as a TXT document. In **AI Assistant**, create an Aster project conversation and ask what the handbook requires before the release gate. | The answer quotes the handbook and opens a citation at line 1. |
| 15 | In **Agent Activity**, run the **Reporting Agent** for Aster. | The result reports committed completion and blockers. Scheduled reports are a separate surface under **Reports**. |

## Fictional source material

Brief:

> Launch Aster to the pilot group. The checklist is scattered across notes. Need a named verifier, rollback instructions, and a clear launch decision. Friday is hard. Support may not be ready. Finish the checklist before deciding whether to launch.

Save as `aster-deployment-handbook.txt`:

> The Aster deployment handbook requires the pilot lead to verify the rollback checklist before opening the release gate.

Save as `aster-support-runbook.txt`:

> The fictional support lead posts the handoff summary in the workspace.

Create **Aster readiness huddle** and **Aster handoff rehearsal** in Meetings. Upload this fictional source with processing consent in each.

```text
[00:08] We agreed that Casey would prepare the rollout notes.
[00:18] Avery will verify rollback readiness.
```

## Screenshots

![Aster dependency graph with three tasks and two blocked successors](screenshots/aster-dependency-impact.png)

![Assistant opens the cited first line of the demo deployment handbook](screenshots/aster-grounded-source.png)

The [Playwright scenario](../frontend/tests/demonstration.spec.ts) checks all stages in one workspace and uses separate browser contexts for the requester and reviewer.
