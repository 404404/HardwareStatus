#!/usr/bin/env python3
"""Create, verify, inventory, and restore explicit offline Server state snapshots.

Inventory is explicitly best-effort metadata unless --consistent is requested.
Consistent create/restore requires --apply and an operator-established
lifecycle freeze. The tool scopes Server-process checks to resolved state paths,
holds compatible writer locks, and rechecks during the operation. It cannot
prevent an external supervisor from starting a legacy Server; deployment
control must keep the target stopped and restart-disabled for the full window.
"""

from __future__ import annotations

import argparse
import base64
import errno
import fcntl
import hashlib
import json
import os
import pathlib
import re
import stat
import sys
import tarfile
import tempfile
import time
from datetime import datetime, timezone
from typing import NamedTuple


LOCK_NAME = ".hardwarestatus-server-writer.lock"
MANIFEST_NAME = "META/manifest.json"
MAX_FILE_BYTES = 128 << 20
MAX_TOTAL_BYTES = 1024 << 20
MAX_ARCHIVE_BYTES = MAX_TOTAL_BYTES + (16 << 20)
MAX_MANIFEST_BYTES = 16 << 20
MAX_MEMBERS = 20_000
MAX_PROC_ENTRIES = 262_144
MAX_FDS_PER_PROCESS = 65_536
MAX_XATTR_BYTES_PER_ENTRY = 256 << 10
MAX_XATTR_BYTES_TOTAL = 8 << 20
LABEL_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
UNSUPPORTED_ACL_XATTR_PREFIXES = (
    "system.syno_acl_",
    "system.posix_acl_",
    "trusted.syno_acl_",
    "trusted.posix_acl_",
)
UNSUPPORTED_ACL_XATTR_NAMES = {
    "system.nfs4_acl",
    "security.nfs4_acl",
    "trusted.nfs4_acl",
    "security.ntacl",
    "trusted.ntacl",
    "user.ntacl",
}
SERVER_STATE_ENV = {
    "stats": ("HARDWARESTATUS_STATS_PATH", "STATS_PATH"),
    "state": ("HARDWARESTATUS_PERSISTENCE_PATH", "PERSISTENCE_PATH"),
    "tokens": ("HARDWARESTATUS_TOKENS_STATE_PATH", "TOKENS_STATE_PATH"),
}
SERVER_STATE_FLAGS = {"--stats": "stats", "-stats": "stats", "--state": "state", "-state": "state",
                      "--tokens-state": "tokens", "-tokens-state": "tokens"}
SERVER_DEFAULT_PATHS = {
    "stats": "/app/data/stats.json",
    "state": "/app/data/state-v2.json",
    "tokens": "/app/data/tokens-state-v1.json",
}
SERVER_EXECUTABLE_NAMES = {"hardwarestatus-server", "serverstatus", "hermesstatus-server"}
SECRET_KEY_RE = re.compile(
    r"(?i)^(authorization|admin[_-]?token|api[_-]?key|password|secret|token|"
    r"token[_-]?secret|access[_-]?token|refresh[_-]?token|reporter[_-]?token|"
    r"device[_-]?token|client[_-]?secret|private[_-]?key|cookie|bearer)$"
)
SECRET_MATERIAL_RE = re.compile(
    rb"(?i)(-----BEGIN [A-Z ]*PRIVATE KEY-----|"
    rb"\bBearer\s+[A-Za-z0-9._~+/=-]{16,}|"
    rb"[\"']?(?:authorization|admin[_-]?token|api[_-]?key|password|secret|token|"
    rb"access[_-]?token|refresh[_-]?token|reporter[_-]?token|device[_-]?token|"
    rb"client[_-]?secret|private[_-]?key|cookie)[\"']?\s*:)"
)
SENSITIVE_FILE_RE = re.compile(r"(?i)(?:\.pem|\.key|\.p12|\.pfx|\.crt|\.cer|\.env)$")


class SnapshotError(ValueError):
    pass


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _unsupported_acl_xattr_names(names) -> list[str]:
    return sorted({
        name for name in names
        if isinstance(name, str) and (
            name.lower().startswith(UNSUPPORTED_ACL_XATTR_PREFIXES)
            or name.lower() in UNSUPPORTED_ACL_XATTR_NAMES
        )
    })


def _reject_unsupported_acl_xattrs(names, *, context: str) -> None:
    if _unsupported_acl_xattr_names(names):
        raise SnapshotError(f"{context} contains unsupported POSIX or DSM ACL metadata")


def _check_acl_metadata_supported(path: pathlib.Path, *, context: str) -> None:
    try:
        names = os.listxattr(path, follow_symlinks=False)
    except (AttributeError, OSError) as exc:
        raise SnapshotError(f"{context} permission metadata could not be completely inspected") from exc
    _reject_unsupported_acl_xattrs(names, context=context)


def _read_xattrs(path: pathlib.Path) -> list[dict[str, str]]:
    if not hasattr(os, "listxattr") or not hasattr(os, "getxattr"):
        raise SnapshotError("extended attribute and ACL inspection is unsupported")
    try:
        names = sorted(os.listxattr(path, follow_symlinks=False))
        if len(names) > 256:
            raise SnapshotError("extended attribute count exceeds the safety limit")
        _reject_unsupported_acl_xattrs(names, context="source state")
        result = []
        total = 0
        for name in names:
            if not isinstance(name, str) or not name or "\0" in name:
                raise SnapshotError("extended attribute name is invalid")
            if any(SECRET_KEY_RE.fullmatch(part) for part in re.split(r"[./:_-]+", name)):
                raise SnapshotError("secret-like extended attribute name found; refusing archive")
            value = os.getxattr(path, name, follow_symlinks=False)
            if (len(value) > MAX_XATTR_BYTES_PER_ENTRY or SECRET_MATERIAL_RE.search(value)):
                raise SnapshotError("extended attribute is oversized or contains secret-like material")
            total += len(value)
            result.append({
                "name_b64": base64.b64encode(name.encode("utf-8")).decode("ascii"),
                "value_b64": base64.b64encode(value).decode("ascii"),
            })
        if total > MAX_XATTR_BYTES_PER_ENTRY:
            raise SnapshotError("extended attributes exceed the per-entry safety limit")
        return result
    except SnapshotError:
        raise
    except OSError as exc:
        raise SnapshotError("extended attributes or DSM ACL could not be completely read") from exc


def _decode_xattrs(value) -> list[tuple[str, bytes]]:
    if not isinstance(value, list) or len(value) > 256:
        raise SnapshotError("snapshot extended attribute manifest is invalid")
    result = []
    names = set()
    total = 0
    for item in value:
        if not isinstance(item, dict) or set(item) != {"name_b64", "value_b64"}:
            raise SnapshotError("snapshot extended attribute entry is invalid")
        try:
            name_bytes = base64.b64decode(item["name_b64"], validate=True)
            attr_name = name_bytes.decode("utf-8", "strict")
            attr_value = base64.b64decode(item["value_b64"], validate=True)
        except (TypeError, ValueError, UnicodeDecodeError) as exc:
            raise SnapshotError("snapshot extended attribute encoding is invalid") from exc
        if not attr_name or "\0" in attr_name or attr_name in names:
            raise SnapshotError("snapshot extended attribute name is invalid or duplicated")
        if (len(attr_value) > MAX_XATTR_BYTES_PER_ENTRY or SECRET_MATERIAL_RE.search(attr_value)
                or any(SECRET_KEY_RE.fullmatch(part) for part in re.split(r"[./:_-]+", attr_name))):
            raise SnapshotError("snapshot extended attribute is unsafe")
        names.add(attr_name)
        total += len(attr_value)
        result.append((attr_name, attr_value))
    if total > MAX_XATTR_BYTES_PER_ENTRY:
        raise SnapshotError("snapshot extended attributes exceed the per-entry safety limit")
    return result


def _apply_xattrs(path: pathlib.Path, expected: list[dict[str, str]]) -> None:
    desired = dict(_decode_xattrs(expected))
    if not hasattr(os, "listxattr") or not hasattr(os, "setxattr") or not hasattr(os, "removexattr"):
        raise SnapshotError("extended attribute and ACL restoration is unsupported")
    try:
        existing = set(os.listxattr(path, follow_symlinks=False))
        for name in sorted(existing - set(desired)):
            os.removexattr(path, name, follow_symlinks=False)
        for name, value in desired.items():
            os.setxattr(path, name, value, follow_symlinks=False)
        actual = {name: os.getxattr(path, name, follow_symlinks=False) for name in os.listxattr(path, follow_symlinks=False)}
    except OSError as exc:
        raise SnapshotError("extended attributes or DSM ACL could not be completely restored") from exc
    if actual != desired:
        raise SnapshotError("restored extended attributes do not match the source")


def parse_data_dir(value: str) -> tuple[str, pathlib.Path]:
    if "=" not in value:
        raise argparse.ArgumentTypeError("data directories must use LABEL=ABSOLUTE_PATH")
    label, raw_path = value.split("=", 1)
    path = pathlib.Path(raw_path)
    if not LABEL_RE.fullmatch(label) or not path.is_absolute() or path != pathlib.Path(os.path.normpath(raw_path)):
        raise argparse.ArgumentTypeError("data directory label or absolute path is invalid")
    return label, path


def parse_device_state_file(value: str) -> str:
    if "=" not in value:
        raise argparse.ArgumentTypeError("Device v2 state files must use LABEL=RELATIVE_PATH")
    label, relative_path = value.split("=", 1)
    if not LABEL_RE.fullmatch(label):
        raise argparse.ArgumentTypeError("Device v2 state file label is invalid")
    try:
        return str(_safe_archive_path(f"data/{label}/{relative_path}"))
    except SnapshotError as exc:
        raise argparse.ArgumentTypeError("Device v2 state file path is invalid") from exc


def reject_symlink_path(path: pathlib.Path) -> None:
    current = pathlib.Path(path.anchor)
    for part in path.parts[1:]:
        current = current / part
        try:
            info = os.lstat(current)
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode):
            raise SnapshotError("path contains a symbolic link")


def _decode_mount_field(value: str) -> str:
    return re.sub(r"\\([0-7]{3})", lambda match: chr(int(match.group(1), 8)), value)


class MountInfoEntry(NamedTuple):
    mount_id: int
    parent_id: int
    raw_device: tuple[int, int]
    root: pathlib.PurePosixPath
    mount_point: pathlib.PurePosixPath
    filesystem: str


def _parse_mountinfo(mountinfo: str) -> list[MountInfoEntry]:
    entries = []
    seen_ids = set()
    for line in mountinfo.splitlines():
        fields = line.split()
        try:
            separator = fields.index("-")
            if (not fields[0].isdecimal() or not fields[1].isdecimal()
                    or not re.fullmatch(r"[0-9]+:[0-9]+", fields[2])):
                raise ValueError
            mount_id = int(fields[0])
            parent_id = int(fields[1])
            major_text, minor_text = fields[2].split(":", 1)
            raw_device = (int(major_text), int(minor_text))
            root_text = _decode_mount_field(fields[3])
            mount_point_text = _decode_mount_field(fields[4])
            filesystem = fields[separator + 1]
        except (ValueError, IndexError) as exc:
            raise SnapshotError("Server mount namespace metadata is malformed") from exc
        root = pathlib.PurePosixPath(root_text)
        mount_point = pathlib.PurePosixPath(mount_point_text)
        if (separator < 6 or len(fields) < separator + 4 or mount_id <= 0 or parent_id <= 0
                or mount_id in seen_ids or min(raw_device) < 0 or not filesystem
                or not root.is_absolute() or not mount_point.is_absolute()
                or str(root) != root_text or str(mount_point) != mount_point_text
                or ".." in root.parts or ".." in mount_point.parts):
            raise SnapshotError("Server mount namespace metadata is malformed")
        seen_ids.add(mount_id)
        entries.append(MountInfoEntry(mount_id, parent_id, raw_device, root, mount_point, filesystem))
    if not entries:
        raise SnapshotError("Server mount namespace metadata is empty")
    return entries


def _mount_entries_for_path(path: pathlib.PurePosixPath, mountinfo: str) -> list[MountInfoEntry]:
    matches = [entry for entry in _parse_mountinfo(mountinfo)
               if path == entry.mount_point or entry.mount_point in path.parents]
    if not matches:
        raise SnapshotError("Server persistence path has no verifiable mount namespace entry")
    longest = max(len(entry.mount_point.parts) for entry in matches)
    return [entry for entry in matches if len(entry.mount_point.parts) == longest]


def _fd_mount_id(fd: int) -> int:
    """Read the kernel-provided mount ID for an opened path (available since Linux 3.15)."""
    try:
        raw = pathlib.Path("/proc/self/fdinfo", str(fd)).read_text(encoding="ascii")
    except OSError as exc:
        raise SnapshotError("cannot read file-descriptor mount identity") from exc
    if len(raw) > 64 << 10:
        raise SnapshotError("file-descriptor mount identity exceeds the safety limit")
    values = []
    for line in raw.splitlines():
        key, separator, value = line.partition(":")
        if separator and key.strip() == "mnt_id":
            value = value.strip()
            if not value.isdecimal():
                raise SnapshotError("file-descriptor mount identity is malformed")
            values.append(int(value))
    if len(values) != 1 or values[0] <= 0:
        raise SnapshotError("file-descriptor mount identity is unavailable or ambiguous")
    return values[0]


def _open_namespace_directory(root_link: pathlib.Path, path: pathlib.PurePosixPath) -> int:
    """Pin the resolved directory reached through /proc/PID/root."""
    flags = getattr(os, "O_PATH", os.O_RDONLY) | os.O_DIRECTORY | getattr(os, "O_CLOEXEC", 0)
    process_path = pathlib.Path(str(root_link) + str(path))
    try:
        fd = os.open(process_path, flags)
    except OSError as exc:
        raise SnapshotError("cannot resolve Server state path through its mount namespace") from exc
    if not stat.S_ISDIR(os.fstat(fd).st_mode):
        os.close(fd)
        raise SnapshotError("Server persistence parent is not a directory")
    return fd


def _validated_process_directory(
    root_link: pathlib.Path, path: pathlib.PurePosixPath, mountinfo: str
) -> os.stat_result:
    """Validate the selected mount using mnt_id, then validate its filesystem device identity.

    mountinfo major:minor is the raw device number. Btrfs may report a cooked
    per-subvolume st_dev through stat. Only accept that mismatch when fdinfo
    pins the exact mountinfo record and the path and that record's mount point
    have the same cooked st_dev. Directory overlap continues to use device and
    inode object identities, never mount IDs or filesystem UUIDs alone.
    """
    path_fd = _open_namespace_directory(root_link, path)
    try:
        info = os.fstat(path_fd)
        if not stat.S_ISDIR(info.st_mode):
            raise SnapshotError("Server persistence parent is not a directory")
        mount_id = _fd_mount_id(path_fd)
        candidates = _mount_entries_for_path(path, mountinfo)
        selected = [entry for entry in candidates if entry.mount_id == mount_id]
        if len(selected) != 1:
            raise SnapshotError("opened Server path does not match a unique mountinfo entry")
        entry = selected[0]
        cooked_device = (os.major(info.st_dev), os.minor(info.st_dev))
        if cooked_device != entry.raw_device:
            if entry.filesystem != "btrfs":
                raise SnapshotError("Server state path disagrees with mount namespace metadata")
            mount_fd = _open_namespace_directory(root_link, entry.mount_point)
            try:
                mount_info = os.fstat(mount_fd)
                mount_id_at_point = _fd_mount_id(mount_fd)
                if (mount_id_at_point != entry.mount_id
                        or not stat.S_ISDIR(mount_info.st_mode)
                        or mount_info.st_dev != info.st_dev):
                    raise SnapshotError("Btrfs cooked device mapping cannot be verified")
            finally:
                os.close(mount_fd)
        return info
    finally:
        os.close(path_fd)


def _server_state_paths(argv: list[str], environ: dict[str, str]) -> list[pathlib.PurePosixPath]:
    """Resolve only persistence path inputs; never expose the process environment."""
    env_values = {}
    for name, aliases in SERVER_STATE_ENV.items():
        present = [(key, environ[key].strip()) for key in aliases if key in environ]
        if len(present) == 2 and present[0][1] != present[1][1]:
            raise SnapshotError("Server state path environment aliases conflict")
        env_values[name] = present[0][1] if present else ""

    flag_values = {}
    index = 1
    while index < len(argv):
        argument = argv[index]
        if argument == "--":
            break
        key, separator, inline_value = argument.partition("=")
        state_name = SERVER_STATE_FLAGS.get(key)
        if state_name is None:
            index += 1
            continue
        if separator:
            value = inline_value
        elif index + 1 < len(argv):
            index += 1
            value = argv[index]
        else:
            raise SnapshotError("Server persistence path flag is incomplete")
        flag_values[state_name] = value
        index += 1

    stats_explicit = bool(flag_values.get("stats", env_values["stats"]))
    values = {
        "stats": flag_values.get("stats", env_values["stats"]) or SERVER_DEFAULT_PATHS["stats"],
        "state": flag_values.get("state", env_values["state"]),
        "tokens": flag_values.get("tokens", env_values["tokens"]) or SERVER_DEFAULT_PATHS["tokens"],
    }
    if not values["state"]:
        values["state"] = values["stats"] + ".state-v2" if stats_explicit else SERVER_DEFAULT_PATHS["state"]

    paths = []
    for value in values.values():
        path = pathlib.PurePosixPath(value)
        if (not path.is_absolute() or str(path) != value or ".." in path.parts
                or "" in path.parts[1:]):
            raise SnapshotError("Server persistence path is not a normalized absolute path")
        paths.append(path)
    return paths


def _directory_is_ancestor(ancestor: pathlib.Path, descendant: pathlib.Path) -> bool:
    try:
        ancestor_info = os.stat(ancestor)
        if not stat.S_ISDIR(ancestor_info.st_mode):
            return False
        current = descendant
        while True:
            info = os.stat(current)
            if stat.S_ISDIR(info.st_mode) and (info.st_dev, info.st_ino) == (ancestor_info.st_dev, ancestor_info.st_ino):
                return True
            if current.parent == current:
                return False
            current = current.parent
    except OSError as exc:
        raise SnapshotError("cannot resolve Server state path through its mount namespace") from exc


def _proc_start_time(path: pathlib.Path) -> bytes:
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        raise
    except OSError as exc:
        if exc.errno in (errno.ESRCH, errno.ENOENT):
            raise FileNotFoundError from exc
        raise SnapshotError("cannot pin process identity while checking state writers") from exc
    close = raw.rfind(b")")
    if close < 0:
        raise SnapshotError("process identity metadata is malformed")
    fields = raw[close + 2:].split()
    # /proc/PID/stat starts with field 3 (state); starttime is field 22.
    if len(fields) <= 19 or not fields[19].isdigit():
        raise SnapshotError("process identity metadata is incomplete")
    return fields[19]


def _process_mount_namespace(process: pathlib.Path) -> str:
    return os.readlink(process / "ns/mnt")


def _process_mountinfo(process: pathlib.Path) -> str:
    return (process / "mountinfo").read_text(encoding="utf-8")


def _process_root_identity(process: pathlib.Path) -> tuple[int, int]:
    info = os.stat(process / "root")
    if not stat.S_ISDIR(info.st_mode):
        raise SnapshotError("Server process root is not a directory")
    return info.st_dev, info.st_ino


def _server_state_environment(raw: bytes) -> dict[str, str]:
    if len(raw) > 4 << 20:
        raise SnapshotError("Server process environment exceeds inspection limits")
    allowed = {alias for aliases in SERVER_STATE_ENV.values() for alias in aliases}
    result = {}
    try:
        for part in raw.split(b"\0"):
            if not part:
                continue
            key, sep, value = part.partition(b"=")
            if sep and key.decode("ascii", "strict") in allowed:
                result[key.decode("ascii", "strict")] = os.fsdecode(value)
    except UnicodeError as exc:
        raise SnapshotError("Server persistence environment could not be decoded safely") from exc
    return result


def _collect_target_objects(roots: list[pathlib.Path]) -> set[tuple[int, int]]:
    objects = set()
    for root in roots:
        reject_symlink_path(root)
        try:
            for current, dirs, files in os.walk(root, topdown=True, onerror=_walk_error, followlinks=False):
                base = pathlib.Path(current)
                info = os.stat(base, follow_symlinks=False)
                objects.add((info.st_dev, info.st_ino))
                for name in dirs + files:
                    path = base / name
                    info = os.lstat(path)
                    if stat.S_ISLNK(info.st_mode):
                        raise SnapshotError("state tree contains a symbolic link")
                    objects.add((info.st_dev, info.st_ino))
                    if len(objects) > MAX_MEMBERS + len(roots) + 1:
                        raise SnapshotError("target state tree exceeds the process-check object limit")
        except OSError as exc:
            raise SnapshotError("cannot completely inspect target state paths") from exc
    return objects


def _directory_tree_intersects(root: pathlib.Path, target_objects: set[tuple[int, int]]) -> bool:
    """Detect hidden aliases, retrying only a complete scan after a vanished writer temp file."""
    temp_name = re.compile(r"(?:\.hermesstatus-(?:state|preflight)-[0-9a-f]{32}|\.(?:serverstatus|hardwarestatus-stats-preflight)-[0-9]+)\.tmp\Z")
    try:
        root_info = os.stat(root)
        root_identity = (root_info.st_dev, root_info.st_ino)
        if not stat.S_ISDIR(root_info.st_mode):
            raise SnapshotError("Server persistence root is not a directory")
        for attempt in range(4):
            inspected = 0
            retry = False
            for current, dirs, files in os.walk(root, topdown=True, onerror=_walk_error, followlinks=False):
                base = pathlib.Path(current)
                info = os.stat(base)
                if (info.st_dev, info.st_ino) in target_objects:
                    return True
                inspected += 1
                for name in dirs + files:
                    path = base / name
                    try:
                        child = os.lstat(path)
                    except FileNotFoundError as exc:
                        # Only a known atomic-write temporary *file* may trigger a
                        # retry. Never skip the entry or accept a partial walk.
                        if name not in files or not temp_name.fullmatch(name) or attempt == 3:
                            raise SnapshotError(
                                "cannot completely resolve Server persistence-tree aliases "
                                f"(operation=lstat, errno={exc.errno}, entry=unresolved)"
                            ) from exc
                        retry = True
                        break
                    if stat.S_ISLNK(child.st_mode):
                        raise SnapshotError("Server persistence tree contains an unresolved symbolic-link alias")
                    if (child.st_dev, child.st_ino) in target_objects:
                        return True
                    inspected += 1
                    if inspected > MAX_MEMBERS + 1:
                        raise SnapshotError("Server persistence tree exceeds the path-overlap inspection limit")
                if retry:
                    break
            current_info = os.stat(root)
            if (current_info.st_dev, current_info.st_ino) != root_identity:
                raise SnapshotError("Server persistence directory identity changed during alias scan")
            if not retry:
                return False
            # The entire tree is walked again. Process start time, root and
            # mount namespace are rechecked by active_server_processes.
            time.sleep(0.01)
    except SnapshotError:
        raise
    except OSError as exc:
        raise SnapshotError(
            "cannot completely resolve Server persistence-tree aliases "
            f"(operation=tree-scan, errno={exc.errno})"
        ) from exc
    raise SnapshotError("cannot completely resolve Server persistence-tree aliases")


def _process_is_server(argv: list[str], comm: str, exe: str) -> bool:
    names = {pathlib.Path(value.split(" (deleted)", 1)[0]).name for value in (argv[0] if argv else "", comm, exe)}
    return bool(names & SERVER_EXECUTABLE_NAMES)


def active_server_processes(
    roots: list[pathlib.Path], proc_root: pathlib.Path = pathlib.Path("/proc")
) -> list[int]:
    if not proc_root.is_dir():
        raise SnapshotError("cannot verify active Server writers on this platform")
    conflicts = []
    current_pid = os.getpid()
    try:
        processes = sorted(proc_root.iterdir(), key=lambda item: item.name)
    except OSError as exc:
        raise SnapshotError("cannot completely inspect process table for active Server writers") from exc
    if len(processes) > MAX_PROC_ENTRIES:
        raise SnapshotError("process table exceeds the writer-check safety limit")
    target_objects = _collect_target_objects(roots)
    for item in processes:
        if not item.name.isdecimal() or int(item.name) == current_pid:
            continue
        pid = int(item.name)
        try:
            process_start = _proc_start_time(item / "stat")
            raw = (item / "cmdline").read_bytes()
            if len(raw) > 1 << 20:
                raise SnapshotError("process command line exceeds the inspection limit")
            argv = [os.fsdecode(value) for value in raw.split(b"\0") if value]
            comm = (item / "comm").read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            continue
        except PermissionError as exc:
            raise SnapshotError("cannot inspect a process to rule out an active state writer") from exc
        except OSError as exc:
            if exc.errno in (errno.ESRCH, errno.ENOENT):
                continue
            raise SnapshotError("cannot inspect a process to rule out an active state writer") from exc
        except UnicodeError as exc:
            raise SnapshotError("process identity could not be decoded safely") from exc
        try:
            exe = os.readlink(item / "exe")
        except FileNotFoundError:
            continue
        except PermissionError as exc:
            raise SnapshotError("cannot verify a process executable identity") from exc
        except OSError as exc:
            if exc.errno in (errno.ESRCH, errno.ENOENT):
                continue
            raise SnapshotError("cannot verify a process executable identity") from exc

        is_server = _process_is_server(argv, comm, exe)
        if is_server:
            try:
                raw_env = (item / "environ").read_bytes()
                raw_mountinfo = _process_mountinfo(item)
                mount_namespace = _process_mount_namespace(item)
                root_link = item / "root"
                root_identity = _process_root_identity(item)
                if len(raw_mountinfo) > 4 << 20 or not mount_namespace:
                    raise SnapshotError("Server process namespace metadata exceeds inspection limits")
                environ = _server_state_environment(raw_env)
                state_paths = _server_state_paths(argv, environ)
                checked_server_directories = set()
                for state_path in state_paths:
                    process_directory = pathlib.Path(str(root_link) + str(state_path.parent))
                    directory_info = _validated_process_directory(root_link, state_path.parent, raw_mountinfo)
                    process_identity = (directory_info.st_dev, directory_info.st_ino)
                    overlaps = process_identity in target_objects or any(
                        _directory_is_ancestor(root, process_directory)
                        or _directory_is_ancestor(process_directory, root)
                        for root in roots
                    )
                    if process_identity not in checked_server_directories:
                        try:
                            overlaps = overlaps or _directory_tree_intersects(process_directory, target_objects)
                        except SnapshotError as exc:
                            device, inode = process_identity
                            raise SnapshotError(
                                f"{exc} (pid={pid}, starttime={process_start.decode('ascii')}, "
                                f"namespace={mount_namespace}, directory={os.major(device)}:{os.minor(device)}:{inode})"
                            ) from exc
                        checked_server_directories.add(process_identity)
                    if overlaps:
                        conflicts.append(pid)
                        break
                    # File-level bind mounts may alias a file while their parent
                    # directory is a different container path.
                    process_file = pathlib.Path(str(root_link) + str(state_path))
                    try:
                        file_info = os.stat(process_file)
                    except FileNotFoundError:
                        file_info = None
                    if file_info and (file_info.st_dev, file_info.st_ino) in target_objects:
                        conflicts.append(pid)
                        break
            except SnapshotError:
                raise
            except (OSError, UnicodeError, ValueError) as exc:
                if isinstance(exc, PermissionError):
                    raise SnapshotError("cannot inspect Server configuration or mount namespace") from exc
                raise SnapshotError("cannot determine whether a Server uses the target state directory") from exc

        # File descriptors are a supplementary signal only. Configured Server
        # paths and mount identities above are authoritative for named Servers;
        # a lifecycle freeze remains mandatory because an atomic writer may not
        # have a state file open at the instant of inspection.
        fd_dir = item / "fd"
        try:
            descriptors = list(fd_dir.iterdir())
        except FileNotFoundError:
            continue
        except PermissionError as exc:
            raise SnapshotError("cannot inspect process descriptors to rule out an active state writer") from exc
        except OSError as exc:
            if exc.errno in (errno.ESRCH, errno.ENOENT):
                continue
            raise SnapshotError("cannot inspect process descriptors to rule out an active state writer") from exc
        if len(descriptors) > MAX_FDS_PER_PROCESS:
            raise SnapshotError("process descriptor count exceeds the writer-check safety limit")
        for descriptor in descriptors:
            try:
                target_before = os.readlink(descriptor)
            except FileNotFoundError:
                continue  # The process exited or closed the descriptor during inspection.
            except PermissionError as exc:
                raise SnapshotError("cannot inspect a process descriptor to rule out an active state writer") from exc
            except OSError as exc:
                if exc.errno in (errno.ESRCH, errno.ENOENT):
                    continue
                raise SnapshotError("cannot inspect a process descriptor to rule out an active state writer") from exc
            try:
                fd_info = os.stat(descriptor)
            except FileNotFoundError:
                continue
            except PermissionError as exc:
                raise SnapshotError("cannot inspect a process descriptor to rule out a target writer") from exc
            try:
                target_after = os.readlink(descriptor)
            except FileNotFoundError:
                continue
            except OSError as exc:
                raise SnapshotError("cannot recheck a process descriptor identity") from exc
            if target_before != target_after:
                raise SnapshotError("process descriptor changed during writer inspection")
            if (fd_info.st_dev, fd_info.st_ino) in target_objects:
                conflicts.append(pid)
                break
        try:
            process_end = _proc_start_time(item / "stat")
        except FileNotFoundError:
            continue
        if process_start != process_end:
            raise SnapshotError("process identity changed while checking state writers")
        if is_server:
            try:
                namespace_end = _process_mount_namespace(item)
                mountinfo_end = _process_mountinfo(item)
                root_identity_end = _process_root_identity(item)
                env_end = _server_state_environment((item / "environ").read_bytes())
            except (OSError, UnicodeError) as exc:
                raise SnapshotError("Server process namespace changed or became unreadable during inspection") from exc
            if (namespace_end != mount_namespace or mountinfo_end != raw_mountinfo
                    or root_identity_end != root_identity or env_end != environ):
                raise SnapshotError("Server process paths or mount namespace changed during inspection")
    return sorted(set(conflicts))


class WriterGuards:
    def __init__(self, roots: list[pathlib.Path], proc_root: pathlib.Path = pathlib.Path("/proc")):
        self.files = []
        self.roots = roots
        self.proc_root = proc_root
        try:
            lock_paths = set()
            for root in roots:
                reject_symlink_path(root)
                if not root.is_dir():
                    raise SnapshotError("state data root is unavailable")
                for current, dirs, files in os.walk(root, topdown=True, onerror=_walk_error, followlinks=False):
                    base = pathlib.Path(current)
                    dirs.sort()
                    for name in dirs:
                        if stat.S_ISLNK(os.lstat(base / name).st_mode):
                            raise SnapshotError("state tree contains a symbolic link")
                    if LOCK_NAME in files:
                        lock_paths.add(base / LOCK_NAME)
            for lock_path in sorted(lock_paths):
                try:
                    fd = os.open(lock_path, os.O_RDWR | os.O_CLOEXEC | os.O_NOFOLLOW)
                except FileNotFoundError:
                    continue  # Legacy builds have no shared lock; process and lifecycle checks still apply.
                info = os.fstat(fd)
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_mode & 0o077:
                    os.close(fd)
                    raise SnapshotError("Server writer lock metadata is unsafe")
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError as exc:
                    os.close(fd)
                    raise SnapshotError("an active Server holds the persistence writer lock") from exc
                self.files.append(fd)
            self.check()
        except Exception:
            self.close()
            raise

    def close(self) -> None:
        for fd in reversed(self.files):
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            finally:
                os.close(fd)
        self.files.clear()

    def check(self) -> None:
        pids = active_server_processes(self.roots, self.proc_root)
        if pids:
            raise SnapshotError("active HardwareStatus Server uses or may write the target state directory")

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def scan_roots(
    data_dirs: list[tuple[str, pathlib.Path]], *, retain_content: bool = True,
    device_state_path: str | None = None,
) -> tuple[list[dict], dict[str, bytes]]:
    if not data_dirs or len({label for label, _ in data_dirs}) != len(data_dirs):
        raise SnapshotError("at least one uniquely labeled data directory is required")
    normalized_roots = [root for _, root in data_dirs]
    if len(set(normalized_roots)) != len(normalized_roots):
        raise SnapshotError("each state directory must be listed exactly once")
    if any(not root.is_absolute() or pathlib.Path(os.path.normpath(root)) != root for root in normalized_roots):
        raise SnapshotError("state data directories must be normalized absolute paths")
    if device_state_path is not None:
        device_state_path = str(_safe_archive_path(device_state_path))
    for index, root in enumerate(normalized_roots):
        for other in normalized_roots[index + 1:]:
            if root in other.parents or other in root.parents:
                raise SnapshotError("overlapping state data roots are ambiguous")
    records = []
    content = {}
    total = 0
    xattr_total = 0
    for label, root in sorted(data_dirs):
        reject_symlink_path(root)
        if not root.is_dir():
            raise SnapshotError("every state data root must be an existing directory")
        root_info = os.lstat(root)
        if root_info.st_mode & (0o022 | 0o7000):
            raise SnapshotError("state data root has unsafe group/world write or special permissions")
        for current, dirs, files in os.walk(root, topdown=True, onerror=_walk_error, followlinks=False):
            base = pathlib.Path(current)
            dirs.sort()
            files.sort()
            for name in list(dirs):
                path = base / name
                info = os.lstat(path)
                if not stat.S_ISDIR(info.st_mode) or info.st_mode & (0o022 | 0o7000):
                    raise SnapshotError("state tree contains a symlink or non-directory entry")
                rel = path.relative_to(root).as_posix()
                xattrs = _read_xattrs(path)
                xattr_total += sum(len(value) for _, value in _decode_xattrs(xattrs))
                if xattr_total > MAX_XATTR_BYTES_TOTAL:
                    raise SnapshotError("state extended attributes exceed the snapshot safety limit")
                records.append(_entry_record(path, info, label, rel, None, xattrs=xattrs))
                if len(records) > MAX_MEMBERS:
                    raise SnapshotError("state snapshot exceeds the file-count limit")
            for name in files:
                path = base / name
                if path.name == LOCK_NAME:
                    continue
                info_before = os.lstat(path)
                if (not stat.S_ISREG(info_before.st_mode) or info_before.st_size > MAX_FILE_BYTES
                        or info_before.st_mode & 0o7000 or SENSITIVE_FILE_RE.search(name)):
                    raise SnapshotError("state tree contains a symlink, special file, or oversized JSON state")
                if info_before.st_mode & 0o022:
                    raise SnapshotError("state file is group/world writable")
                xattrs = _read_xattrs(path)
                xattr_total += sum(len(value) for _, value in _decode_xattrs(xattrs))
                if xattr_total > MAX_XATTR_BYTES_TOTAL:
                    raise SnapshotError("state extended attributes exceed the snapshot safety limit")
                fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW)
                try:
                    opened_before = os.fstat(fd)
                    pieces = []
                    remaining = MAX_FILE_BYTES + 1
                    while remaining:
                        chunk = os.read(fd, min(1 << 20, remaining))
                        if not chunk:
                            break
                        pieces.append(chunk)
                        remaining -= len(chunk)
                    data = b"".join(pieces)
                    opened_after = os.fstat(fd)
                finally:
                    os.close(fd)
                if (opened_before.st_ino, opened_before.st_dev) != (info_before.st_ino, info_before.st_dev) or (
                    opened_before.st_ino, opened_before.st_dev, opened_before.st_size, opened_before.st_mtime_ns
                ) != (
                    opened_after.st_ino, opened_after.st_dev, opened_after.st_size, opened_after.st_mtime_ns
                ) or len(data) != info_before.st_size:
                    raise SnapshotError("state file changed during snapshot preflight")
                rel = path.relative_to(root).as_posix()
                member = f"data/{label}/{rel}"
                if _is_json_state_name(path.name) or path.suffix.lower() == ".json":
                    selected_state_or_backup = device_state_path is not None and member in (
                        device_state_path, device_state_path + "~"
                    )
                    _validate_json_file(path.name, data, allow_selected_device_v2=selected_state_or_backup)
                if SECRET_MATERIAL_RE.search(data):
                    raise SnapshotError("secret-like material found in state data; refusing archive")
                total += len(data)
                if total > MAX_TOTAL_BYTES or len(records) >= MAX_MEMBERS:
                    raise SnapshotError("state snapshot exceeds size or file-count limit")
                if retain_content:
                    content[member] = data
                records.append(_entry_record(path, info_before, label, rel, data, xattrs=xattrs))
    return records, content


def metadata_inventory(data_dirs: list[tuple[str, pathlib.Path]]) -> dict:
    """Return explicitly non-consistent path metadata without reading file bodies."""
    if not data_dirs or len({label for label, _ in data_dirs}) != len(data_dirs):
        raise SnapshotError("at least one uniquely labeled data directory is required")
    entries = []
    total_bytes = 0
    for label, root in sorted(data_dirs):
        if not root.is_absolute() or pathlib.Path(os.path.normpath(root)) != root:
            raise SnapshotError("state data directories must be normalized absolute paths")
        try:
            os.lstat(root)
        except OSError as exc:
            raise SnapshotError("state data root metadata is unavailable") from exc
        pending = [(root, ".")]
        while pending:
            path, rel = pending.pop()
            try:
                info = os.lstat(path)
                if stat.S_ISDIR(info.st_mode):
                    kind = "directory"
                    names = []
                    try:
                        names = sorted(os.listxattr(path, follow_symlinks=False))
                        xattr_state = "names_observed_values_not_read"
                    except (AttributeError, OSError):
                        xattr_state = "unavailable"
                    with os.scandir(path) as scan:
                        children = sorted((entry.name for entry in scan), reverse=True)
                    pending.extend((path / name, name if rel == "." else f"{rel}/{name}") for name in children)
                elif stat.S_ISREG(info.st_mode):
                    kind = "file"
                    names = []
                    try:
                        names = sorted(os.listxattr(path, follow_symlinks=False))
                        xattr_state = "names_observed_values_not_read"
                    except (AttributeError, OSError):
                        xattr_state = "unavailable"
                    total_bytes += info.st_size
                elif stat.S_ISLNK(info.st_mode):
                    kind = "symlink"
                    names = []
                    xattr_state = "not_read"
                else:
                    kind = "special"
                    names = []
                    xattr_state = "not_read"
                entries.append({
                    "path": f"{label}/{'' if rel == '.' else rel}",
                    "type": kind,
                    "size": info.st_size if kind == "file" else 0,
                    "mode": stat.S_IMODE(info.st_mode),
                    "uid": info.st_uid,
                    "gid": info.st_gid,
                    "xattr_names": names,
                    "xattr_visibility": xattr_state,
                })
            except OSError as exc:
                raise SnapshotError("state metadata inventory was incomplete") from exc
            if len(entries) + len(pending) > MAX_MEMBERS:
                raise SnapshotError("state metadata inventory exceeds the entry limit")
    return {
        "mode": "read-only-metadata",
        "consistency": "non_consistent_metadata_only",
        "data_consistent": False,
        "warning": "files may change while this metadata inventory is collected; not a snapshot or restore backup",
        "dsm_acl_support": "unsupported",
        "unsupported_acl_metadata": [
            {"path": item["path"], "xattr_names": _unsupported_acl_xattr_names(item["xattr_names"])}
            for item in entries if _unsupported_acl_xattr_names(item["xattr_names"])
        ],
        "entry_count": len(entries),
        "bytes_observed": total_bytes,
        "entries": entries,
    }


def consistent_inventory(
    data_dirs: list[tuple[str, pathlib.Path]],
    *,
    proc_root: pathlib.Path = pathlib.Path("/proc"),
    lifecycle_frozen: bool = False,
    device_state_path: str | None = None,
) -> dict:
    if not lifecycle_frozen:
        raise SnapshotError("consistent inventory requires an operator-established lifecycle freeze")
    roots = [root for _, root in data_dirs]
    with WriterGuards(roots, proc_root) as guards:
        root_metadata_before = [_root_record(root, label) for label, root in sorted(data_dirs)]
        records, content = scan_roots(data_dirs, device_state_path=device_state_path)
        state = _validate_required_state(records, content, device_state_path)
        guards.check()
        second_records, _ = scan_roots(data_dirs, retain_content=False, device_state_path=device_state_path)
        root_metadata_after = [_root_record(root, label) for label, root in sorted(data_dirs)]
        if records != second_records or root_metadata_before != root_metadata_after:
            raise SnapshotError("state changed during the consistent inventory window")
        guards.check()
        return {"mode": "read-only", "consistency": "consistent_read_only_with_operator_freeze",
                "data_consistent": True, "entry_count": len(records),
                "file_count": len(content), "bytes": sum(map(len, content.values())),
                "device_count": len(state[1]["devices"]),
                "orphan_count": len(state[1]["orphaned_devices"])}


def _walk_error(error: OSError) -> None:
    raise SnapshotError("state directory could not be completely inventoried") from error


def _entry_record(
    path: pathlib.Path, info: os.stat_result, label: str, rel: str, data: bytes | None,
    *, xattrs: list[dict[str, str]] | None = None,
) -> dict:
    return {
        "path": f"data/{label}/{rel}",
        "type": "directory" if data is None else "file",
        "size": 0 if data is None else len(data),
        "sha256": None if data is None else sha256(data),
        "mode": stat.S_IMODE(info.st_mode),
        "uid": info.st_uid,
        "gid": info.st_gid,
        "xattrs": _read_xattrs(path) if xattrs is None else xattrs,
    }


def _root_record(path: pathlib.Path, label: str) -> dict:
    info = os.lstat(path)
    return {
        "label": label,
        "path": f"data/{label}",
        "type": "directory",
        "mode": stat.S_IMODE(info.st_mode),
        "uid": info.st_uid,
        "gid": info.st_gid,
        "xattrs": _read_xattrs(path),
    }


def _validate_json_file(
    name: str, data: bytes, *, allow_selected_device_v2: bool = False
) -> None:
    if ".corrupt" in name:
        if SECRET_MATERIAL_RE.search(data):
            raise SnapshotError("secret-like material found in quarantined state evidence")
        try:
            value = json.loads(data)
        except (UnicodeDecodeError, json.JSONDecodeError):
            return  # Preserve non-secret quarantined bytes verbatim as evidence.
        _reject_secrets(value)
        return
    try:
        value = json.loads(data)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SnapshotError("JSON state file is invalid: " + name) from exc
    is_device_v2_state = _is_device_v2_state_document(value)
    if allow_selected_device_v2 and not is_device_v2_state:
        raise SnapshotError("configured Device v2 state file does not match the supported persistence envelope")
    if is_device_v2_state:
        _reject_secrets(value)
    base_name = name.split(".revoked-", 1)[0].split("~", 1)[0]
    if base_name == "state-v2.json" and (
        not isinstance(value, dict) or value.get("version") != 2
        or not isinstance(value.get("devices"), list)
        or not isinstance(value.get("orphaned_devices"), list)
    ):
        raise SnapshotError("state-v2.json does not match the supported Device v2 persistence envelope")
    if not (allow_selected_device_v2 and is_device_v2_state):
        if base_name == "stats.json" and (not isinstance(value, dict) or not isinstance(value.get("servers"), list)):
            raise SnapshotError("stats.json does not contain a servers array")
        if base_name == "tokens-state-v1.json" and ".corrupt" not in name and (
            not isinstance(value, dict) or value.get("schema_version") != 1
            or "collector" not in value or "last_good_snapshot" not in value
        ):
            raise SnapshotError("Tokens state does not match the supported snapshot envelope")
    _reject_secrets(value)


def _is_json_state_name(name: str) -> bool:
    return name.startswith(("stats.json", "state-v2.json", "tokens-state-v1.json"))


def _reject_secrets(value, path="$", depth=0) -> None:
    if depth > 64:
        raise SnapshotError("JSON nesting exceeds the safety limit")
    if isinstance(value, dict):
        for key, child in value.items():
            if SECRET_KEY_RE.fullmatch(str(key)):
                raise SnapshotError("secret-like JSON field name found; refusing archive")
            _reject_secrets(child, path + "." + str(key), depth + 1)
    elif isinstance(value, list):
        if len(value) > 100_000:
            raise SnapshotError("JSON array exceeds the safety limit")
        for index, child in enumerate(value):
            _reject_secrets(child, f"{path}[{index}]", depth + 1)


def _safe_archive_path(value: str) -> pathlib.PurePosixPath:
    if not isinstance(value, str) or "\\" in value:
        raise SnapshotError("archive contains an unsafe path")
    path = pathlib.PurePosixPath(value)
    if path.is_absolute() or not path.parts or str(path) != value or any(part in ("", ".", "..") for part in path.parts):
        raise SnapshotError("archive contains an unsafe path")
    return path


def create_snapshot(
    data_dirs: list[tuple[str, pathlib.Path]],
    output: pathlib.Path,
    apply: bool,
    proc_root: pathlib.Path = pathlib.Path("/proc"),
    lifecycle_frozen: bool = False,
    device_state_path: str | None = None,
) -> dict:
    roots = [root for _, root in data_dirs]
    if not output.is_absolute():
        raise SnapshotError("snapshot output path must be absolute")
    reject_symlink_path(output.absolute())
    parent = output.absolute().parent
    if not parent.is_dir() or stat.S_IMODE(os.stat(parent).st_mode) & 0o077:
        raise SnapshotError("snapshot destination parent must be an existing private directory (0700 or stricter)")
    if output.exists() or output.is_symlink():
        raise SnapshotError("snapshot destination already exists; refusing overwrite")
    if not apply:
        result = metadata_inventory(data_dirs)
        result["mode"] = "dry-run-metadata-only"
        return result
    if not lifecycle_frozen:
        raise SnapshotError("consistent snapshot requires an operator-established lifecycle freeze")
    with WriterGuards(roots, proc_root) as guards:
        root_metadata_before = [_root_record(root, label) for label, root in sorted(data_dirs)]
        records, content = scan_roots(data_dirs, device_state_path=device_state_path)
        state = _validate_required_state(records, content, device_state_path)
        # A file-descriptor scan is only supplementary. The caller must keep
        # restart/deployment controls frozen for the entire lifecycle window.
        # Recheck process identity and content while holding every compatible
        # per-root advisory lock.
        guards.check()
        second_records, _ = scan_roots(data_dirs, retain_content=False, device_state_path=device_state_path)
        root_metadata = [_root_record(root, label) for label, root in sorted(data_dirs)]
        if records != second_records or root_metadata_before != root_metadata:
            raise SnapshotError("state changed during the consistency snapshot window")
        guards.check()
        xattr_total = sum(
            len(value)
            for record in records + root_metadata
            for _, value in _decode_xattrs(record["xattrs"])
        )
        if xattr_total > MAX_XATTR_BYTES_TOTAL:
            raise SnapshotError("state extended attributes exceed the snapshot safety limit")
        manifest = {
            "schema_version": 2,
            "created_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
            "writer_state": "no-target-server-or-active-known-lock-detected",
            "lifecycle_control": "operator-attested-target-stop-restart-disabled",
            "data_roots": sorted(label for label, _ in data_dirs),
            "device_v2_state_file": state[0],
            "root_metadata": root_metadata,
            "entries": records,
        }
        result = {"mode": "apply" if apply else "dry-run", "entry_count": len(records),
                  "file_count": len(content), "bytes": sum(map(len, content.values())),
                  "device_count": len(state[1]["devices"]),
                  "orphan_count": len(state[1]["orphaned_devices"])}
        manifest_bytes = (json.dumps(manifest, sort_keys=True, indent=2) + "\n").encode()
        fd, temporary_name = tempfile.mkstemp(prefix=".hardwarestatus-snapshot-", suffix=".tmp", dir=parent)
        try:
            with os.fdopen(fd, "wb") as raw:
                with tarfile.open(fileobj=raw, mode="w:gz", compresslevel=6) as archive:
                    for record in records:
                        name = record["path"]
                        info = tarfile.TarInfo(name)
                        info.mode = record["mode"]
                        info.uid = record["uid"]
                        info.gid = record["gid"]
                        info.mtime = 0
                        if record["type"] == "directory":
                            info.type = tarfile.DIRTYPE
                            info.size = 0
                            archive.addfile(info)
                        else:
                            payload = content[name]
                            info.size = len(payload)
                            import io
                            archive.addfile(info, io.BytesIO(payload))
                    info = tarfile.TarInfo(MANIFEST_NAME)
                    info.mode, info.uid, info.gid, info.mtime, info.size = 0o600, os.getuid(), os.getgid(), 0, len(manifest_bytes)
                    import io
                    archive.addfile(info, io.BytesIO(manifest_bytes))
                raw.flush()
                os.fsync(raw.fileno())
            os.chmod(temporary_name, 0o600)
            with open(temporary_name, "rb") as stream:
                archive_bytes = stream.read(MAX_TOTAL_BYTES + (16 << 20))
            if len(archive_bytes) > MAX_TOTAL_BYTES + (16 << 20):
                raise SnapshotError("compressed snapshot exceeds maximum size")
            result["archive_sha256"] = sha256(archive_bytes)
            result["archive_size"] = len(archive_bytes)
            guards.check()
            os.link(temporary_name, output)
            os.unlink(temporary_name)
            dir_fd = os.open(parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        finally:
            try:
                os.unlink(temporary_name)
            except FileNotFoundError:
                pass
        return result


def _is_device_v2_state_document(value) -> bool:
    return (
        isinstance(value, dict)
        and type(value.get("version")) is int
        and value.get("version") == 2
        and isinstance(value.get("devices"), list)
        and isinstance(value.get("orphaned_devices"), list)
    )


def _find_device_v2_state(
    records: list[dict], content: dict[str, bytes], expected_path: str | None = None
) -> tuple[str, dict] | None:
    candidates = []
    for record in records:
        if record.get("type") != "file":
            continue
        path = record.get("path")
        if not isinstance(path, str):
            continue
        payload = content.get(path)
        if payload is None:
            continue
        try:
            document = json.loads(payload)
        except (UnicodeDecodeError, json.JSONDecodeError):
            continue
        if _is_device_v2_state_document(document):
            _reject_secrets(document)
            candidates.append((path, document))

    candidate_paths = {path for path, _ in candidates}
    if expected_path is not None:
        expected_path = str(_safe_archive_path(expected_path))
        selected = [candidate for candidate in candidates if candidate[0] == expected_path]
        if len(selected) != 1:
            raise SnapshotError("configured Device v2 state file is missing or invalid")
        unexpected = candidate_paths - {expected_path, expected_path + "~"}
        if unexpected:
            raise SnapshotError("multiple Device v2 persistence files are present; refusing ambiguous state selection")
        return selected[0]

    preferred = [candidate for candidate in candidates
                 if pathlib.PurePosixPath(candidate[0]).name == "state-v2.json"]
    if len(preferred) > 1:
        raise SnapshotError("multiple Device v2 persistence files are present; refusing ambiguous state selection")
    if preferred:
        selected_path = preferred[0][0]
        if candidate_paths - {selected_path, selected_path + "~"}:
            raise SnapshotError("multiple Device v2 persistence files are present; refusing ambiguous state selection")
        return preferred[0]

    derived = [candidate for candidate in candidates
               if pathlib.PurePosixPath(candidate[0]).name.endswith(".state-v2")]
    if len(derived) > 1:
        raise SnapshotError("multiple Device v2 persistence files are present; refusing ambiguous state selection")
    if derived:
        selected_path = derived[0][0]
        if candidate_paths - {selected_path, selected_path + "~"}:
            raise SnapshotError("multiple Device v2 persistence files are present; refusing ambiguous state selection")
        return derived[0]

    if len(candidates) > 1:
        raise SnapshotError("multiple Device v2 persistence files are present; refusing ambiguous state selection")
    if candidates:
        name = pathlib.PurePosixPath(candidates[0][0]).name
        if name.endswith("~") or ".corrupt" in name or ".revoked-" in name:
            raise SnapshotError(
                "Device v2 identity and replay state filename is ambiguous; specify --device-state-file"
            )
        raise SnapshotError("noncanonical Device v2 state filename; specify --device-state-file")
    return None


def _validate_required_state(
    records: list[dict], content: dict[str, bytes], expected_path: str | None = None
) -> tuple[str, dict]:
    state = _find_device_v2_state(records, content, expected_path)
    if state is None:
        raise SnapshotError("snapshot does not include the required Device v2 identity and replay state")
    return state


def _device_count(records: list[dict], content: dict[str, bytes], expected_path: str | None = None) -> int | None:
    state = _find_device_v2_state(records, content, expected_path)
    return len(state[1]["devices"]) if state is not None else None


def _orphan_count(records: list[dict], content: dict[str, bytes], expected_path: str | None = None) -> int | None:
    state = _find_device_v2_state(records, content, expected_path)
    return len(state[1]["orphaned_devices"]) if state is not None else None


def verify_snapshot(
    path: pathlib.Path,
    expected_sha256: str | None = None,
    device_state_path: str | None = None,
) -> tuple[dict, dict[str, bytes]]:
    if not path.is_absolute():
        raise SnapshotError("snapshot archive path must be absolute")
    reject_symlink_path(path.absolute())
    if path.is_symlink() or not path.is_file():
        raise SnapshotError("snapshot archive must be a regular file")
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    actual = digest.hexdigest()
    if os.stat(path).st_mode & 0o077:
        raise SnapshotError("snapshot archive permissions must be owner-only")
    if expected_sha256 and actual != expected_sha256:
        raise SnapshotError("snapshot SHA256 differs from the expected digest")
    if path.stat().st_size > MAX_ARCHIVE_BYTES:
        raise SnapshotError("snapshot archive exceeds the compressed size limit")
    try:
        with tarfile.open(path, "r|gz") as archive:
            by_name = {}
            expanded_total = 0
            for member in archive:
                _safe_archive_path(member.name)
                if len(by_name) >= MAX_MEMBERS + 1 or member.name in by_name:
                    raise SnapshotError("snapshot contains too many or duplicate members")
                if not (member.isfile() or member.isdir()) or member.mode & (0o022 | 0o7000):
                    raise SnapshotError("snapshot contains a special or unsafe member")
                if member.size < 0 or member.size > MAX_FILE_BYTES:
                    raise SnapshotError("snapshot member exceeds the size limit")
                if member.isdir():
                    if member.size != 0:
                        raise SnapshotError("snapshot directory has unexpected content")
                    by_name[member.name] = (member, None)
                    continue
                if member.name == MANIFEST_NAME and member.size > MAX_MANIFEST_BYTES:
                    raise SnapshotError("snapshot manifest exceeds the size limit")
                expanded_total += member.size
                if expanded_total > MAX_TOTAL_BYTES + MAX_MANIFEST_BYTES:
                    raise SnapshotError("snapshot expands beyond the safety limit")
                stream = archive.extractfile(member)
                payload = stream.read(member.size + 1) if stream else b""
                if len(payload) != member.size:
                    raise SnapshotError("snapshot member could not be completely read")
                by_name[member.name] = (member, payload)
            manifest_entry = by_name.get(MANIFEST_NAME)
            if manifest_entry is None or not manifest_entry[0].isfile() or manifest_entry[1] is None:
                raise SnapshotError("snapshot manifest is missing")
            manifest = json.loads(manifest_entry[1])
            if (not isinstance(manifest, dict) or manifest.get("schema_version") != 2
                    or manifest.get("writer_state") != "no-target-server-or-active-known-lock-detected"
                    or manifest.get("lifecycle_control") != "operator-attested-target-stop-restart-disabled"):
                raise SnapshotError("snapshot manifest schema or writer state is invalid")
            manifest_state_path = None
            if "device_v2_state_file" in manifest:
                manifest_state_path = str(_safe_archive_path(manifest["device_v2_state_file"]))
            if device_state_path is not None:
                device_state_path = str(_safe_archive_path(device_state_path))
                if manifest_state_path is not None and manifest_state_path != device_state_path:
                    raise SnapshotError("requested Device v2 state file differs from the snapshot manifest")
            selected_state_path = device_state_path or manifest_state_path
            entries = manifest.get("entries")
            if not isinstance(entries, list) or len(entries) > MAX_MEMBERS:
                raise SnapshotError("snapshot manifest entries are invalid")
            expected_names = {MANIFEST_NAME}
            content = {}
            seen = set()
            total = 0
            labels = manifest.get("data_roots")
            if not isinstance(labels, list) or not labels or any(not isinstance(label, str) or not LABEL_RE.fullmatch(label) for label in labels) or len(set(labels)) != len(labels):
                raise SnapshotError("snapshot root labels are invalid")
            root_metadata = manifest.get("root_metadata")
            if not isinstance(root_metadata, list) or len(root_metadata) != len(labels):
                raise SnapshotError("snapshot root permission/ownership manifest is incomplete")
            roots_by_label = {}
            xattr_total = 0
            for item in root_metadata:
                if not isinstance(item, dict) or item.get("type") != "directory" or item.get("path") != "data/" + str(item.get("label")):
                    raise SnapshotError("snapshot root metadata is malformed")
                label = item["label"]
                values = (item.get("mode"), item.get("uid"), item.get("gid"))
                if (label not in labels or label in roots_by_label
                        or any(type(value) is not int or value < 0 for value in values)
                        or item["mode"] > 0o7777 or item["mode"] & (0o022 | 0o7000)):
                    raise SnapshotError("snapshot root metadata is unsafe")
                decoded_xattrs = _decode_xattrs(item.get("xattrs"))
                _reject_unsupported_acl_xattrs(
                    (name for name, _ in decoded_xattrs), context="snapshot archive"
                )
                xattr_total += sum(len(value) for _, value in decoded_xattrs)
                roots_by_label[label] = item
            if set(roots_by_label) != set(labels):
                raise SnapshotError("snapshot root metadata labels do not match the state roots")
            for record in entries:
                if not isinstance(record, dict):
                    raise SnapshotError("snapshot manifest entry is invalid")
                name = record.get("path")
                _safe_archive_path(name)
                path_parts = pathlib.PurePosixPath(name).parts
                if name in seen or len(path_parts) < 3 or path_parts[0] != "data" or path_parts[1] not in labels:
                    raise SnapshotError("snapshot manifest has duplicate or out-of-scope paths")
                if path_parts[-1] == LOCK_NAME:
                    raise SnapshotError("snapshot must not contain a live writer lock file")
                seen.add(name)
                expected_names.add(name)
                archive_entry = by_name.get(name)
                member = archive_entry[0] if archive_entry else None
                metadata_values = (record.get("mode"), record.get("uid"), record.get("gid"))
                if (any(type(value) is not int or value < 0 for value in metadata_values)
                        or record.get("mode", 0) > 0o7777
                        or member is None or record.get("mode") != member.mode
                        or record.get("uid") != member.uid or record.get("gid") != member.gid):
                    raise SnapshotError("snapshot member metadata does not match its manifest")
                decoded_xattrs = _decode_xattrs(record.get("xattrs"))
                _reject_unsupported_acl_xattrs(
                    (name for name, _ in decoded_xattrs), context="snapshot archive"
                )
                xattr_total += sum(len(value) for _, value in decoded_xattrs)
                if xattr_total > MAX_XATTR_BYTES_TOTAL:
                    raise SnapshotError("snapshot extended attributes exceed the safety limit")
                if record.get("type") == "directory":
                    if not member.isdir() or record.get("size") != 0 or record.get("sha256") is not None:
                        raise SnapshotError("snapshot directory entry is malformed")
                    continue
                if (record.get("type") != "file" or not member.isfile()
                        or type(record.get("size")) is not int or record.get("size") != member.size
                        or not isinstance(record.get("sha256"), str)
                        or not re.fullmatch(r"[0-9a-f]{64}", record["sha256"])):
                    raise SnapshotError("snapshot file entry is malformed")
                payload = archive_entry[1]
                if len(payload) != member.size or sha256(payload) != record.get("sha256"):
                    raise SnapshotError("snapshot file digest does not match its manifest")
                total += len(payload)
                if total > MAX_TOTAL_BYTES:
                    raise SnapshotError("snapshot expands beyond the safety limit")
                content[name] = payload
            if set(by_name) != expected_names:
                raise SnapshotError("snapshot has unmanifested archive members")
            state = _validate_required_state(entries, content, selected_state_path)
            for name, payload in content.items():
                if _is_json_state_name(pathlib.PurePosixPath(name).name) or pathlib.PurePosixPath(name).suffix.lower() == ".json":
                    _validate_json_file(
                        pathlib.PurePosixPath(name).name, payload,
                        allow_selected_device_v2=(name in (state[0], state[0] + "~")),
                    )
            return {"archive_sha256": actual, "archive_size": path.stat().st_size,
                    "entry_count": len(entries), "device_count": len(state[1]["devices"]),
                    "orphan_count": len(state[1]["orphaned_devices"]), "manifest": manifest}, content
    except (OSError, tarfile.TarError, json.JSONDecodeError, UnicodeDecodeError, AttributeError, TypeError) as exc:
        if isinstance(exc, SnapshotError):
            raise
        raise SnapshotError("snapshot archive could not be safely read") from exc


def restore_snapshot(
    path: pathlib.Path,
    targets: list[tuple[str, pathlib.Path]],
    expected_sha256: str,
    apply: bool,
    proc_root: pathlib.Path = pathlib.Path("/proc"),
    lifecycle_frozen: bool = False,
    device_state_path: str | None = None,
) -> dict:
    report, content = verify_snapshot(path, expected_sha256, device_state_path)
    manifest = report["manifest"]
    target_map = dict(targets)
    required_labels = set(manifest["data_roots"])
    if set(target_map) != required_labels:
        raise SnapshotError("restore target labels must exactly match the snapshot data roots")
    target_paths = list(target_map.values())
    if len(target_paths) != len(set(target_paths)):
        raise SnapshotError("restore targets must not share a destination")
    for index, target in enumerate(target_paths):
        for other in target_paths[index + 1:]:
            if target in other.parents or other in target.parents:
                raise SnapshotError("restore targets must not overlap")
    for label, target in target_map.items():
        reject_symlink_path(target)
        parent = target.parent
        if not parent.is_dir():
            raise SnapshotError("restore target parent must already exist")
        reject_symlink_path(parent)
        parent_info = os.lstat(parent)
        if (not stat.S_ISDIR(parent_info.st_mode) or parent_info.st_mode & (0o022 | 0o7000)):
            raise SnapshotError("restore target parent is writable by group/world or has unsafe permissions")
        # The immediate existing parent is the only directory whose ACL is
        # inherited by a newly restored child. Parent creation is forbidden.
        _check_acl_metadata_supported(parent, context="restore target parent")
        if target.exists():
            target_info = os.lstat(target)
            if (not stat.S_ISDIR(target_info.st_mode) or target_info.st_mode & (0o022 | 0o7000)
                    or any(target.iterdir())):
                raise SnapshotError("restore target must be absent or empty; refusing overwrite")
            _check_acl_metadata_supported(target, context="restore target")
    if not apply:
        return {"mode": "dry-run", "consistency": "archive-verified-source-consistency-recorded",
                "archive_sha256": report["archive_sha256"],
                "entry_count": report["entry_count"], "device_count": report["device_count"],
                "orphan_count": report["orphan_count"]}
    if not lifecycle_frozen:
        raise SnapshotError("restore requires an operator-established lifecycle freeze")
    for label, target in target_map.items():
        target.mkdir(mode=0o700, parents=False, exist_ok=True)
    restored_xattrs = 0
    try:
        with WriterGuards(target_paths, proc_root) as guards:
            guards.check()
            directories_to_sync = set(target_map.values())
            directory_records = []
            for record in manifest["entries"]:
                relative = pathlib.PurePosixPath(record["path"]).parts
                label = relative[1]
                destination = target_map[label].joinpath(*relative[2:])
                if record["type"] == "directory":
                    destination.mkdir(mode=0o700, parents=True, exist_ok=True)
                    directory_records.append((destination, record))
                    directories_to_sync.add(destination)
                    continue
                destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                directories_to_sync.add(destination.parent)
                fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
                try:
                    payload = content[record["path"]]
                    view = memoryview(payload)
                    while view:
                        written = os.write(fd, view)
                        view = view[written:]
                    os.fchown(fd, record["uid"], record["gid"])
                    os.fchmod(fd, record["mode"])
                    os.fsync(fd)
                finally:
                    os.close(fd)
                _apply_xattrs(destination, record["xattrs"])
                restored_xattrs += len(record["xattrs"])
            # Apply directory ownership, exact modes, then ACL/xattrs after all
            # children exist, so default ACL inheritance cannot silently alter
            # newly-created descendants.
            for directory, record in sorted(directory_records, key=lambda pair: len(pair[0].parts), reverse=True):
                os.chown(directory, record["uid"], record["gid"], follow_symlinks=False)
                os.chmod(directory, record["mode"], follow_symlinks=False)
                _apply_xattrs(directory, record["xattrs"])
                restored_xattrs += len(record["xattrs"])
            root_metadata = {item["label"]: item for item in manifest["root_metadata"]}
            for label, target in target_map.items():
                root_record = root_metadata[label]
                os.chown(target, root_record["uid"], root_record["gid"], follow_symlinks=False)
                os.chmod(target, root_record["mode"], follow_symlinks=False)
                _apply_xattrs(target, root_record["xattrs"])
                restored_xattrs += len(root_record["xattrs"])
            guards.check()
            for directory in sorted(directories_to_sync, key=lambda item: len(item.parts), reverse=True):
                dir_fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
                try:
                    os.fsync(dir_fd)
                finally:
                    os.close(dir_fd)
            for parent in {target.parent for target in target_map.values()}:
                dir_fd = os.open(parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
                try:
                    os.fsync(dir_fd)
                finally:
                    os.close(dir_fd)
            guards.check()
    except Exception as exc:
        if isinstance(exc, SnapshotError):
            raise
        raise SnapshotError("restore failed; partial target state was retained for inspection") from exc
    return {"mode": "apply", "archive_sha256": report["archive_sha256"],
            "entry_count": report["entry_count"], "device_count": report["device_count"],
            "orphan_count": report["orphan_count"], "owner_restored": True,
            "extended_attributes_verified": True, "extended_attribute_count": restored_xattrs,
            "dsm_acl_field_qualification": "unsupported",
            "unsupported_acl_metadata_present": False}


def manifest_root_mode(manifest: dict, label: str) -> int:
    for item in manifest.get("root_metadata", []):
        if item.get("label") == label:
            return item["mode"]
    raise SnapshotError("snapshot root mode is missing")


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    inventory = subparsers.add_parser("inventory")
    inventory.add_argument("--data-dir", action="append", type=parse_data_dir, required=True)
    inventory.add_argument("--device-state-file", type=parse_device_state_file,
                           help="exact Device v2 state file as LABEL=PATH_RELATIVE_TO_DATA_DIR for custom filenames")
    inventory.add_argument("--consistent", action="store_true",
                           help="require all target writers stopped and return full validated state counts")
    inventory.add_argument("--lifecycle-frozen", action="store_true",
                           help="operator attests target Server restart/deploy is disabled for the entire operation")
    create = subparsers.add_parser("create")
    create.add_argument("--data-dir", action="append", type=parse_data_dir, required=True)
    create.add_argument("--device-state-file", type=parse_device_state_file,
                        help="exact Device v2 state file as LABEL=PATH_RELATIVE_TO_DATA_DIR for custom filenames")
    create.add_argument("--output", required=True, type=pathlib.Path)
    create.add_argument("--apply", action="store_true")
    create.add_argument("--lifecycle-frozen", action="store_true",
                        help="operator attests target Server restart/deploy is disabled for the entire operation")
    verify = subparsers.add_parser("verify")
    verify.add_argument("--archive", required=True, type=pathlib.Path)
    verify.add_argument("--expected-sha256")
    verify.add_argument("--device-state-file", type=parse_device_state_file,
                        help="override the archive's Device v2 state file identity")
    restore = subparsers.add_parser("restore")
    restore.add_argument("--archive", required=True, type=pathlib.Path)
    restore.add_argument("--expected-sha256", required=True)
    restore.add_argument("--target-dir", action="append", type=parse_data_dir, required=True)
    restore.add_argument("--device-state-file", type=parse_device_state_file,
                         help="override the archive's Device v2 state file identity")
    restore.add_argument("--apply", action="store_true")
    restore.add_argument("--lifecycle-frozen", action="store_true",
                         help="operator attests target Server restart/deploy is disabled for the entire operation")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    try:
        if args.command == "inventory":
            if not args.consistent:
                result = metadata_inventory(args.data_dir)
            else:
                result = consistent_inventory(args.data_dir, lifecycle_frozen=args.lifecycle_frozen,
                                              device_state_path=args.device_state_file)
        elif args.command == "create":
            result = create_snapshot(args.data_dir, args.output, args.apply,
                                     lifecycle_frozen=args.lifecycle_frozen,
                                     device_state_path=args.device_state_file)
        elif args.command == "verify":
            report, _ = verify_snapshot(args.archive, args.expected_sha256, args.device_state_file)
            result = {key: value for key, value in report.items() if key != "manifest"}
        else:
            result = restore_snapshot(args.archive, args.target_dir, args.expected_sha256, args.apply,
                                      lifecycle_frozen=args.lifecycle_frozen,
                                      device_state_path=args.device_state_file)
    except (SnapshotError, OSError, ValueError) as exc:
        print("SERVER_STATE_SNAPSHOT=FAIL: " + str(exc), file=sys.stderr)
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
