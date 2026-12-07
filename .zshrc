# --- settings ---
setopt autocd
autoload -U compinit; compinit

# --- sources ---
if [ -f $HOME/.zshrc_work ]; then
	source $HOME/.zshrc_work
fi

if [ -f $HOME/.zshrc_personal ]; then
	source $HOME/.zshrc_personal
fi

# --- aliases ---

alias ls='ls --color'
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

alias e='emacs -nw'
alias less='less -i'
alias k='kubectl'

alias s='kitten ssh'

# --- exports --- 
export NVM_DIR="$HOME/.nvm"
[ -s "$NVM_DIR/nvm.sh" ] && \. "$NVM_DIR/nvm.sh"
[ -s "$NVM_DIR/bash_completion" ] && \. "$NVM_DIR/bash_completion"  

# --- functions ---
jwt-decode() {
  jq -R 'split(".") |.[0:2] | map(@base64d) | map(fromjson)' <<< $1
}

# --- atuin: private history filters ---
# Merges untracked regexes into the public atuin config.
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

eval "$(starship init zsh)" 

# docker autocompletion
FPATH="$HOME/.docker/completions:$FPATH"
autoload -Uz compinit
compinit

# setopt

setopt EXTENDED_HISTORY
setopt HIST_APPEND
setopt INC_APPEND_HISTORY

HISTSIZE=10000000
SAVEHIST=10000000

setopt interactivecomments

# free ^S for forward history search (disable XON/XOFF flow control)
unsetopt FLOW_CONTROL
