# Modules 10–11: workflow and evaluation
Offline, synthetic demonstration only. No network, provider, external agents, tool integrations, secrets, arbitrary-code execution or persistent writes. `platform_modules.workflow_eval.demo()` is deterministic, JSON-serializable and uses fresh fixture state. Invoke `python -m unittest -v test_workflow_eval`.

| ID | Capability | Status | Scope |
|---|---|---|---|
| 073 | Workflow execution engine | partial | Executes bounded sequential traversal of a validated, forward-only DAG, not concurrent nodes or external AI operations. |
| 074 | Conditional branching | working | Boolean synthetic outcomes select the next node; missing input goes to clarification. |
| 075 | Tool registry | partial | Closed registry of five pure local fixture functions, no external adapters or arbitrary custom functions. |
| 076 | Tool authorization | simulated | Fixture permission scopes checked before each call, not authenticated identity or real tool argument policy. |
| 077 | Agent orchestration | planned | No agent planning, delegation, multi-agent execution or model-generated actions. |
| 078 | State and checkpoint management | partial | In-memory snapshot records next step and completed IDs; no persistence or resume protocol. |
| 079 | Human-in-the-loop | simulated | Pauses on a synthetic approval node; explicit Boolean simulates a review decision, cannot approve a real sensitive action. |
| 080 | Execution boundaries | partial | Graph size and step/call count limits (max 32 each); no provider token or wall-clock budgets. |
| 081 | Evaluation dataset registry | partial | Two bundled fixtures; the separate durable evaluation store now registers validated versioned JSON datasets locally. |
| 082 | Retrieval evaluation | partial | Unique-item precision and recall; undefined empty denominators return null. No ranking metric. |
| 083 | Generation evaluation | simulated | Exact-match against a synthetic expected response; not semantic relevance, fluency, or faithfulness measurement. |
| 084 | Claim verification | simulated | One literal pre-labeled claim matched to evidence; no extraction or semantic verification. |
| 085 | Citation validation | simulated | Every citation must be authorized, retrieved, and exactly match the literal claim; cited evidence must not be empty when answering. |
| 086 | Uncertainty and abstention | simulated | Evaluates expected abstention on insufficient evidence and workflow clarification of missing fixture inputs. No confidence calibration. |
| 087 | Evaluation engine | partial | Deterministic named assertions, pass/fail and first failed check; no external judges, custom evaluators or human review workflow. |
| 088 | Continuous regression testing | partial | The separate durable evaluation store compares recorded runs on the identical immutable dataset version, reports changed cases and an eligibility gate; no CI scheduler or automatic inference. |

The synthetic return policy permits review for requests within 14 days. A 10-day request pauses for human review; 21 days is ineligible; unknown input seeks clarification. An explicit simulated approval yields “eligible for human review,” never a refund. A missing scope or exhausted budget blocks. The baseline fixture passes both cases, while a candidate missing the return evidence and asserting 30 days fails the known case, dropping the aggregate pass rate from 100% to 50%. First failed check localizes the assertion category, not causal proof of the production failure.
