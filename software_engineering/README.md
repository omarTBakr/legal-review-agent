# User stories and diagrams

The Legal Review Agent in PlantUML. Every `.puml` has its rendered `.png` next to it. They describe the code as it is
now: change them in the same commit as the code.

The written documentation is in [`docs/`](../docs/README.md). What goes in which tier is in
[docs/architecture.md](../docs/architecture.md#the-three-tiers).

## Rendering

```bash
software_engineering/render.sh                                            # every diagram
software_engineering/render.sh 4_class_diagrams/data.puml                 # one of them
```

It needs `java` and graphviz (`dot`). The first run downloads PlantUML 1.2026.9, checked against its SHA-256, into
`.tools/`, which git ignores. Set `PLANTUML_JAR` to use a jar you already have. `_style.iuml` holds the shared look.

## 1. User stories

| Epic | Diagram |
| --- | --- |
| Reviewing contracts | [01_reviewing_contracts](1_user_stories/01_reviewing_contracts.png) |
| Projects and rounds | [02_projects_and_rounds](1_user_stories/02_projects_and_rounds.png) |
| Asking questions, typed or spoken | [03_asking_questions](1_user_stories/03_asking_questions.png) |
| Running and measuring the service | [04_running_the_service](1_user_stories/04_running_the_service.png) |

## 2. Use cases

| Scope | Diagram |
| --- | --- |
| **Whole system** | [system_overview](2_use_case_diagrams/system_overview.png) |
| Reviewing | [reviewing](2_use_case_diagrams/reviewing.png) |
| Projects | [projects](2_use_case_diagrams/projects.png) |
| Chat and voice | [chat_and_voice](2_use_case_diagrams/chat_and_voice.png) |
| Operations and evaluation | [operations](2_use_case_diagrams/operations.png) |

## 3. Sequences

| Flow | Diagram |
| --- | --- |
| **Whole system**, from a PDF to an answered question | [system_overview](3_sequence_diagrams/system_overview.png) |
| Submitting a review | [submit_a_review](3_sequence_diagrams/submit_a_review.png) |
| The review itself, with the wait for a person | [review_workflow](3_sequence_diagrams/review_workflow.png) |
| Signing in, and who may see what | [sign_in](3_sequence_diagrams/sign_in.png) |
| Asking the chat | [ask_the_chat](3_sequence_diagrams/ask_the_chat.png) |
| A spoken question and answer | [spoken_turn](3_sequence_diagrams/spoken_turn.png) |

## 4. Classes

`<<module>>` marks a file of functions; most of this code is functions, not classes. The whole-system
diagram has every dependency between the packages of `business` and `data`; the others show the main ones.

| Scope | Diagram |
| --- | --- |
| **Whole system**, the packages of each tier | [system_overview](4_class_diagrams/system_overview.png) |
| `presentation` | [presentation](4_class_diagrams/presentation.png) |
| `business` | [business](4_class_diagrams/business.png) |
| `data` | [data](4_class_diagrams/data.png) |
| `shared` | [shared](4_class_diagrams/shared.png) |
