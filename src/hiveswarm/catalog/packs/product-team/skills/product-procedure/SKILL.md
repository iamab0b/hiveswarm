---
name: product-procedure
description: The order in which a product team works in Hiveswarm (requirements, design, task breakdown, build, test), who writes which document, and the templates for each. Read when you are one of the product-team specialists or a lead running them.
---

# From an idea to a build, in order

Each step produces one artifact, and the next step starts from that artifact and nothing else. A step that finds a problem with the one before it says so and stops; it does not work around it.

| Step | Specialist | Reads | Writes |
|---|---|---|---|
| 1 Requirements | `product-team/product-manager` | the request, the repository | page `Requirements: <product>`, the goal with its milestones |
| 2 Design | `product-team/architect` | the requirements page, the code | page `Design: <product>` |
| 3 Breakdown | `product-team/project-manager` | both pages | issues with `blocked_by`, page `Build plan: <product>` |
| 4 Build | your own coders (any agent) | one issue each | code and tests on a branch |
| 5 Test | `product-team/qa-engineer` | both pages, the merged code | tests, issues for what fails |

## For a lead running this

1. Create one issue per step for steps 1 to 3 and 5, each blocked by the one before, and hand them out with `hm_delegate(key, specialist="product-team/…")`.
2. After step 1, show the human the requirements page before you start step 2: `hm_mail("you", …)` with the page title and the open questions. A wrong requirement is cheapest to fix here.
3. Step 3 creates the build issues. Hand those to coders as they become ready (`hm_ready`), several at a time when they do not block each other.
4. Run step 5 when the P0 issues are merged, and again after its findings are fixed.
5. Post a goal update (`hm_goal_post`) when a milestone is reached.

## Templates

### Requirements page

```
# Requirements: <product>
## The idea
> <the request, quoted>
<one paragraph restating it>
## Goals
1. …
## User stories
- As a …, I want … so that …
## Requirement pool
| Priority | Requirement |
|---|---|
| P0 | … |
## What it is not
## Look and feel
## Open questions
- <question>: <options>; recommended: <one>
```

### Design page

````
# Design: <product>
## Approach
## File list
- `path/to/file`: what it holds
## Data structures and interfaces
```mermaid
classDiagram
    class Order { +int id +validate() bool }
```
## Call flow
```mermaid
sequenceDiagram
    Client->>API: POST /orders
```
## Decisions
## Unclear
````

### Build plan page

```
# Build plan: <product>
## Order
1. ORB-4 Project skeleton and configuration
2. ORB-5 Order model with validation (after ORB-4)
…
## Can run in parallel
- ORB-5, ORB-6
## Shared decisions
- Errors: …
```
