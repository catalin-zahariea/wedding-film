# wedding-film

A Claude Code plugin for editing a wedding film in DaVinci Resolve 21 Studio through its Python API, from raw media to a delivered Highlight film, Trailer and full Ceremony.

Status: under construction. B0 skeleton, B1 knowledge (skill and references) and B2 config and environment check are in; libraries and commands follow.

## Layout

```
.claude-plugin/marketplace.json   local marketplace (one plugin)
plugins/wedding-film/             the plugin
  .claude-plugin/plugin.json
  skills/wedding-film/SKILL.md    entry skill: ground rules, pipeline, modes, which reference to read
  references/                     shared knowledge: workflow, taste defaults, API quirks, methods, QC, manual steps, lessons
  config/                         wedding.schema.json (defaults live here) and wedding.template.toml
  examples/example-wedding.toml   a filled-in config (first names, date, camera roles, offsets only)
  scripts/doctor.py               read-only environment and config check
  scripts/wf/                     shared library (standard library only where Resolve's Python imports it)
  tests/                          python -m unittest discover -s tests
  requirements.txt                analysis Python packages (never auto-installed)
tools/privacy_check.py            run before every commit: no personal data from source weddings
research/                         source notes and transcript extracts (git-ignored, personal)
```

## Check a machine and a config

```
python plugins/wedding-film/scripts/doctor.py --config <work folder>/wedding.toml
```

Install instructions and the "start a new wedding" guide are added in build phase B7.
