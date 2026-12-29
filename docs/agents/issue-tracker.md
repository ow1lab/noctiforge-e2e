# Issue tracker: GitHub

Issues and specs live in GitHub Issues for `ow1lab/noctiforge-e2e`.
Use the `gh` CLI from this repo.

## Conventions

- Create: `gh issue create --title "..." --body-file <file>`.
- Read: `gh issue view <number> --json number,title,body,labels,comments`.
- List: `gh issue list --state open`, with appropriate label filters.
- Comment: `gh issue comment <number> --body "..."`.
- Apply labels: `gh issue edit <number> --add-label "..."`.
- Remove labels: `gh issue edit <number> --remove-label "..."`.
- Close: post an explanatory comment, then run `gh issue close <number>`.

Before the first issue creation in a session, verify the target with
`gh repo view --json nameWithOwner`. It must be `ow1lab/noctiforge-e2e`;
ask the user before writing to another repo.

## Parent issues and dependencies

Use native GitHub sub-issues and issue dependencies when supported by
the installed CLI/API.

If sub-issues are unavailable, add `Part of #<parent>` to the child body
and link the child in a task list in the parent.

If native dependencies are unavailable, add `Blocked by: #<n>, #<n>`
at the top of the dependent issue body. An issue is unblocked when
every blocker is closed.

## Pull requests as a triage surface

**PRs as a request surface: no.**

Set this flag to `yes` to include external PRs in the triage queue.

## Skill operations

- “Publish to the issue tracker”: create a GitHub issue.
- “Fetch the relevant ticket”: read the GitHub issue, including its comments.
