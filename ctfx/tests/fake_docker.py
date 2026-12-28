"""An in-memory stand-in for the `docker` CLI.

`ctfx.orchestrator.run_docker` is the single seam between the platform and
Docker, so swapping it for this fake gives full lifecycle coverage without a
daemon: networks, containers and their state all live in dicts here.

Supported commands (everything else returns exit code 1):
    network ls / network create
    ps -a --filter name=^<c>$ --format {{.Names}}
    run -d --name <c> [--cap-drop ALL --security-opt ... --pids-limit N
                      --memory N] --network <n> <image> <cmd...>
    exec <c> useradd -m <user>
    exec -i <c> chpasswd -e        (reads "user:$6$..." on stdin)
    exec -i <c> /opt/challenge/scripts/init_flags.sh <launch_id> <team_id>
    stop <c>  /  rm [-f] <c>
    inspect --format <tpl> <c>
    pull <image>
"""
import re

# Anything matching this is treated as "image not present locally".
_NAME_FILTER = re.compile(r"name=\^(.+)\$$")

INIT_SCRIPT = "/opt/challenge/scripts/init_flags.sh"

# `docker run` flags that consume the following token as their value. The
# orchestrator interleaves hardening flags (--cap-drop ALL, --security-opt ...,
# --pids-limit N, --memory N) between --name and --network, so the image
# cannot be found by position and every value-taking flag has to be known.
_VALUE_FLAGS = {
    "--name", "--network", "--cap-drop", "--cap-add", "--security-opt",
    "--pids-limit", "--memory", "--memory-swap", "--cpus", "--cpu-shares",
    "--user", "--workdir", "--env", "--volume", "--label", "--hostname",
    "--restart", "--tmpfs", "-e", "-v", "-w", "-u",
}


def run_positionals(args: list[str]) -> list[str]:
    """The non-flag tokens of a `docker run` argv: image first, then the cmd."""
    i = 0
    while i < len(args):
        tok = args[i]
        if tok in _VALUE_FLAGS:
            i += 2
            continue
        if tok.startswith("-"):
            i += 1
            continue
        break
    return args[i:]


class FakeDocker:
    """Callable that mimics `run_docker(*args, timeout=None)`."""

    def __init__(self, images=("ctfx/web:latest",), known_networks=(),
                 has_init_script=False, init_flag_count=10):
        # Images considered present; anything else triggers "unable to find image".
        self.images = set(images)
        self.networks = set(known_networks)
        # Whether an image carries an init script at all, and how many flag
        # lines it expects on stdin — mirrors init_flags.sh's own checks.
        self.has_init_script = has_init_script
        self.init_flag_count = init_flag_count
        # name -> {"running": bool, "users": set[str], "passwords": set[str],
        #          "network": str, "image": str}
        self.containers: dict[str, dict] = {}
        self.calls: list[tuple[str, ...]] = []
        # stdin handed to the last `exec -i` call, as a list of lines.
        self.stdin_lines: list[str] = []
        # stdin of every call whose argv contains `needle`, in order. Used to
        # assert *what* was piped in — the payload is never in argv.
        self._stdin_by_needle: dict[str, list[list[str]]] = {}
        self._needles: list[str] = []
        # Force a failure for the next matching command: (substring, stderr).
        self.fail_next: tuple[str, str] | None = None

    # -- the seam ---------------------------------------------------------
    async def __call__(self, *args: str, timeout: float | None = None,
                       stdin: str | None = None):
        self.calls.append(args)
        if stdin is not None:
            self.stdin_lines = stdin.splitlines()
            joined = " ".join(args)
            for needle in self._needles:
                if needle in joined:
                    self._stdin_by_needle.setdefault(needle, []).append(
                        stdin.splitlines()
                    )
        # Only consumed when it actually matches, so earlier plumbing commands
        # (network ls, ps -a) cannot swallow the injected failure.
        if self.fail_next is not None:
            needle, stderr = self.fail_next
            if needle in " ".join(args):
                self.fail_next = None
                return 1, "", stderr

        if not args:
            return 1, "", "docker: missing command"
        head = args[0]
        handler = getattr(self, f"_cmd_{head}", None)
        if handler is None:
            return 1, "", f"fake docker: unsupported command {head!r}"
        return await handler(args)

    # -- helpers ----------------------------------------------------------
    def ran(self, *parts: str) -> list[tuple[str, ...]]:
        """Every recorded call containing all of `parts`, in order."""
        return [c for c in self.calls if all(p in c for p in parts)]

    def stdin_for(self, needle: str) -> list[str]:
        """Stdin payloads of every call whose argv contained `needle`, in order.

        Each entry is one call's stdin with the trailing newline removed, so a
        test can assert the exact lines that were piped in.
        """
        return [
            "\n".join(lines)
            for lines in self._stdin_by_needle.get(needle, [])
        ]

    def watch_stdin(self, *needles: str) -> None:
        """Record the stdin of calls whose argv contains any of `needles`."""
        self._needles.extend(needles)

    def container_names(self) -> list[str]:
        return sorted(self.containers)

    # -- commands ---------------------------------------------------------
    async def _cmd_network(self, args):
        if args[1] == "ls":
            wanted = ""
            for arg in args:
                match = _NAME_FILTER.search(arg)
                if match:
                    wanted = match.group(1)
                    break
            names = [n for n in sorted(self.networks) if not wanted or n == wanted]
            return 0, "\n".join(names), ""
        if args[1] == "create":
            self.networks.add(args[2])
            return 0, "deadbeef", ""
        return 1, "", "fake docker: unsupported network subcommand"

    async def _cmd_ps(self, args):
        wanted = ""
        for arg in args:
            match = _NAME_FILTER.search(arg)
            if match:
                wanted = match.group(1)
                break
        if not wanted:  # bare `docker ps`
            names = [n for n, c in self.containers.items() if c["running"]]
        else:
            names = [n for n in self.containers if n == wanted]
        return 0, "\n".join(sorted(names)), ""

    async def _cmd_run(self, args):
        if "--name" not in args:
            return 125, "", "docker run: --name is required"
        name = args[args.index("--name") + 1]
        # `docker run -d --name X <hardening> --network N <image> sleep infinity`
        network = args[args.index("--network") + 1] if "--network" in args else ""
        tokens = run_positionals(args[1:])
        image = tokens[0] if tokens else ""
        if name in self.containers:
            return 125, "", f"Conflict. The container name {name!r} is already in use"
        if image not in self.images:
            return 125, "", f"Unable to find image {image!r} locally"
        self.containers[name] = {
            "running": True,
            "users": set(),
            "passwords": set(),
            "network": network,
            "image": image,
            "cmd": tokens[1:],
        }
        return 0, name + "\n", ""

    async def _cmd_exec(self, args):
        rest = list(args[1:])
        interactive = False
        if rest and rest[0] == "-i":
            interactive = True
            rest = rest[1:]
        name = rest[0]
        container = self.containers.get(name)
        if container is None:
            return 1, "", f"Error: No such container: {name}"
        if rest[1:] and rest[1] == "useradd":
            user = rest[-1]
            if user in container["users"]:
                return 1, "", f"useradd: user '{user}' already exists"
            container["users"].add(user)
            return 0, "", ""
        if rest[1:] and rest[1] == "chpasswd":
            # `chpasswd -e` reads "user:$6$..." on stdin; record that the account
            # has a password so tests can assert provisioning really set one.
            if "-e" not in rest:
                return 1, "", "chpasswd: only -e is supported by this test double"
            line = self.stdin_lines[0] if self.stdin_lines else ""
            if ":" not in line:
                return 1, "", "chpasswd: malformed input line"
            container["passwords"].add(line.split(":", 1)[0])
            return 0, "", ""
        if interactive and len(rest) > 1 and rest[1] == INIT_SCRIPT:
            if not self.has_init_script:
                # What `docker exec` really prints for a path that is not in
                # the image: the shell it runs cannot find the script.
                return 127, "", (
                    "OCI runtime exec failed: exec failed: unable to start "
                    "container process: container: not found: "
                    f"{INIT_SCRIPT}: unknown"
                )
            got = len(self.stdin_lines)
            if got != self.init_flag_count:
                # init_flags.sh: mapfile must yield exactly N lines.
                return 1, "", f"expected {self.init_flag_count} flags, got {got}"
            container["flags"] = list(self.stdin_lines)
            return 0, "", ""
        return 1, "", "fake docker: unsupported exec command"

    async def _cmd_stop(self, args):
        name = args[1]
        container = self.containers.get(name)
        if container is None:
            return 1, "", f"Error: No such container: {name}"
        container["running"] = False
        return 0, "", ""

    async def _cmd_rm(self, args):
        name = args[-1]
        if name not in self.containers:
            return 1, "", f"Error: No such container: {name}"
        del self.containers[name]
        return 0, "", ""

    async def _cmd_inspect(self, args):
        name = args[-1]
        container = self.containers.get(name)
        if container is None:
            # Wording matches the real CLI (case-insensitively); the matcher in
            # orchestrator._is_missing lowercases both sides.
            return 1, "", f"Error: No such object: {name}"
        # Mirror the --format template the orchestrator asks for:
        # {{.State.Status}}|{{.State.Running}}|{{.State.ExitCode}}|{{.State.Error}}
        state = "running" if container["running"] else "exited"
        running = "true" if container["running"] else "false"
        exit_code = 0 if container["running"] else 137
        return 0, f"{state}|{running}|{exit_code}|\n", ""

    async def _cmd_pull(self, args):
        image = args[1]
        self.images.add(image)
        return 0, f"Pulling from {image}", ""