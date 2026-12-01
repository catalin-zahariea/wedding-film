# wedding-film

A Claude Code plugin for editing a wedding film in DaVinci Resolve 21 Studio through its Python API, from raw media to a delivered Highlight film, Trailer and full Ceremony.

Status: under construction. B0 skeleton and B1 knowledge (skill and references) are in; config, libraries and commands follow.

## Layout

```
.claude-plugin/marketplace.json   local marketplace (one plugin)
plugins/wedding-film/             the plugin
  .claude-plugin/plugin.json
  skills/wedding-film/SKILL.md    entry skill: ground rules, pipeline, modes, which reference to read
  references/                     shared knowledge: workflow, taste defaults, API quirks, methods, QC, manual steps, lessons
tools/privacy_check.py            run before every commit: no personal data from source weddings
research/                         source notes and transcript extracts (git-ignored, personal)
```

Install instructions and the "start a new wedding" guide are added in build phase B7.
