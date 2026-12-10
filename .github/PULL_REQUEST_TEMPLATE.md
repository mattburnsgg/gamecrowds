## Summary

What this change does and why, in two or three sentences.

## Linked issue

Closes #

## Checklist

- [ ] `python -I -B -m unittest discover -s tests -v` passes in `oss/gamecrowds`
- [ ] `python -I -B tools/release.py verify <new candidate path> --wheels <wheel folder>` exits 0, or this change touches nothing that ships
- [ ] No API keys, client secrets, provider responses, local databases or private paths in the diff
- [ ] The parity checklists in `oss/gamecrowds/CONTRIBUTING.md` are done for any new MCP tool, provider or file
- [ ] Reader-facing Markdown has no semicolons and no em dashes
- [ ] I ran and checked this change myself, including any part an AI tool helped write
