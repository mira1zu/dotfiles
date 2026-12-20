# Dotfiles

Managed by chezmoi: source in `~/.local/share/chezmoi`, copied into `$HOME` by `chezmoi apply`. Edit with `chezmoi edit <file>`, or edit the live file and run `chezmoi re-add <file>` (doesn't work for `.tmpl` files).

- `chezmoi managed` lists everything tracked. Run `chezmoi diff` before `chezmoi apply`.
- Per-machine values live in `~/.config/chezmoi/chezmoi.toml`.

# Writing and implementing requirements

When writing requirements, in any document, use RFC 2119 keywords in caps, and only for the requirements themselves:

- MUST (REQUIRED, SHALL): an absolute requirement.
- MUST NOT (SHALL NOT): an absolute prohibition.
- SHOULD (RECOMMENDED): do it unless there is a valid reason not to, with the implications understood and weighed.
- SHOULD NOT (NOT RECOMMENDED): avoid it unless there is a valid reason to do it, weighed the same way.
- MAY (OPTIONAL): truly optional; leaving it out is not a gap.

Write with the first form; the ones in parentheses are synonyms you may encounter in existing documents.

Give each requirement an ID (R1, R2, ...), and each MUST / MUST NOT a concrete way to check it. Don't renumber existing IDs, since code, tests, and commits may refer to them. If a requirement can't be checked as written, make it specific or list it under open questions instead of guessing.

Write context, rationale, and plans in plain prose, so the keywords keep marking what is binding.

When implementing from written requirements, finish by listing each MUST / MUST NOT with how it was verified, and any SHOULD / SHOULD NOT you deviated from and why.
