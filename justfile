python := env_var_or_default("PYTHON", "python3")

_default:
    @just --list

# Test a fresh copy, mailbox adoption, and upgrades between Git tags.
test:
    {{quote(python)}} -m unittest discover -s tests -v

# Show the changelog from Git history, including unreleased changes.
changelog:
    git cliff --offline
