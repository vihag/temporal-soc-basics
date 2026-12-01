# Roadmap

What a production version would add, in Temporal terms.

| Feature | Temporal construct | Why |
|---|---|---|
| **Versioning** | `workflow.patched("contain-before-file")` / Worker Versioning | Cases wait for hours. Changing the flow (e.g. a new containment step) must not break cases already in flight: patched code takes the new branch only for new executions. |
| **Child workflows** | `workflow.execute_child_workflow` | An intake workflow per Splunk search that starts one child `CaseWorkflow` per alert; containment as its own child with its own retries and history. |
| **Continue-as-new** | `workflow.continue_as_new` | A long-lived intake or "shift" workflow keeps its history small by restarting itself with its state carried over. |
| **Schedules** | Temporal Schedules | A shift report every 8 hours, or a nightly sweep, without cron. |
| Payload codec | Data converter with encryption | Alert data (hosts, users) encrypted before it reaches the Temporal server. |
| Real integrations | activities only | Swap the mocks for Splunk, an LLM provider and a SOAR; the workflow does not change. |
