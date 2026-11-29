#!/usr/bin/env python3
"""Rebuild the catalog packs that are curated from ECC (https://github.com/affaan-m/ECC, MIT).

    python scripts/build-catalog.py /path/to/ECC

Copies the role cards and skills named below, unchanged, into src/hiveswarm/catalog/packs/<pack>/ and writes each
pack's pack.toml (a one-line summary of each specialist, which skills it uses, what kind of work it suits, a
suggested model). The two packs
written for Hiveswarm itself (security-testing, product-team) are not touched."""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACKS = ROOT / "src" / "hiveswarm" / "catalog" / "packs"

CURATED: dict[str, dict] = {
    "core": {
        "title": "Core engineering",
        "description": "Planning, architecture, review, tests, builds, refactoring, docs and performance: the specialists most projects want.",
        "specialists": {
            "planner": {"summary": "Breaks a feature or refactor into an ordered, checkable plan before any code is written.",
                        "roles": ["planning"], "skills": ["search-first"], "model": "opus"},
            "architect": {"summary": "Designs the system: structure, trade-offs and the decisions worth recording.",
                          "roles": ["architecture", "planning"], "skills": ["architecture-decision-records", "api-design", "backend-patterns"], "model": "opus"},
            "code-reviewer": {"summary": "Reviews a change for quality, security and maintainability.",
                              "roles": ["review"], "skills": ["coding-standards", "error-handling"], "model": "sonnet"},
            "silent-failure-hunter": {"summary": "Finds swallowed errors, bad fallbacks and failures that pass silently.",
                                      "roles": ["review"], "skills": ["error-handling"], "model": "sonnet"},
            "tdd-guide": {"title": "TDD guide", "summary": "Writes the tests first, then the code, and keeps coverage up.",
                          "roles": ["testing"], "skills": ["tdd-workflow", "verification-loop"], "model": "sonnet"},
            "e2e-runner": {"title": "End-to-end runner", "summary": "Writes, runs and maintains end-to-end browser tests.",
                           "roles": ["testing", "frontend"], "skills": ["e2e-testing"], "model": "sonnet"},
            "build-error-resolver": {"summary": "Gets a failing build or type check green with the smallest change.",
                                     "roles": ["build"], "skills": ["verification-loop"], "model": "sonnet"},
            "refactor-cleaner": {"summary": "Finds dead code and duplicates and removes them safely.",
                                 "roles": ["refactor"], "skills": ["coding-standards"], "model": "sonnet"},
            "code-simplifier": {"summary": "Simplifies recently changed code without changing what it does.",
                                "roles": ["refactor"], "skills": ["coding-standards"], "model": "sonnet"},
            "doc-updater": {"summary": "Brings READMEs, guides and code maps up to date with the code.",
                            "roles": ["docs"], "skills": [], "model": "haiku"},
            "performance-optimizer": {"summary": "Finds bottlenecks and makes slow code, bundles and renders faster.",
                                      "roles": ["performance"], "skills": ["backend-patterns", "frontend-patterns"], "model": "sonnet"},
            "database-reviewer": {"summary": "Reviews PostgreSQL schemas, migrations and queries for speed and safety.",
                                  "roles": ["data", "review"], "skills": ["postgres-patterns", "database-migrations"], "model": "sonnet"},
        },
    },
    "languages": {
        "title": "Languages",
        "description": "Reviewers and build fixers that know one language well: Python, TypeScript, React, Go, Rust, Java, C++.",
        "specialists": {
            "python-reviewer": {"summary": "Reviews Python for idiom, type hints, security and performance.",
                                "roles": ["review", "backend"], "skills": ["python-patterns", "python-testing"], "model": "sonnet"},
            "typescript-reviewer": {"title": "TypeScript reviewer", "summary": "Reviews TypeScript and JavaScript for type safety and async correctness.",
                                    "roles": ["review", "frontend", "backend"], "skills": ["typescript-patterns"], "model": "sonnet"},
            "react-reviewer": {"summary": "Reviews React components for hooks, rendering, accessibility and security.",
                               "roles": ["review", "frontend"], "skills": ["react-patterns", "react-testing"], "model": "sonnet"},
            "go-reviewer": {"summary": "Reviews Go for idiom, concurrency and error handling.",
                            "roles": ["review", "backend"], "skills": ["golang-patterns", "golang-testing"], "model": "sonnet"},
            "go-build-resolver": {"summary": "Fixes Go build, vet and lint errors with minimal changes.",
                                  "roles": ["build"], "skills": ["golang-patterns"], "model": "sonnet"},
            "rust-reviewer": {"summary": "Reviews Rust for ownership, lifetimes, unsafe code and idiom.",
                              "roles": ["review", "backend"], "skills": ["rust-patterns", "rust-testing"], "model": "sonnet"},
            "rust-build-resolver": {"summary": "Fixes cargo build, borrow-checker and dependency errors.",
                                    "roles": ["build"], "skills": ["rust-patterns"], "model": "sonnet"},
            "java-reviewer": {"summary": "Reviews Java in Spring Boot and Quarkus projects.",
                              "roles": ["review", "backend"], "skills": ["java-coding-standards"], "model": "sonnet"},
            "cpp-reviewer": {"title": "C++ reviewer", "summary": "Reviews C++ for memory safety, modern idiom and concurrency.",
                             "roles": ["review"], "skills": ["cpp-coding-standards", "cpp-testing"], "model": "sonnet"},
        },
    },
    "security-review": {
        "title": "Security review",
        "description": "Reads code for vulnerabilities (injection, auth, secrets, unsafe defaults) and says how to fix them. It reviews; it does not attack anything.",
        "specialists": {
            "security-reviewer": {"summary": "Reads code for vulnerabilities and leaked secrets and says how to fix them.",
                                  "roles": ["security", "review"], "skills": ["security-review"], "model": "opus"},
        },
    },
}


def fmt(v) -> str:
    if isinstance(v, list):
        return "[" + ", ".join(fmt(x) for x in v) + "]"
    return '"' + str(v).replace("\\", "\\\\").replace('"', '\\"') + '"'


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    src = Path(sys.argv[1]).resolve()
    rev = subprocess.run(["git", "-C", str(src), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    license_text = (src / "LICENSE").read_text()
    for pack, meta in CURATED.items():
        dest = PACKS / pack
        shutil.rmtree(dest, ignore_errors=True)
        (dest / "agents").mkdir(parents=True)
        skills: set[str] = set()
        for name, spec in meta["specialists"].items():
            shutil.copy2(src / "agents" / f"{name}.md", dest / "agents" / f"{name}.md")
            skills.update(spec["skills"])
        for skill in sorted(skills):
            shutil.copytree(src / "skills" / skill, dest / "skills" / skill)
        (dest / "LICENSE").write_text(license_text)
        lines = [f"title = {fmt(meta['title'])}", f"description = {fmt(meta['description'])}",
                 'source = "https://github.com/affaan-m/ECC"', 'license = "MIT"', f"revision = {fmt(rev)}",
                 'notice = "Role cards and skills from ECC by Affaan Mustafa, MIT license, copied unchanged; see LICENSE in this folder."', ""]
        for name, spec in meta["specialists"].items():
            lines += [f"[specialists.{name}]", *([f"title = {fmt(spec['title'])}"] if spec.get("title") else []),
                      f"summary = {fmt(spec['summary'])}", f"roles = {fmt(spec['roles'])}", f"skills = {fmt(spec['skills'])}",
                      'harness = "claude_code"', f"model = {fmt(spec['model'])}", ""]
        (dest / "pack.toml").write_text("\n".join(lines))
        print(f"{pack}: {len(meta['specialists'])} specialists, {len(skills)} skills")


if __name__ == "__main__":
    main()
