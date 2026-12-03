#!/bin/bash
# Shared SSH setup for the deployment and DEV test workflows; source it, do not run it.
# Callers own the agent lifetime: install their EXIT trap before calling ssh_agent_load_key.

# Start ssh-agent in the calling shell and load SSH_PRIVATE_KEY without carriage returns.
# $1: error text for the GitHub Actions annotation when the key cannot be loaded.
ssh_agent_load_key() {
  local error_message="$1"
  local agent_environment
  agent_environment="$(ssh-agent -s)"
  eval "$agent_environment" > /dev/null
  if ! printf '%s\n' "$SSH_PRIVATE_KEY" | tr -d '\r' | ssh-add - > /dev/null 2>&1; then
    echo "::error::$error_message"
    return 1
  fi
}

# Record one trusted host line with ~/.ssh at mode 700 and known_hosts at mode 644.
# $1: host line in known_hosts format.
ssh_trust_host() {
  mkdir -p "$HOME/.ssh"
  chmod 700 "$HOME/.ssh"
  printf '%s\n' "$1" >> "$HOME/.ssh/known_hosts"
  chmod 644 "$HOME/.ssh/known_hosts"
}
