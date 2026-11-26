python := env_var_or_default("PYTHON", "python3")

_default:
    @just --list

# Test a fresh copy, mailbox adoption, and upgrades between Git tags.
test:
    {{quote(python)}} -m unittest discover -s tests -v
