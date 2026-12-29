from importlib import import_module
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess

strip_heredocs = import_module("detect-invocation").strip_heredocs
GITHUB_URL = re.compile(r"https://github\.com/[\w.-]+/[\w.-]+/(?:pull|issues)/[0-9]+")
REDIRECT = r"(?:[0-9]*(?:<<<|<<-|<<|>>|>&|<&|>\||<>|[<>])|&>>?)"
SHELL_TOKEN = re.compile(
    rf"(?P<redirect>{REDIRECT})|(?P<separator>&&|\|[|&]|[;&|()\n])|(?P<comment>\#[^\n]*)|"
    r"""(?P<word>(?:\\.|'[^']*'|"(?:\\.|[^"\\])*"|[^\s;&|()<>'"\\])+)|\S""", re.DOTALL)


def shell_commands(command):
    """Keep fd adjacency and quoting until redirects and command separators are identified."""
    words = []
    assignments = {}
    redirect = False
    piped_input = False
    after_group = False
    for token in SHELL_TOKEN.finditer(strip_heredocs(command)):
        separator = token.group()
        brace = separator in ("{", "}") and not (words or assignments or redirect)
        if token.lastgroup == "separator" or brace:
            if words or assignments or after_group or separator != "\n":
                yield words, assignments, separator, piped_input
                if separator != "{":
                    piped_input = separator in ("|", "|&")
            after_group = separator in (")", "}")
            words = []
            assignments = {}
            redirect = False
        elif token.lastgroup == "redirect":
            redirect = True
            if token.group().startswith(("<", "0<")):
                piped_input = False
        elif token.lastgroup == "word":
            if not redirect:
                word = shlex.split(token.group())[0]
                if not words and re.match(r"^[A-Za-z_]\w*=", token.group()):
                    name, _, value = word.partition("=")
                    assignments[name] = value
                else:
                    words.append(word)
            redirect = False
        elif token.lastgroup != "comment":
            raise ValueError("incomplete shell word")
    if words or assignments:
        yield words, assignments, "", piped_input


def cd_directory(call, separator, cwd, cdpath):
    if call[0] != "cd" or len(call) != 2 or separator != "&&" or not cwd:
        return None
    target = call[1]
    if not target or target.startswith("-") or re.search(r"[$`~*?\[\]{}\\\n]", target):
        return None
    if cdpath and not os.path.isabs(target) and target.split("/", 1)[0] not in (".", ".."):
        return None
    directory = Path(cwd)
    for part in Path(target).parts:
        if part == "..":
            if not directory.is_dir():
                return None
            directory = directory.parent
        else:
            directory /= part
    return str(directory)


def command_contexts(command, cwd):
    variables = {name: os.environ.get(name) for name in ("GH_REPO", "CDPATH")}
    exported = variables["GH_REPO"] is not None
    groups = []
    fallback = group_fallback = False
    for call, assignments, separator, piped_input in shell_commands(command):
        conditional = group_fallback or fallback
        if conditional:
            previous = variables.copy()
            previous_cwd, previously_exported = cwd, exported
        if not call:
            for name in variables.keys() & assignments.keys():
                variables[name] = assignments[name]
        elif call[0] == "export":
            for arg in call[1:]:
                name, equals, value = arg.partition("=")
                if name == "GH_REPO":
                    exported = "-n" not in call[1:]
                if equals and name in variables:
                    variables[name] = value
        elif call[0] == "unset":
            for name in variables.keys() & set(call[1:]):
                variables[name] = None
                if name == "GH_REPO":
                    exported = False
        elif call[0] in ("cd", "pushd", "popd"):
            cwd = cd_directory(call, separator, cwd, assignments.get("CDPATH", variables["CDPATH"]))
        elif call[0] != "tee" or not piped_input:
            env_repo = variables["GH_REPO"] if exported else None
            if exported is None and variables["GH_REPO"]:
                env_repo = "$GH_REPO"
            yield call, assignments.get("GH_REPO", env_repo) or None, cwd, conditional

        if conditional:
            if previous_cwd != cwd:
                cwd = None
            if previously_exported != exported:
                exported = None
            for name, value in previous.items():
                if variables[name] != value:
                    variables[name] = "$" + name
        if separator in ("(", "{"):
            groups.append((cwd, variables.copy(), exported, group_fallback))
            group_fallback = conditional
        elif separator in (")", "}") and groups:
            fallback = group_fallback
            group_cwd, group_variables, group_exported, group_fallback = groups.pop()
            if separator == ")":
                cwd, variables, exported = group_cwd, group_variables, group_exported
            continue
        fallback = separator == "||" or (fallback and separator in ("|", "|&"))


def gh_targets(kind, action, arguments):
    targets = []
    repo = None
    args = iter(arguments)
    for arg in args:
        if arg == "--":
            targets.extend(args)
            break
        if arg in ("--help", "-h"):
            return None
        if arg.startswith(("--help=", "-h=")):
            if arg.partition("=")[2] not in ("false", "False", "FALSE", "f", "F", "0"):
                return None
            continue
        if arg in ("--repo", "-R"):
            repo = next(args, "")
        elif arg.startswith("--repo="):
            repo = arg.partition("=")[2]
        elif arg.startswith("-R"):
            repo = arg[2:]
        elif arg in ("--edit-last", "--delete-last", "--create-if-none", "--remove-milestone",
                     "--remove-type", "--remove-parent", "--yes", "--editor", "-e", "--web", "-w",
                     "--draft", "-d", "--fill", "-f", "--fill-first", "--fill-verbose", "--no-maintainer-edit",
                     "--dry-run"):
            continue
        elif arg.startswith("-"):
            if "=" not in arg and (arg.startswith("--") or len(arg) == 2):
                next(args, None)
        else:
            targets.append(arg)
    if action == "create":
        return [], repo
    targets = [arg[1:] if re.fullmatch(r"#[0-9]+", arg) else arg for arg in targets]
    if kind == "issue" and action == "edit":
        for target in targets:
            if matching_url(target, kind, None, None):
                repo = "/".join(target.split("/")[3:5])
                break
    return targets, repo


def matching_url(url, kind, repo, target):
    if not url or not GITHUB_URL.fullmatch(url):
        return None
    owner, project, resource, number = url.split("/")[3:]
    if resource != ("pull" if kind == "pr" else "issues"):
        return None
    slug = f"{owner}/{project}".lower()
    if repo is not None and repo.lower() not in (slug, f"github.com/{slug}"):
        return None
    return url if target is None or target in (url, number) else None


def view_url(kind, target, repo, env_repo, cwd):
    if target is None and kind == "issue":
        return None
    if target:
        if GITHUB_URL.fullmatch(target):
            return matching_url(target, kind, None, target)
        if not re.fullmatch(r"[\w./-]+", target):
            return None
    selected_repo = env_repo if repo is None else repo
    if selected_repo is not None and not re.fullmatch(r"(?:github\.com/)?[\w.-]+/[\w.-]+", selected_repo):
        return None
    if not cwd and (target is None or not selected_repo):
        return None
    # Windows の subprocess は名前だけでは .cmd の入口を見つけない
    query = [shutil.which("gh") or "gh", kind, "view"]
    if target:
        query.append(target)
    query.extend(["--json", "url", "--jq", ".url"])
    if repo:
        query.extend(["--repo", repo])
    try:
        env = {**os.environ, "GH_REPO": env_repo or ""}
        result = subprocess.run(query, cwd=cwd or None, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                                encoding="utf-8", errors="replace", timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode:
        return None
    return matching_url(result.stdout.strip(), kind, selected_repo, target if target and target.isdecimal() else None)


def git_push(call, cwd):
    if call[0] != "git":
        return None
    destination_override = False
    args = iter(call[1:])
    for arg in args:
        if arg == "push":
            return cwd, None if destination_override else ["git", "push", *args]
        if not arg.startswith("-"):
            break
        option, _, value = arg.partition("=")
        if arg in ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env", "--super-prefix"):
            value = next(args, None)
            if value is None:
                break
        if arg == "-C" and cwd:
            cwd = None if re.search(r"[$`~*?\[\]{}]", value) else os.path.join(cwd, value)
        elif option in ("--git-dir", "--work-tree", "--namespace"):
            destination_override = True
        elif option in ("-c", "--config-env") and value.lower().startswith(
                ("remote.", "url.", "branch.", "push.", "include.", "includeif.")):
            destination_override = True
    return None


def readback_messages(event, readback, result_url, failed=False):
    try:
        calls = list(command_contexts(event["tool_input"]["command"], event["cwd"]))
    except ValueError:
        calls = []
    if not any(call[0] in ("gh", "git") for call, _, _, _ in calls):
        yield readback(event, event["cwd"])
        return
    pushes = [git_push(call, cwd) for call, _, cwd, _ in calls]
    single_source = pushes.count(None) == 1
    for (call, env_repo, cwd, conditional), push in zip(calls, pushes):
        if conditional:
            continue
        if call[0] == "git":
            if not push:
                continue
            cwd, call = push
            if call is None:
                yield "[readback] 送信時の Git 設定を再現できず、push の送信先を照合できなかった。"
            elif cwd:
                request = {"tool_input": {"command": shlex.join(call)}, "cwd": cwd}
                yield readback(request, cwd)
            else:
                yield "[readback] 作業ディレクトリを特定できず、push の送信先を照合できなかった。"
            continue
        if (len(call) < 3 or call[0] != "gh" or call[1] not in ("issue", "pr")
                or call[2] not in ("create", "edit", "comment")):
            continue
        kind, action = call[1:3]
        parsed = gh_targets(kind, action, call[3:])
        if parsed is None:
            continue
        targets, repo = parsed
        if action == "create":
            use_output = single_source and not failed
        else:
            use_output = len(calls) == 1
        output = result_url() if use_output else None
        for target in targets or [None]:
            url = matching_url(output, kind, env_repo if repo is None else repo, target)
            if not url and action != "create":
                url = view_url(kind, target, repo, env_repo, cwd)
            if not url and target and target.isdecimal():
                yield f"[readback] #{target} の対象 URL を特定できず、本文は未取得。"
            else:
                request = {"tool_input": {"command": " ".join(call[:3])}, "tool_response": url or ""}
                yield readback(request, cwd)
