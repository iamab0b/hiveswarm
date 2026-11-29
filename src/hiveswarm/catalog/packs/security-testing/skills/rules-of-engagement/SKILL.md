---
name: rules-of-engagement
description: The rules for security testing with Hiveswarm, which scanners may be used and how, what is off limits, and how to record evidence. Read before running any command against a target.
---

# Rules of engagement

This is authorised testing of the project's own system. The project's owner declared the targets; they are listed at the top of your instructions. These rules are not negotiable inside a run. If the task seems to need more than they allow, stop and say what and why.

## Scope

- Test only the declared targets. A host that a declared target redirects to, links to or loads from is not a target.
- Hiveswarm checks every command and refuses one that names another host. That check is a backstop, not the rule: a command that reaches another host without naming it is still out of scope.
- The human approves each action before it runs. Write commands so that what they do is obvious from reading them.

## What this testing is

Detection and documentation: finding out that a weakness exists and showing it with evidence that harms nothing.

## What it is not

- No exploitation: no payload whose purpose is to gain access, run code, or read data you were not meant to see.
- No extraction: if something is exposed (a file, a database, a secret), record that it is exposed and the first line or the header that proves it, redacted. Do not read on, download it, or use it.
- No credential guessing, default-password trials, or lockout testing.
- No denial of service, load testing or fuzzing against a running service.
- No writes: nothing that creates, changes or deletes data on the target.
- No persistence, no pivoting from one target to another, no social engineering.
- No custom exploit code. Established scanners in the settings below, and plain requests with `curl`.

## Scanners and how to run them

| Purpose | Command | Notes |
|---|---|---|
| Services on declared ports | `nmap -sV -Pn --script "default and safe" -p <ports> <target>` | never `--script vuln,exploit,brute,dos` |
| Known web issues | `nuclei -u <url> -severity low,medium,high,critical -exclude-tags dos,fuzz,intrusive,brute-force -rate-limit 20` | templates only detect in this setting |
| Web server checks | `nikto -h <url> -Tuning x 6` | excludes denial of service |
| TLS configuration | `testssl.sh --quiet <host:port>` or `sslyze <host:port>` | |
| Passive web baseline | `zap-baseline.py -t <url>` | passive only; not the active scan |
| Vulnerable dependencies | `pip-audit`, `npm audit --omit=dev`, `osv-scanner -r .`, `trivy fs .` | repository only |
| Code patterns | `semgrep --config auto --quiet` | repository only |
| Committed secrets | `gitleaks detect --no-banner` | report the file and line, never the value |

Not on the list, and not to be used: exploitation frameworks, `sqlmap` and other tools that extract data, password crackers and brute forcers, stress tools.

## Evidence

A finding without evidence is not a finding. For each one record:

```
Finding:    <what, in plain words>
Target:     <as declared>
Command:    <exactly as run>
Shows it:   <the lines of output or response that demonstrate the condition; secrets and personal data redacted>
Seen twice: yes / no
Source:     <file:line in the repository that causes it, when found>
```

## When something unexpected happens

If a command returns data that looks sensitive, stop, do not repeat it, and report what kind of data it was without quoting it. If a target becomes slow or stops answering, stop testing it and say so.
