# Gmail Filters Template

Generate a private project for managing your Gmail rules and labels with YAML,
Git, and gmailctl. The generated project includes `just adopt`, `just plan`,
`just apply`, and `just update`.

## Create a project

Install Copier 9.19.1 or newer. Copy from a tagged checkout of this repository
or use its Git URL after publication.

```sh
copier copy --vcs-ref v1.0.0 /path/to/gmail-filters-template my-gmail-filters
cd my-gmail-filters
```

Use the generated README to connect your own account and adopt its filters.
The examples use reserved example addresses and stay outside the active rules
directory. Commit `.copier-answers.yml` with your configuration for future
updates. [Generated project guide](template/README.md.jinja)

## Maintain the template

The repository follows the layout in [github-iac](https://github.com/ammarlakis/github-iac).
Edit files under `template/` to change what Copier distributes. Keep CI, release
workflows, and their tests at the root. Put examples in `template/examples/`
so user rules remain in the generated project's `rules/` directory.

Install Git, Just, Python 3.12 or newer, and gmailctl v0.13.0. Use the release
checksums to verify the gmailctl binary. Put it on PATH or set `GMAILCTL` to
its absolute path. [gmailctl v0.13.0](https://github.com/mbrt/gmailctl/releases/tag/v0.13.0)

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt
just test
```

CI and local tests exercise Copier and gmailctl fixtures offline. A synthetic
mailbox supplies the data for connect, adopt, plan, and apply tests. The upgrade
test checks that user rules, labels, and account settings survive a tagged update.

## Cut a release

Install git-cliff and start from a clean checkout of the default branch.
Use Conventional Commits so git-cliff can group changes in the changelog.

```sh
just changelog
just test
```

Choose the next `vMAJOR.MINOR.PATCH` version, tag the tested commit, and push
the commit and tag together.

```sh
git tag -a v1.1.0 -m "Gmail Filters Template v1.1.0"
git push --atomic origin main v1.1.0
```

The tag workflow reruns the validation suite, then uses git-cliff to generate
the GitHub Release notes for that tag. Confirm the release with a fresh
`copier copy --vcs-ref` using the published tag and repository URL.

Copier uses Git tags for updates. Keep published tags stable and cut a new
version for fixes. [Copier updating guide](https://copier.readthedocs.io/en/stable/updating/)
