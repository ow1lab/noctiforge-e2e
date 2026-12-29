# Domain Docs

This repo uses a single-context layout:
- `GLOSSARY.md` at the repo root.
- Architecture decision records in `docs/adr/`.

## Before exploring

Read `GLOSSARY.md` and ADRs relevant to the area being explored.

If these files do not exist, proceed silently. The domain-modeling
skill creates them lazily as terms and decisions are resolved.

## Use the glossary's vocabulary

Use defined domain terms in issue titles, proposals, hypotheses,
and test names. Respect any explicitly avoided synonyms.

If a needed concept is missing, reconsider whether it belongs to the
domain; note genuine gaps for domain-modeling.

## Flag ADR conflicts

If a proposal contradicts an existing ADR, identify the ADR and explain
why the decision is worth reopening rather than silently overriding it.
