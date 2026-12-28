from __future__ import annotations
#FP: [V3|svc:C] | Služba pre komunikáciu s GitHub API a pravidelné publikovanie zmien cez GIT.
#FD: id=svc.github | triggers=create_github_repo,publish_project_to_github,sync_project_changes | inputs=project_root,token,repo_name | outputs=Result[str],Result[bool]

import base64
import json
import subprocess
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from src.domain.result import Result

_GITHUB_API_BASE = "https://api.github.com"


@dataclass(frozen=True, slots=True)
class GitHubRepoInfo:
    """Základné informácie o GitHub repozitári."""

    name: str
    full_name: str
    clone_url: str
    html_url: str
    private: bool


def _github_request(token: str, method: str, path: str, payload: dict[str, object] | None = None) -> Result[dict[str, object]]:
    clean_token = token.strip()
    if not clean_token:
        return Result.fail("GitHub master kľúč nie je nastavený.", error_code="GITHUB_TOKEN_MISSING")
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        f"{_GITHUB_API_BASE}{path}",
        data=data,
        method=method,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {clean_token}",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "CodeUp-Desktop",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            return Result.ok(json.loads(body) if body.strip() else {})
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        return Result.fail(f"GitHub API chyba ({exc.code}): {detail[:240]}", error_code="GITHUB_API_ERROR")
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        return Result.fail(f"GitHub API požiadavka zlyhala: {exc}", error_code="GITHUB_API_ERROR")


def create_github_repo(
    token: str,
    name: str,
    *,
    private: bool = True,
    description: str = "",
) -> Result[GitHubRepoInfo]:
    """Vytvorí nový repozitár na GitHub účte používateľa."""
    clean_name = name.strip()
    if not clean_name:
        return Result.fail("Názov repozitára nesmie byť prázdny.", error_code="INVALID_REPO_NAME")
    res = _github_request(
        token,
        "POST",
        "/user/repos",
        {"name": clean_name, "private": private, "description": description, "auto_init": False},
    )
    if res.is_fail:
        return Result.fail(res.error or "Vytvorenie repozitára zlyhalo.", res.error_code or "GITHUB_API_ERROR")
    raw = res.unwrap()
    return Result.ok(
        GitHubRepoInfo(
            name=str(raw.get("name") or clean_name),
            full_name=str(raw.get("full_name") or clean_name),
            clone_url=str(raw.get("clone_url") or ""),
            html_url=str(raw.get("html_url") or ""),
            private=bool(raw.get("private", private)),
        )
    )


def _run_git(project_root: Path, args: list[str], *, token: str = "") -> Result[str]:
    cmd = ["git"]
    if token.strip():
        basic = base64.b64encode(f"x-access-token:{token.strip()}".encode("utf-8")).decode("ascii")
        cmd.extend(["-c", f"http.extraHeader=AUTHORIZATION: basic {basic}"])
    cmd.extend(args)
    try:
        proc = subprocess.run(
            cmd,
            cwd=project_root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return Result.fail(f"GIT príkaz zlyhal: {exc}", error_code="GIT_ERROR")
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip()
        if token.strip():
            err = err.replace(token.strip(), "***")
        return Result.fail(f"GIT príkaz zlyhal: {err or proc.returncode}", error_code="GIT_ERROR")
    return Result.ok((proc.stdout or "").strip())


def _current_branch(project_root: Path) -> str:
    res = _run_git(project_root, ["rev-parse", "--abbrev-ref", "HEAD"])
    branch = res.unwrap().strip() if res.is_ok else ""
    return branch if branch and branch != "HEAD" else "main"


def _ensure_origin_remote(project_root: Path, token: str, repo_name: str, private: bool) -> Result[str]:
    remote_res = _run_git(project_root, ["remote", "get-url", "origin"])
    if remote_res.is_ok and remote_res.unwrap().strip():
        return Result.ok(remote_res.unwrap().strip())
    if not token.strip():
        return Result.fail("Chýba remote 'origin' aj GitHub master kľúč.", error_code="GITHUB_TOKEN_MISSING")
    repo_res = create_github_repo(token, repo_name, private=private)
    if repo_res.is_fail:
        return Result.fail(repo_res.error or "Vytvorenie GitHub repozitára zlyhalo.", repo_res.error_code or "GITHUB_API_ERROR")
    info = repo_res.unwrap()
    add_res = _run_git(project_root, ["remote", "add", "origin", info.clone_url])
    if add_res.is_fail:
        return add_res
    return Result.ok(info.html_url or info.clone_url)


def publish_project_to_github(
    project_root: Path,
    token: str,
    *,
    repo_name: str | None = None,
    private: bool = True,
    commit_message: str = "chore: publish changes to GitHub",
) -> Result[str]:
    """Inicializuje GIT (ak chýba), vytvorí GitHub repo (ak chýba origin), commitne a pushne zmeny."""
    if not (project_root / ".git").is_dir():
        init_res = _run_git(project_root, ["init"])
        if init_res.is_fail:
            return init_res
    remote_res = _ensure_origin_remote(project_root, token, repo_name or project_root.name, private)
    if remote_res.is_fail:
        return remote_res
    status_res = _run_git(project_root, ["status", "--porcelain"])
    if status_res.is_fail:
        return status_res
    if status_res.unwrap().strip():
        if (add_res := _run_git(project_root, ["add", "-A"])).is_fail:
            return add_res
        if (commit_res := _run_git(project_root, ["commit", "-m", commit_message])).is_fail:
            return commit_res
    branch = _current_branch(project_root)
    push_res = _run_git(project_root, ["push", "-u", "origin", branch], token=token)
    if push_res.is_fail:
        return push_res
    return Result.ok(f"Publikované na GitHub ({branch}): {remote_res.unwrap()}")


def sync_project_changes(
    project_root: Path,
    token: str,
    *,
    commit_message: str = "chore: auto-publish changes",
) -> Result[bool]:
    """Pravidelný sync: commitne a pushne iba ak sú v projekte neuložené GIT zmeny."""
    if not (project_root / ".git").is_dir():
        return Result.ok(False)
    status_res = _run_git(project_root, ["status", "--porcelain"])
    if status_res.is_fail:
        return Result.fail(status_res.error or "Kontrola GIT stavu zlyhala.", status_res.error_code or "GIT_ERROR")
    if not status_res.unwrap().strip():
        return Result.ok(False)
    pub_res = publish_project_to_github(project_root, token, commit_message=commit_message)
    if pub_res.is_fail:
        return Result.fail(pub_res.error or "GitHub sync zlyhal.", pub_res.error_code or "GIT_ERROR")
    return Result.ok(True)
