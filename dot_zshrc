# --- options ---
setopt autocd
setopt interactivecomments
unsetopt FLOW_CONTROL # free ^S for forward history search (disable XON/XOFF flow control)

# --- history ---
setopt EXTENDED_HISTORY
setopt INC_APPEND_HISTORY
HISTSIZE=10000000
SAVEHIST=10000000

# --- completion ---
# fpath changes go above compinit. Call compinit only once: it's slow.
typeset -U path fpath
fpath=($HOME/.docker/completions $fpath)
autoload -Uz compinit && compinit

# --- machine-specific, untracked ---
[[ -f ~/.zshrc_work ]] && source ~/.zshrc_work
[[ -f ~/.zshrc_personal ]] && source ~/.zshrc_personal

# --- aliases ---
alias ls='ls --color'
alias less='less -i'
alias e='emacs -nw'
alias k='kubectl'
alias s='kitten ssh'

alias gst='git status'
alias glg='git log-pretty'
alias gpl='git pull'
alias gcm='git commit'
alias gsw='git switch'
alias gad='git add'

# https://www.atlassian.com/git/tutorials/dotfiles
alias cfg='/usr/bin/git --git-dir=$HOME/.cfg/ --work-tree=$HOME'

# Some utils return tokens with `0a`, newline character at the end. This is inconvenient
# Solution taken from here: https://stackoverflow.com/questions/3482289/easiest-way-to-strip-newline-character-from-input-string-in-pasteboard
# Note: for this to work on MacOS, `coreutils` are required to get GNU version of `head` which does not complain about `-c -1`
alias copy='ghead -c -1 | pbcopy'

# --- functions ---
jwt-decode() {
  jq -R 'split(".") |.[0:2] | map(@base64d) | map(fromjson)' <<< $1
}

# --- node ---
# Default node goes on PATH right away; nvm itself (slow) loads on first `nvm` call.
# The default alias must be a full version: `nvm alias default v22.19.0`, not `22` or `lts/*`.
export NVM_DIR="$HOME/.nvm"
if [[ -s $NVM_DIR/nvm.sh ]]; then
  path=(${NVM_BIN:-$NVM_DIR/versions/node/$(<$NVM_DIR/alias/default)/bin} $path)
  nvm() {
    unfunction nvm
    source "$NVM_DIR/nvm.sh" --no-use
    source "$NVM_DIR/bash_completion"
    nvm "$@"
  }
fi

# --- atuin ---
# Private history filters: merges untracked regexes into the public atuin config.
# Setup:
#   1. mkdir -p ~/.config/atuin-local
#   2. echo '.config/atuin-local/' >> ~/.cfg/info/exclude    # keep it out of the public repo
#   3. create ~/.config/atuin-local/filters, one regex per line, single-quoted, trailing comma:
#        'some-private-host',
#        'internal-tool .*--token',
#   4. exec zsh
# Requires a line that is exactly `history_filter = [` in ~/.config/atuin/config.toml, above any [section].
# Don't edit ~/.config/atuin-local/config.toml, it is regenerated on every shell start.
if [[ -f ~/.config/atuin-local/filters ]]; then
  export ATUIN_CONFIG_DIR=~/.config/atuin-local
  sed "/^history_filter = \[/r $ATUIN_CONFIG_DIR/filters" ~/.config/atuin/config.toml >| $ATUIN_CONFIG_DIR/config.toml
fi

eval "$(atuin init zsh)"

# --- prompt ---
[[ $TERM != dumb ]] && eval "$(starship init zsh)"

# --- title ---
# directory at the prompt, command name while running
if [[ $TERM != dumb ]]; then
  autoload -Uz add-zsh-hook
  _title_precmd() { print -Pn '\e]2;%~\a' }
  _title_preexec() { print -rn -- $'\e]2;'"${1[(w)1]}"$'\a' }
  add-zsh-hook precmd _title_precmd
  add-zsh-hook preexec _title_preexec
fi
