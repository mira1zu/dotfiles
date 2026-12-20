# Dotfiles

Managed by chezmoi: source in `~/.local/share/chezmoi`, copied into `$HOME` by `chezmoi apply`. Edit with `chezmoi edit <file>`, or edit the live file and run `chezmoi re-add <file>` (doesn't work for `.tmpl` files).

- `chezmoi managed` lists everything tracked. Run `chezmoi diff` before `chezmoi apply`.
- Per-machine values live in `~/.config/chezmoi/chezmoi.toml`.
