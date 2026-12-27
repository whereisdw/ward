# Security Policy

## Supported Versions

Only the latest release of `ward` receives security updates. Older releases are not maintained or patched.

## Reporting a Vulnerability

Please report security vulnerabilities privately through GitHub Security Advisories:

https://github.com/whereisdw/ward/security/advisories/new

Do not open a public GitHub issue for suspected security vulnerabilities.

## What to Include (and Exclude)

- A brief description of the issue and its impact.
- Minimal reproduction steps using synthetic or redacted inputs.
- Affected version and platform details (for example, OS and install method).

**Do not attach real secrets, API keys, private keys, tokens, or raw session logs** to a vulnerability report.

## Scope Notes

`ward audit` is a read-only local scanner of Claude Code and Codex session logs. Reports about unmasked secrets in output, missed detections, or any unexpected write or network activity during an audit are welcome.
