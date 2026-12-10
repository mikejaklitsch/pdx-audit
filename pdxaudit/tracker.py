"""Vanilla-tracker access: git, commits, archives, path resolution."""

import io
import subprocess
import re
import tarfile
import sys
import difflib
import hashlib
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from pdx_utilities.git import git, git_archive
from pdx_utilities.paths import (canonical_path, find_mod_root_or_exit, vanilla_root,
                                  DEFAULT_VANILLA_ROOT)
from pdx_utilities.constants import SCAN_TOPDIRS as MODULE_ROOTS  # noqa: F401

from . import session
from .config import cfg, config_file, setting, SETTINGS
from .safety import remove_file, RefusedRemoval

# pdx-audit writes cache files with these names in the cache folder of the tracker.
CACHE_FILE_RE = r"(?:blocks|gui|guinames|guitpl|locbind|vocab|dupes|devs|tree)-v\d+-[0-9a-f]{40}(?:-[0-9a-f]{12}){0,2}\.json"

# The one temporary file --commit creates, inside the tracker repo itself. Its name is
# also the pattern the removal helper checks, and it is left as it is so that a file an
# earlier version left behind is still recognised and removed.
SNAPSHOT_INDEX_NAME = "pdx-audit-snapshot.index"
SNAPSHOT_INDEX_RE = r"pdx-audit-snapshot\.index"

# --commit keeps the size, mtime and blob id of each file it hashed in this file inside
# the tracker repo. The next --commit hashes only the files whose size or mtime changed.
COMMIT_STAT_NAME = "pdx-audit-commit-stat.json"
COMMIT_STAT_VERSION = 1
# A file with an mtime this close to the time of the stat pass can change again in the
# same mtime tick, so --commit hashes it again next time.
RACY_WINDOW_NS = 2_000_000_000
# Game installs on a network or WSL mount are latency-bound, so stat and hash in parallel.
IO_WORKERS = 16

def find_mod_root(override: str | None = None) -> Path:
    return find_mod_root_or_exit(override=override)

def locate_vanilla_repo(mod_root: Path, override: str | None = None):
    """(the tracker repo, None), or (None, why it was not found). The tracker can sit
    anywhere under any name: `--vanilla-repo`, then $PDX_VANILLA_REPO, then the config
    file's `vanilla_repo`, then `<mod-parent>/vanilla-tracker/repo.git`."""
    if override:
        p = git_dir_of(canonical_path(override))
        if p.exists():
            return p, None
        return None, f"Vanilla repo not found at {p}"

    for name, src in (("$PDX_VANILLA_REPO", os.environ.get("PDX_VANILLA_REPO")),
                      (f"The config file's vanilla_repo ({config_file()})", cfg("vanilla_repo"))):
        if src:
            p = git_dir_of(canonical_path(src))
            if p.exists():
                return p, None
            return None, (f"Error: {name} points at {p}, which does not exist. Correct it with "
                          f"`pdx-audit --set vanilla_repo <path>`, or pass --vanilla-repo <path>.")

    candidate = mod_root.parent / "vanilla-tracker" / "repo.git" if mod_root else None
    if candidate and candidate.exists():
        return candidate, None

    return None, ("Error: vanilla-tracker repo not found. Searched:\n"
                  "  $PDX_VANILLA_REPO\n"
                  f"  the config file (vanilla_repo){f' at {config_file()}' if config_file() else ''}\n"
                  f"  {candidate}\n"
                  "Point pdx-audit at a tracker under any name with "
                  "`pdx-audit --set vanilla_repo <path>` (or --vanilla-repo <path> for one run), "
                  "or create one with `pdx-audit --commit <version>`.")


def git_dir_of(path) -> Path:
    """The git folder of `path`: the path itself for a tracker or a `.git` folder, or
    its `.git` folder when `path` is a working tree, such as a game install that
    holds its own repository."""
    p = Path(path)
    return p / ".git" if (p / ".git").is_dir() else p


def has_work_tree(vanilla_repo) -> bool:
    """True when the repository is the `.git` folder of a working tree, such as a
    game install, which the user commits to with git. The folder name decides it:
    a tracker can carry `core.bare = false` in its config and still be a tracker."""
    return Path(vanilla_repo).name == ".git"


def game_prefix(vanilla_repo, commit):
    """The folder of `commit` that holds the game's module folders (in_game,
    main_menu, loading_screen). It is "" when they are at the top, as in a tracker
    that --commit made, and a path such as "game" when the repository holds the
    whole install. It is None when the commit holds no game files.
    An install also has engine folders with module folders of their own (EU5's
    `clausewitz` and `jomini`), so the folder whose module folders hold the most
    files is the game."""
    def find():
        top = git(vanilla_repo, "ls-tree", "-z", "--name-only", commit).split("\0")
        if any(name in MODULE_ROOTS for name in top):
            return ""
        files = {}
        for path in git(vanilla_repo, "ls-tree", "-r", "-z", "--name-only", commit,
                        timeout=120).split("\0"):
            parts = path.split("/")
            i = next((i for i, part in enumerate(parts[:-1]) if part in MODULE_ROOTS), 0)
            if i:
                folder = "/".join(parts[:i])
                files[folder] = files.get(folder, 0) + 1
        return max(files, key=lambda f: (files[f], -f.count("/"), f)) if files else None
    return session.memo(("game-prefix", str(vanilla_repo), commit), find)


def treeish(vanilla_repo, commit):
    """`commit` as git reads the game files in it: the commit itself, or its game
    folder (`<commit>:game`), so that every path starts at the module folders."""
    prefix = game_prefix(vanilla_repo, commit)
    return f"{commit}:{prefix}" if prefix else commit


def find_vanilla_repo(mod_root: Path, override: str | None = None) -> Path:
    """The tracker repo, or an error and exit. `--display` uses locate_vanilla_repo
    instead, so the app can open on its Settings page and be pointed at one."""
    repo, err = locate_vanilla_repo(mod_root, override)
    if repo is None:
        print(err, file=sys.stderr)
        sys.exit(1)
    return repo

def tag_of(msg):
    """Returns the tag of a version. The tag is the first word of its message."""
    parts = (msg or "").split()
    return parts[0] if parts else ""

def get_commits(vanilla_repo):
    log = git(vanilla_repo, "log", "--oneline", "--no-decorate")
    result = []
    for line in log.strip().split("\n"):
        if not line:
            continue
        parts = line.split(None, 1)
        result.append((parts[0], parts[1] if len(parts) > 1 else ""))
    # A tracker that --commit made holds only game files. A repository of the whole
    # install can also hold commits with no game folder, which are not versions.
    if result and game_prefix(vanilla_repo, result[0][0]) != "":
        versions = [(h, m) for h, m in result if game_prefix(vanilla_repo, h) is not None]
        result = versions or result
    return result

def full_hash(vanilla_repo, commit):
    """The full hash of a tracker commit, or '' when it does not resolve."""
    return session.memo(("rev-parse", str(vanilla_repo), commit),
                        lambda: git(vanilla_repo, "rev-parse", commit).strip())

def cache_key(vanilla_repo, commit):
    """The name of a version in the names of its cache files, or '' when the commit
    does not resolve. It is the commit's full hash. In a repository of the whole
    install, the id of the game folder's tree follows it, so that a cache read from
    another folder of the commit is never read as the game."""
    full = full_hash(vanilla_repo, commit)
    prefix = game_prefix(vanilla_repo, commit) if full else ""
    if not prefix:
        return full
    tree = session.memo(("tree-id", str(vanilla_repo), commit, prefix),
                        lambda: git(vanilla_repo, "rev-parse", f"{commit}:{prefix}").strip())
    return f"{full}-{tree[:12]}" if tree else full

# The game loads each folder in dlc/ (dlc/D009_across_the_pillars/in_game/...) as
# part of vanilla. The audits read a DLC file at the module path the game loads it
# at, so a mod that overrides a DLC definition finds it in vanilla.
DLC_DIR = "dlc"


def game_path(path):
    """The module path the game loads the tracker file `path` at. A DLC file
    outside the module folders of its DLC (its checksum manifest) gives None."""
    if not path.startswith(DLC_DIR + "/"):
        return path
    parts = path.split("/", 2)
    if len(parts) == 3 and parts[2].split("/", 1)[0] in MODULE_ROOTS and "/" in parts[2]:
        return parts[2]
    return None


def tree_files(vanilla_repo, commit):
    """[(path, blob id)] for the files the game loads at `commit`, with each DLC file
    at its module path. The base game's files come first, in tree order, and the
    DLC files follow them, so that a reader that keeps the first copy of a key
    keeps the base game's."""
    def view():
        base, dlc = [], []
        for path, blob in raw_tree_files(vanilla_repo, commit):
            if not path.startswith(DLC_DIR + "/"):
                base.append((path, blob))
            elif (mapped := game_path(path)) is not None:
                dlc.append((mapped, blob))
        return base + dlc
    return session.memo(("game-tree", str(vanilla_repo), commit), view)


def _dlc_pathspecs(vanilla_repo, commit, paths):
    """The DLC copies of the literal `paths` that exist at `commit`. git archive
    fails on a path that matches nothing, so only folders and files that exist are
    given. A wildcard such as "*.txt" already matches the DLC files."""
    def dirs():
        out = set()
        for path, _blob in raw_tree_files(vanilla_repo, commit):
            if path.startswith(DLC_DIR + "/"):
                parts = path.split("/")
                out.update("/".join(parts[:i]) for i in range(3, len(parts) + 1))
        return out
    have = session.memo(("dlc-dirs", str(vanilla_repo), commit), dirs)
    if not have:
        return []
    dlcs = sorted({p.split("/")[1] for p in have})
    return [f"{DLC_DIR}/{d}/{p}" for p in paths if not any(c in p for c in "*?[")
            for d in dlcs if f"{DLC_DIR}/{d}/{p}" in have]


def _game_view_tar(raw):
    """`raw` with each DLC member renamed to its module path and placed after the
    base game's members. A DLC member outside the module folders is left out."""
    if not raw:
        return raw
    try:
        src = tarfile.open(fileobj=io.BytesIO(raw), ignore_zeros=True)
        members = src.getmembers()
    except tarfile.TarError:
        return raw
    if not any(m.name.startswith(DLC_DIR + "/") for m in members):
        return raw
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w", format=tarfile.PAX_FORMAT) as dst:
        for m in members:
            if not m.name.startswith(DLC_DIR + "/"):
                dst.addfile(m, src.extractfile(m) if m.isfile() else None)
        for m in members:
            if m.name.startswith(DLC_DIR + "/") and m.isfile():
                name = game_path(m.name)
                if name is not None:
                    src_file = src.extractfile(m)
                    m.name = name
                    dst.addfile(m, src_file)
    return out.getvalue()


def raw_tree_files(vanilla_repo, commit):
    """[(path, blob id)] for the regular files at `commit`, in tree order, which
    is the order `git archive` writes them in. DLC files keep their dlc/ paths.
    The cache folder keeps the listing, because a commit never changes."""
    def cached():
        import json
        key = cache_key(vanilla_repo, commit)
        path = cache_path(vanilla_repo, f"tree-v2-{key}.json") if key else None
        if path is not None and path.is_file():
            try:
                return [tuple(x) for x in json.loads(path.read_text())]
            except (OSError, ValueError):
                pass
        files = list_tree()
        if path is not None and files:
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                tmp = path.with_suffix(".tmp")
                tmp.write_text(json.dumps(files, separators=(",", ":")))
                tmp.replace(path)
            except OSError:
                pass
        return files

    def list_tree():
        files = []
        for rec in git(vanilla_repo, "ls-tree", "-r", "-z", treeish(vanilla_repo, commit), timeout=60).split("\0"):
            meta, _tab, path = rec.partition("\t")
            parts = meta.split()
            if len(parts) == 3 and parts[1] == "blob" and parts[0] in ("100644", "100755"):
                files.append((path, parts[2]))
        return files
    return session.memo(("ls-tree", str(vanilla_repo), commit), cached)

def read_blobs(vanilla_repo, blob_ids, timeout=180, workers=8):
    """{blob id: bytes} for tracker blobs. Git inflates one blob at a time per
    process, so a large batch is split across several `git cat-file` processes
    read in parallel. Ids git cannot find are left out."""
    ids = list(dict.fromkeys(blob_ids))
    n = max(1, min(workers, os.cpu_count() or 1, len(ids) // 64))
    blobs = {}
    with ThreadPoolExecutor(n) as pool:
        for part in pool.map(lambda chunk: _cat_file(vanilla_repo, chunk, timeout),
                             [ids[i::n] for i in range(n)]):
            blobs.update(part)
    return blobs

def _cat_file(vanilla_repo, ids, timeout):
    if not ids:
        return {}
    try:
        r = subprocess.run(["git", f"--git-dir={vanilla_repo}", "cat-file", "--batch"],
                           input="".join(f"{b}\n" for b in ids).encode(),
                           capture_output=True, timeout=timeout)
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return {}
    out, pos, blobs = r.stdout, 0, {}
    for _ in ids:
        eol = out.find(b"\n", pos)
        if eol == -1:
            break
        header = out[pos:eol].split()   # "<id> <type> <size>" or "<id> missing"
        pos = eol + 1
        if len(header) != 3:
            continue
        size = int(header[2])
        blobs[header[0].decode()] = out[pos:pos + size]
        pos += size + 1
    return blobs

_CACHE_HASH_RE = re.compile(r"-([0-9a-f]{40})[-.]")

def cache_dir_of(vanilla_repo):
    """Returns the cache folder of the tracker: a folder of the per-user data folder,
    named for the tracker's path. pdx-audit writes nothing into a tracker or next to
    it, so a repository that the user keeps stays as it is."""
    from .store import data_root
    key = hashlib.sha1(str(Path(vanilla_repo).resolve()).encode()).hexdigest()[:12]
    return data_root() / "tracker-cache" / key

def cache_path(vanilla_repo, name):
    """Returns the path of the cache file `name` in the cache folder of the tracker."""
    return cache_dir_of(vanilla_repo) / name

def prune_cache(vanilla_repo):
    """Deletes each cache file of a commit that is no longer in the tracker, and each
    one whose name does not hold the commit's cache_key (in a repository of the whole
    install, a cache read from a folder that is no longer the game folder)."""
    cache_dir = cache_dir_of(vanilla_repo)
    if not cache_dir.is_dir() or not vanilla_repo:
        return
    live = set(git(vanilla_repo, "rev-list", "--all").split())
    if not live:
        return
    keys = {}
    def key_of(full):
        if full not in keys:
            keys[full] = cache_key(vanilla_repo, full)
        return keys[full]
    for fp in cache_dir.glob("*.json"):
        if not re.fullmatch(CACHE_FILE_RE, fp.name):
            continue
        m = _CACHE_HASH_RE.search(fp.name)
        if m and (m.group(1) not in live or f"-{key_of(m.group(1))}" not in fp.name):
            try:
                remove_file(fp, cache_dir, CACHE_FILE_RE)
            except (RefusedRemoval, OSError):
                pass

def clear_cache(vanilla_repo):
    """Deletes each cache file of the tracker, so that the next run reads each version
    from the tracker again. Returns (files deleted, bytes deleted). Only the files
    that pdx-audit writes there are deleted."""
    cache_dir = cache_dir_of(vanilla_repo)
    count = size = 0
    if not cache_dir.is_dir():
        return count, size
    for fp in cache_dir.glob("*.json"):
        if not re.fullmatch(CACHE_FILE_RE, fp.name):
            continue
        try:
            n = fp.stat().st_size
            remove_file(fp, cache_dir, CACHE_FILE_RE)
        except (RefusedRemoval, OSError):
            continue
        count, size = count + 1, size + n
    return count, size

def resolve_ref(vanilla_repo, ref, commits, side):
    """Validate a user-supplied --old/--new value against the tracker."""
    resolved = git(vanilla_repo, "rev-parse", "--verify", "--quiet",
                   f"{ref}^{{commit}}").strip()
    if resolved:
        for h, msg in commits:
            if resolved.startswith(h):
                return msg
        return ""
    # A commit git cannot resolve still has the name the reports and the app show
    # it by: its version tag, or the first word of its message when it carries no tag.
    named = [(tag_of(msg), msg) for _h, msg in commits if msg]
    exact = next((msg for tag, msg in named if tag == ref), None)
    if exact is not None:
        return exact
    versions = [tag for tag, _msg in named]
    hits = [v for v in versions if v.startswith(ref)]
    if not hits:
        hits = difflib.get_close_matches(ref, versions, n=3, cutoff=0.4)
    hint = (f"  did you mean: {', '.join(hits)}?" if hits
            else "  run pdx-audit --list-commits to see tracked versions")
    print(f"Error: --{side} '{ref}' does not match any tracked commit or tag.\n"
          f"{hint}", file=sys.stderr)
    sys.exit(1)

DEFAULT_GAME_ROOT = DEFAULT_VANILLA_ROOT

def game_root(override: str | None = None) -> Path:
    """The game install to read, at the usual precedence: `--game-root`, then
    $PDX_GAME_ROOT, then the config file's `game_root`, then the Steam default."""
    value, _origin = setting("game_root", override)
    return Path(canonical_path(value or str(DEFAULT_GAME_ROOT)))

def patch_name(override: str | None = None) -> str:
    """The patch name a commit records: `--patch-name`, then $PDX_PATCH_NAME, then
    the config file's `patch_name`, then the built-in default."""
    value, _origin = setting("patch_name", override)
    return value or SETTINGS["patch_name"]["default"]

STALE_SENTINEL_DIRS = ("main_menu/localization/english", "in_game/gui",
                       "in_game/common", "main_menu/common",
                       "loading_screen/common/defines")

def warn_if_tracker_stale(vanilla_repo, newest_hash, sample_size=40):
    """Warn if game files differ from the newest tracked commit. Returns the
    warning, or None."""
    root = game_root()
    if not root.is_dir():
        return
    checked = stale = 0
    for sd in STALE_SENTINEL_DIRS:
        out = git(vanilla_repo, "ls-tree", "-r", treeish(vanilla_repo, newest_hash), "--", sd)
        entries = []
        for line in out.strip().split("\n"):
            if "\t" not in line:
                continue
            meta, path = line.split("\t", 1)
            entries.append((path, meta.split()[2]))
        step = max(1, len(entries) // sample_size)
        for path, sha in entries[::step][:sample_size]:
            try:
                data = (root / path).read_bytes()
            except OSError:
                continue
            checked += 1
            h = hashlib.sha1(b"blob %d\x00" % len(data) + data).hexdigest()
            if h != sha:
                stale += 1
    if not stale:
        return None
    msg = (f"Warning: vanilla-tracker looks OUT OF DATE: {stale}/{checked} "
           f"sampled game files differ from the newest tracked commit. "
           f"Record the new game version with `pdx-audit --commit <version>`, "
           f"then re-audit.")
    print(msg, file=sys.stderr)
    return msg

def _git_archive(vanilla_repo, commit, paths=None, timeout=60):
    """The tar of `paths` in the game folder of `commit`, DLC copies included.
    Member names start at the module folders, as in a tracker that --commit made,
    and each DLC file is at its module path (see game_path)."""
    if paths:
        paths = list(paths) + _dlc_pathspecs(vanilla_repo, commit, paths)
    return _game_view_tar(git_archive(vanilla_repo, treeish(vanilla_repo, commit), paths, timeout))

def resolve_tracker_path(mod_root_arg, vanilla_repo_arg) -> Path:
    """Where the tracker repo lives (or should live)."""
    if vanilla_repo_arg:
        return git_dir_of(canonical_path(vanilla_repo_arg))
    for src in (os.environ.get("PDX_VANILLA_REPO"), cfg("vanilla_repo")):
        if src:
            return git_dir_of(canonical_path(src))
    mod_root = find_mod_root(mod_root_arg)
    return mod_root.parent / "vanilla-tracker" / "repo.git"

class SnapshotError(Exception):
    """git did not store every file of a commit."""

def hash_files(repo, files, workers=IO_WORKERS):
    """The blob id of each of `files`, in order, written into `repo` with the bytes
    exact. Several git processes share the work."""
    files = list(files)
    if not files:
        return []
    env = dict(os.environ, GIT_DIR=str(repo))
    n = max(1, min(workers, len(files) // 64 or 1))
    size = -(-len(files) // n)
    chunks = [files[i:i + size] for i in range(0, len(files), size)]

    def run(chunk):
        out = subprocess.run(["git", "hash-object", "-w", "--no-filters", "--stdin-paths"],
                             env=env, check=True, capture_output=True, text=True,
                             input="".join(f"{f}\n" for f in chunk)).stdout.split()
        if len(out) != len(chunk):
            raise SnapshotError(f"git hashed {len(out)} of {len(chunk)} files")
        return out

    with ThreadPoolExecutor(len(chunks)) as pool:
        return [h for part in pool.map(run, chunks) for h in part]

def snapshot_tree(repo, root, files, hashes=None,
                  index_name=SNAPSHOT_INDEX_NAME, index_re=SNAPSHOT_INDEX_RE):
    """The tree id of `files` (paths under `root`) stored in `repo`. `hashes` gives the
    blob id of each file when the caller knows them; otherwise each file is hashed
    straight from its folder into git with its bytes exact. git never writes to that
    folder. The index is the only temporary item, and it is removed after."""
    repo, root = Path(repo), Path(root)
    index = repo / index_name
    env = dict(os.environ, GIT_DIR=str(repo), GIT_INDEX_FILE=str(index))

    def g(*args, stdin=None):
        return subprocess.run(["git", *args], env=env, check=True, input=stdin,
                              capture_output=True, text=True)

    if index.exists():
        remove_file(index, repo, index_re)   # left behind by a crashed run
    try:
        if files:
            if hashes is None:
                hashes = hash_files(repo, files)
            if len(hashes) != len(files):
                raise SnapshotError(f"git hashed {len(hashes)} of {len(files)} files")
            entries = "".join(f"100644 {h}\t{Path(f).relative_to(root).as_posix()}\0"
                              for f, h in zip(files, hashes))
            g("update-index", "--add", "-z", "--index-info", stdin=entries)
        return g("write-tree").stdout.strip()
    finally:
        if index.exists():
            remove_file(index, repo, index_re)

def commit_tree(repo, tree, parent, message):
    """A new commit of `tree` on `parent` (or none) in `repo`; no ref moves."""
    args = ["git", "-c", "user.name=pdx-audit", "-c", "user.email=pdx-audit@localhost",
            "--git-dir", str(repo), "commit-tree", tree]
    if parent:
        args += ["-p", parent]
    args += ["-m", message]
    return subprocess.run(args, check=True, capture_output=True, text=True).stdout.strip()

def _version_key(tag: str):
    nums = tuple(int(n) for n in re.findall(r"\d+", tag))
    suffix = re.sub(r"[\d.]+", "", tag)
    return (nums, 0 if suffix else 1, suffix)

# The game files a commit records: script, localization and GUI, plus the small text
# formats mods also replace whole (map data, shaders, entity assets). A commit made
# before a format was added holds none of it; the same-path file audit reads a
# format only from the commits that hold it.
TRACKED_EXTS = (".txt", ".yml", ".gui", ".csv", ".map", ".shader", ".fxh", ".asset")


def tracked_files(root: Path, workers=IO_WORKERS) -> list[Path]:
    """Every TRACKED_EXTS file under `root`, sorted, from one pass over the folder.
    Each level of folders is read in parallel. Like rglob, it does not follow
    symlinked folders."""
    def scan(d):
        dirs, files = [], []
        with os.scandir(d) as it:
            for e in it:
                if e.is_dir(follow_symlinks=False):
                    dirs.append(e.path)
                elif e.name.endswith(TRACKED_EXTS) and e.is_file():
                    files.append(Path(e.path))
        return dirs, files

    out, level = [], [str(root)]
    with ThreadPoolExecutor(workers) as pool:
        while level:
            nxt = []
            for dirs, files in pool.map(scan, level):
                nxt += dirs
                out += files
            level = nxt
    return sorted(out)

def pack_loose_objects(repo: Path) -> None:
    """Move the loose objects of `repo` into a pack. git checks each loose object as a
    separate file, which is slow on a WSL or network mount; a pack is one file."""
    r = subprocess.run(["git", "--git-dir", str(repo), "repack", "-d", "-q"],
                       capture_output=True, text=True)
    if r.returncode:
        print(f"Warning: git repack failed; the next --commit is slower: "
              f"{r.stderr.strip()}", file=sys.stderr)

def _load_commit_stat(repo: Path, root: Path, head_tree: str) -> dict:
    """{relative path: [size, mtime_ns, blob id]} from the last --commit, or {} when the
    file is missing, unreadable, for another game folder or for another tree."""
    import json
    try:
        data = json.loads((repo / COMMIT_STAT_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if (not isinstance(data, dict) or data.get("version") != COMMIT_STAT_VERSION
            or data.get("game_root") != str(root) or data.get("tree") != head_tree
            or not isinstance(data.get("files"), dict)
            or not isinstance(data.get("stat_ns"), int)):
        return {}
    cutoff = data["stat_ns"] - RACY_WINDOW_NS
    return {rel: v for rel, v in data["files"].items()
            if isinstance(v, list) and len(v) == 3 and v[1] < cutoff}

def _save_commit_stat(repo: Path, root: Path, tree: str, stat_ns: int, files: dict) -> None:
    """Write the stat file atomically. A failure costs only a full hash next time."""
    import json
    path = repo / COMMIT_STAT_NAME
    tmp = repo / (COMMIT_STAT_NAME + ".tmp")
    try:
        tmp.write_text(json.dumps({"version": COMMIT_STAT_VERSION, "game_root": str(root),
                                   "tree": tree, "stat_ns": stat_ns, "files": files}),
                       encoding="utf-8")
        os.replace(tmp, path)
    except OSError as e:
        print(f"Warning: could not write {path}: {e}", file=sys.stderr)

def _stat_all(files, workers=IO_WORKERS):
    def one(f):
        st = os.stat(f)
        return st.st_size, st.st_mtime_ns
    with ThreadPoolExecutor(workers) as pool:
        return list(pool.map(one, files))

def _head_blobs(repo: Path, head: str) -> dict:
    """{path: blob id} of every file in `head`."""
    out = subprocess.run(["git", "--git-dir", str(repo), "ls-tree", "-r", "-z", head],
                         check=True, capture_output=True, text=True).stdout
    blobs = {}
    for rec in out.split("\0"):
        if "\t" in rec:
            meta, path = rec.split("\t", 1)
            blobs[path] = meta.split()[2]
    return blobs

def commit_hashes(repo: Path, root: Path, files: list[Path], head: str | None):
    """(blob ids of `files` in order, stat entries to save, stat pass start time, how
    many files git hashed). A file keeps the blob id of the newest commit only when its
    size and mtime match the last --commit and that blob is still in the newest commit;
    every other file is hashed."""
    import time
    head_tree = git(repo, "rev-parse", "HEAD^{tree}").strip() if head else ""
    cached = _load_commit_stat(repo, root, head_tree) if head else {}
    blobs = _head_blobs(repo, head) if cached else {}
    stat_ns = time.time_ns()
    stats = _stat_all(files)
    rels = [f.relative_to(root).as_posix() for f in files]
    hashes, dirty = [None] * len(files), []
    for i, (rel, (size, mtime)) in enumerate(zip(rels, stats)):
        c = cached.get(rel)
        if c and c[0] == size and c[1] == mtime and blobs.get(rel) == c[2]:
            hashes[i] = c[2]
        else:
            dirty.append(i)
    for i, h in zip(dirty, hash_files(repo, [files[i] for i in dirty])):
        hashes[i] = h
    entries = {rel: [size, mtime, h] for rel, (size, mtime), h in zip(rels, stats, hashes)}
    return hashes, entries, stat_ns, len(dirty)


def do_commit(repo: Path, tag: str, patch: str,
              game_root_arg: str | None = None) -> None:
    """Commit a vanilla install's TRACKED_EXTS files into the tracker."""
    root = game_root(game_root_arg)
    if not root.is_dir():
        print(f"Error: game directory not found: {root}\n"
              "Point pdx-audit at the game's 'game' directory with "
              "`pdx-audit --set game_root <path>`, or pass --game-root for one run.",
              file=sys.stderr)
        sys.exit(1)

    if not (repo / "HEAD").is_file():
        if repo.exists() and any(repo.iterdir()):
            print(f"Error: {repo} is not a tracker repository and is not empty; nothing was "
                  f"written. Point pdx-audit at a tracker, or at a new path, with "
                  f"`pdx-audit --set vanilla_repo <path>`.", file=sys.stderr)
            sys.exit(1)
        repo.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "init", "--bare", "--quiet", str(repo)], check=True)
        subprocess.run(["git", "--git-dir", str(repo), "symbolic-ref",
                        "HEAD", "refs/heads/master"], check=True)
        print(f"Created tracker repo: {repo}")

    head = git(repo, "rev-parse", "--verify", "--quiet", "HEAD").strip()
    if has_work_tree(repo) or (head and game_prefix(repo, head) not in ("", None)):
        print(f"Error: {repo} is a git repository of the game install, not a tracker that "
              f"--commit made; nothing was written. Commit each new version with git in "
              f"that repository. pdx-audit reads each commit that holds the game folder.",
              file=sys.stderr)
        sys.exit(1)

    tag_exists = subprocess.run(
        ["git", "--git-dir", str(repo), "rev-parse", "--verify", "--quiet",
         f"refs/tags/{tag}"], capture_output=True).returncode == 0
    if tag_exists:
        print(f"Error: tag '{tag}' already exists in the tracker.", file=sys.stderr)
        sys.exit(1)

    existing = subprocess.run(
        ["git", "--git-dir", str(repo), "tag", "-l"],
        capture_output=True, text=True).stdout.split()
    if existing:
        newest = max(existing, key=_version_key)
        if _version_key(tag) < _version_key(newest):
            print(f"Error: '{tag}' is older than the newest tracked version "
                  f"('{newest}'), and versions must be recorded oldest "
                  "first. To back-populate history, commit the old versions "
                  "in order into a new tracker (pass --vanilla-repo with a new "
                  "path), then commit the current version last.",
                  file=sys.stderr)
            sys.exit(1)

    print(f"Committing {root} as {tag}...")
    files = tracked_files(root)
    n_files = len(files)
    try:
        hashes, stat_entries, stat_ns, n_hashed = commit_hashes(repo, root, files, head)
        tree = snapshot_tree(repo, root, files, hashes)
    except SnapshotError:
        print("Error: git did not hash every game file; nothing committed.",
              file=sys.stderr)
        sys.exit(1)
    print(f"Hashed {n_hashed} new or changed files; reused {n_files - n_hashed}.")

    if head and git(repo, "rev-parse", "HEAD^{tree}").strip() == tree:
        _save_commit_stat(repo, root, tree, stat_ns, stat_entries)
        print("No changes from the previous commit; nothing committed.")
        return
    msg = f"{tag} {patch}".strip()
    commit = commit_tree(repo, tree, head or None, msg)
    subprocess.run(["git", "--git-dir", str(repo), "update-ref", "refs/heads/master", commit],
                   check=True, capture_output=True)
    subprocess.run(["git", "--git-dir", str(repo), "tag", tag], check=True, capture_output=True)
    _save_commit_stat(repo, root, tree, stat_ns, stat_entries)
    pack_loose_objects(repo)

    print(f"Done: {msg} ({n_files} files).")
    tags = subprocess.run(["git", "--git-dir", str(repo), "tag", "-l",
                           "--sort=-v:refname"], capture_output=True, text=True)
    recent = " ".join(tags.stdout.split()[:5])
    print(f"Tracked versions (newest first): {recent}")
