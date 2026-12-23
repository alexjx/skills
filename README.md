# Agent Skills

Reusable software development workflows for Codex, Claude Code, and other coding agents that support `SKILL.md`.

## Choose a skill

| Skill | When to use it |
| --- | --- |
| [commit](skills/commit/SKILL.md) | Review the working tree, stage related changes, and create an atomic conventional commit. |
| [team](skills/team/SKILL.md) | Coordinate a technical lead and coding workers across Herdr terminals, from design review through integration. |

For handoffs and implementation outside Team, we recommend Matt Pocock’s skills. Install them separately from [mattpocock/skills](https://github.com/mattpocock/skills).

- [handoff](https://github.com/mattpocock/skills/tree/main/skills/productivity/handoff) prepares a summary so a fresh session can continue the work.
- [implement](https://github.com/mattpocock/skills/tree/main/skills/engineering/implement) builds a feature or fixes an issue from a spec or ticket.
- [implement-spec](https://github.com/mattpocock/skills/tree/main/skills/engineering/implement-spec) coordinates subagents across a spec’s tickets and integrates their work on one branch.

## Install

Use the `skills` CLI with Node.js and `npx`. List the available skills first.

```sh
npx skills add https://github.com/alexjx/skills/tree/main/skills --list
```

Install one skill for Codex or Claude Code.

```sh
npx skills add https://github.com/alexjx/skills/tree/main/skills --agent codex --skill commit
npx skills add https://github.com/alexjx/skills/tree/main/skills --agent claude-code --skill commit
```

To install all skills in this repository, use `--skill '*'`. To use a skill once without installing it, run the following command.

```sh
npx skills use https://github.com/alexjx/skills/tree/main/skills --skill commit
```

## Working with Team

Choose `team` when you want separate coding sessions, a persistent work queue, and review before integration.

Team requires Herdr (`hc`) and `uv`. Start with an existing design and tickets, or use [Matt Pocock’s planning skills](https://github.com/mattpocock/skills) to fill in missing planning work. The lead gets an independent review of shared contracts, prepares detailed implementation briefs, and reviews and integrates the workers’ changes. The project’s tracker holds the specification and tickets. Team’s JSON queue tracks execution.

See the [design readiness guide](skills/team/references/design.md) and [job setup example](skills/team/references/job-schema.md#manifest).

## Local development

Each skill lives in `skills/<name>/SKILL.md`. From a checkout, point the CLI at `./skills` to keep generated agent state out of discovery.

```sh
npm run skills:list
npx skills add ./skills --agent codex --skill commit
```

Run the Team unit tests without a running Herdr instance.

```sh
uv run --no-project -m unittest discover -s skills/team/tests
```

The repository also includes Claude Code configurations for [code review](agents/code-review.md) and [document review](agents/document-review.md), plus an [example slash command](.claude/commands/example.md).
