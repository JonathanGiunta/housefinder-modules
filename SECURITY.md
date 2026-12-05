# Security policy

## Reporting a vulnerability

Please **do not** open a public issue for a security problem.

Report it privately to the maintainer (see the GitHub profile / repository
owner) with:

- a description of the issue;
- the affected module and version;
- steps to reproduce;
- any proof-of-concept files.

You will get an acknowledgement as soon as possible. Please allow time for a
fix and a coordinated release before disclosing the issue.

## Scope

This repository publishes signed adapter modules. Relevant security issues
include:

- a manifest that verifies with the wrong key;
- a way to make the app load an unsigned or tampered module;
- a module that escapes the intended adapter API or steals user data;
- a leaked or misused signing key;
- a malicious module published under this repository.

## Key compromise

If the private signing key is compromised:

1. Revoke affected module versions in `revoked.json`.
2. Generate a new key pair with `scripts/generate_keys.py --force`.
3. Update the `MODULE_SIGNING_KEY` GitHub secret and
   `keys/housefinder-modules.pub`.
4. Ship a HouseFinder release that embeds the new public key.
5. Publish a new signed manifest.

Old manifests signed with the compromised key must no longer be trusted once
the app update is available.
