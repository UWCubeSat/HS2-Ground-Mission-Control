# Contributing

This page covers how to do changes. For setup and running Yamcs, see the [README](README.md).

## Getting set up

Follow the [Prerequisites](README.md#prerequisites) and [Setup](README.md#setup) sections of the README. **Build the patched MQTT plugin** before compiling, or the build will fail.

## Workflow

1. Branch off `master`. Name the branch `feature/short_description` or `fix/short_description`.
2. Make your change in small, atomic commits (see [Commits](#commits)).
3. Open a pull request into `master` and fill in the template.
4. Get at least one approval, then merge.

Keep each PR to one logical piece of work. Smaller PRs get reviewed faster.

## Commits

### Make commits atomic

Each commit should be one logical change that stands on its own:

- One purpose per commit. Don't mix a bug fix, a refactor, and a formatting pass.
- The project builds and the tests pass at every commit, so a bad change can be reverted or bisected cleanly.
- If you can't describe the commit in one short sentence, split it. `git add -p` lets you stage part of a file.

### (Try to) Write good messages

[Tim Pope's guidelines](https://tbaggery.com/2008/04/19/a-note-about-git-commit-messages.html) explains it pretty well:

- Subject line of about 50 characters or fewer, capitalized, with no trailing period.
- Imperative mood, as if giving a command: `Add UDP link to housekeeping docs`, not `Added` or `Adds`.
- A blank line after the subject.
- Body wrapped at about 72 columns, explaining what changed and why. The diff already shows how.

Example:

```
Fix duplicate CMD_NO_OP entry in housekeeping MDB

The command was defined in both hs2_mission.xml and the generated
commands.xml, which made Yamcs reject the second definition at
startup. Remove it from hs2_mission.xml, since commands.xml is the
source of truth.
```

## AI attribution

Don't attribute AI agents: no `Co-authored-by` trailers or credits for them in commits, PRs, or code.

- Strip or omit any `Co-authored-by` or assistant/agent lines before committing or opening a PR.
- Don't add comments or headers crediting AI tools or models in code or documentation.

## Naming conventions

Use `snake_case` for:

- Python files, functions, and variables (`mqtt_simulator.py`, `packet_id`)
- Other file names (`hs2_mission.xml`)
- Telemetry parameters (`temperature`, `voltage`)

Java code follows standard Java conventions. When you add to an existing XTCE file, match the names already in it.

## Before you open a PR

- Lint using Ruff:
 
  ```bash
  ruff check . # --fix
  ```

- Run the pipeline tests and confirm they pass:

  ```bash
  python -m pytest src/test/python/pipeline_testing/test_pipeline.py -v
  ```

- If you edited an XTCE file, validate it:

  ```bash
  python src/main/python/validate_xtce.py --input <path to file>
  ```

- Update the README if you changed a command or behavior.

## Generated files

`src/main/yamcs/commands/commands.xml` is generated from the F Prime dictionary and refreshed daily by the [Sync CDH Commands workflow](.github/workflows/sync-cdh-commands.yml). Don't edit it by hand. To change a command, change it in the flight software and let the workflow pick it up, or see [Regenerate the FlightComputer database](README.md#regenerate-the-flightcomputer-database) to run the converter yourself.

## Questions

Please don't hesitate to ask someone in the team.