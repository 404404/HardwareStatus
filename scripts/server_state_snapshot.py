#!/usr/bin/env python3
"""Create, verify, inventory, and restore explicit offline Server state snapshots.

The tool is intentionally opt-in: inventory/verify are read-only; create and
restore require --apply. A production Server must be stopped. New Server builds
hold .hardwarestatus-server-writer.lock for their lifetime; older builds are
also detected by process identity and open file descriptors where available.
"""

from __future__ import annotations

import argparse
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
from datetime import datetime, timezone


LOCK_NAME = ".hardwarestatus-server-writer.lock"
MANIFEST_NAME = "META/manifest.json"
MAX_FILE_BYTES = 128 << 20
MAX_TOTAL_BYTES = 1024 << 20
MAX_ARCHIVE_BYTES = MAX_TOTAL_BYTES + (16 << 20)
MAX_MANIFEST_BYTES = 16 << 20
MAX_MEMBERS = 20_000
LABEL_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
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


def parse_data_dir(value: str) -> tuple[str, pathlib.Path]:
    if "=" not in value:
        raise argparse.ArgumentTypeError("data directories must use LABEL=ABSOLUTE_PATH")
    label, raw_path = value.split("=", 1)
    path = pathlib.Path(raw_path)
    if not LABEL_RE.fullmatch(label) or not path.is_absolute() or path != pathlib.Path(os.path.normpath(raw_path)):
        raise argparse.ArgumentTypeError("data directory label or absolute path is invalid")
    return label, path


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


def active_server_processes(
    roots: list[pathlib.Path], proc_root: pathlib.Path = pathlib.Path("/proc")
) -> list[int]:
    proc = proc_root
    if not proc.is_dir():
        raise SnapshotError("cannot verify active Server writers on this platform")
    found = []
    current_pid = os.getpid()
    try:
        processes = list(proc.iterdir())
    except OSError as exc:
        raise SnapshotError("cannot completely inspect process table for active Server writers") from exc
    for item in processes:
        if not item.name.isdecimal() or int(item.name) == current_pid:
            continue
        pid = int(item.name)
        try:
            raw = (item / "cmdline").read_bytes()
            first = raw.split(b"\0", 1)[0].decode("utf-8", "replace")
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
        if pathlib.Path(first).name == "hardwarestatus-server" or comm == "hardwarestatus-server":
            found.append(pid)
            continue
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
        for descriptor in descriptors:
            try:
                target = pathlib.Path(os.readlink(descriptor))
            except FileNotFoundError:
                continue  # The process exited or closed the descriptor during inspection.
            except PermissionError as exc:
                raise SnapshotError("cannot inspect a process descriptor to rule out an active state writer") from exc
            except OSError as exc:
                if exc.errno in (errno.ESRCH, errno.ENOENT):
                    continue
                raise SnapshotError("cannot inspect a process descriptor to rule out an active state writer") from exc
            if any(target == root or root in target.parents for root in roots):
                found.append(pid)
                break
    return sorted(set(found))


class WriterGuards:
    def __init__(self, roots: list[pathlib.Path], proc_root: pathlib.Path = pathlib.Path("/proc")):
        self.files = []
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
                    continue  # Legacy builds have no lock; process checks still apply.
                info = os.fstat(fd)
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_mode & 0o022:
                    os.close(fd)
                    raise SnapshotError("Server writer lock metadata is unsafe")
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError as exc:
                    os.close(fd)
                    raise SnapshotError("an active Server holds the persistence writer lock") from exc
                self.files.append(fd)
            pids = active_server_processes(roots, proc_root)
            if pids:
                raise SnapshotError("active HardwareStatus Server process detected")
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

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def scan_roots(
    data_dirs: list[tuple[str, pathlib.Path]], *, retain_content: bool = True
) -> tuple[list[dict], dict[str, bytes]]:
    if not data_dirs or len({label for label, _ in data_dirs}) != len(data_dirs):
        raise SnapshotError("at least one uniquely labeled data directory is required")
    normalized_roots = [root for _, root in data_dirs]
    if len(set(normalized_roots)) != len(normalized_roots):
        raise SnapshotError("each state directory must be listed exactly once")
    if any(not root.is_absolute() or pathlib.Path(os.path.normpath(root)) != root for root in normalized_roots):
        raise SnapshotError("state data directories must be normalized absolute paths")
    for index, root in enumerate(normalized_roots):
        for other in normalized_roots[index + 1:]:
            if root in other.parents or other in root.parents:
                raise SnapshotError("overlapping state data roots are ambiguous")
    records = []
    content = {}
    total = 0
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
                records.append(_entry_record(path, info, label, rel, None))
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
                if _is_json_state_name(path.name) or path.suffix.lower() == ".json":
                    _validate_json_file(path.name, data)
                if SECRET_MATERIAL_RE.search(data):
                    raise SnapshotError("secret-like material found in state data; refusing archive")
                rel = path.relative_to(root).as_posix()
                member = f"data/{label}/{rel}"
                total += len(data)
                if total > MAX_TOTAL_BYTES or len(records) >= MAX_MEMBERS:
                    raise SnapshotError("state snapshot exceeds size or file-count limit")
                if retain_content:
                    content[member] = data
                records.append(_entry_record(path, info_before, label, rel, data))
    return records, content


def _walk_error(error: OSError) -> None:
    raise SnapshotError("state directory could not be completely inventoried") from error


def _entry_record(path: pathlib.Path, info: os.stat_result, label: str, rel: str, data: bytes | None) -> dict:
    return {
        "path": f"data/{label}/{rel}",
        "type": "directory" if data is None else "file",
        "size": 0 if data is None else len(data),
        "sha256": None if data is None else sha256(data),
        "mode": stat.S_IMODE(info.st_mode),
        "uid": info.st_uid,
        "gid": info.st_gid,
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
    }


def _validate_json_file(name: str, data: bytes) -> None:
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
    base_name = name.split(".revoked-", 1)[0].split("~", 1)[0]
    if base_name == "stats.json" and (not isinstance(value, dict) or not isinstance(value.get("servers"), list)):
        raise SnapshotError("stats.json does not contain a servers array")
    if base_name == "state-v2.json" and (
        not isinstance(value, dict) or value.get("version") != 2
        or not isinstance(value.get("devices"), list)
        or not isinstance(value.get("orphaned_devices"), list)
    ):
        raise SnapshotError("state-v2.json does not match the supported Device v2 persistence envelope")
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
    with WriterGuards(roots, proc_root):
        records, content = scan_roots(data_dirs)
        _validate_required_state(records)
        # Legacy Server binaries do not share the advisory lock. Recheck process
        # identity and a second full inventory so concurrent legacy writes fail
        # closed rather than producing a cross-file mixed snapshot.
        if active_server_processes(roots, proc_root):
            raise SnapshotError("active HardwareStatus Server process detected")
        second_records, _ = scan_roots(data_dirs, retain_content=False)
        if records != second_records or active_server_processes(roots, proc_root):
            raise SnapshotError("state changed during the consistency snapshot window")
        manifest = {
            "schema_version": 1,
            "created_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
            "writer_state": "stopped_and_unlocked",
            "data_roots": sorted(label for label, _ in data_dirs),
            "root_metadata": [
                _root_record(root, label)
                for label, root in sorted(data_dirs)
            ],
            "entries": records,
        }
        result = {"mode": "apply" if apply else "dry-run", "entry_count": len(records),
                  "file_count": len(content), "bytes": sum(map(len, content.values())),
                  "device_count": _device_count(records, content), "orphan_count": _orphan_count(records, content)}
        if not apply:
            return result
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


def _validate_required_state(records: list[dict]) -> None:
    files = {pathlib.PurePosixPath(item["path"]).name for item in records if item["type"] == "file"}
    if "state-v2.json" not in files:
        raise SnapshotError("snapshot does not include the required Device v2 identity and replay state")


def _device_count(records: list[dict], content: dict[str, bytes]) -> int | None:
    for record in records:
        if pathlib.PurePosixPath(record["path"]).name == "state-v2.json" and record["path"] in content:
            return len(json.loads(content[record["path"]]).get("devices", []))
    return None


def _orphan_count(records: list[dict], content: dict[str, bytes]) -> int | None:
    for record in records:
        if pathlib.PurePosixPath(record["path"]).name == "state-v2.json" and record["path"] in content:
            return len(json.loads(content[record["path"]]).get("orphaned_devices", []))
    return None


def verify_snapshot(path: pathlib.Path, expected_sha256: str | None = None) -> tuple[dict, dict[str, bytes]]:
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
            if not isinstance(manifest, dict) or manifest.get("schema_version") != 1 or manifest.get("writer_state") != "stopped_and_unlocked":
                raise SnapshotError("snapshot manifest schema or writer state is invalid")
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
            for item in root_metadata:
                if not isinstance(item, dict) or item.get("type") != "directory" or item.get("path") != "data/" + str(item.get("label")):
                    raise SnapshotError("snapshot root metadata is malformed")
                label = item["label"]
                values = (item.get("mode"), item.get("uid"), item.get("gid"))
                if (label not in labels or label in roots_by_label
                        or any(type(value) is not int or value < 0 for value in values)
                        or item["mode"] > 0o7777 or item["mode"] & (0o022 | 0o7000)):
                    raise SnapshotError("snapshot root metadata is unsafe")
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
            _validate_required_state(entries)
            for name, payload in content.items():
                if _is_json_state_name(pathlib.PurePosixPath(name).name) or pathlib.PurePosixPath(name).suffix.lower() == ".json":
                    _validate_json_file(pathlib.PurePosixPath(name).name, payload)
            return {"archive_sha256": actual, "archive_size": path.stat().st_size,
                    "entry_count": len(entries), "device_count": _device_count(entries, content),
                    "orphan_count": _orphan_count(entries, content), "manifest": manifest}, content
    except (OSError, tarfile.TarError, json.JSONDecodeError, UnicodeDecodeError, AttributeError, TypeError) as exc:
        if isinstance(exc, SnapshotError):
            raise
        raise SnapshotError("snapshot archive could not be safely read") from exc


def restore_snapshot(path: pathlib.Path, targets: list[tuple[str, pathlib.Path]], expected_sha256: str, apply: bool) -> dict:
    report, content = verify_snapshot(path, expected_sha256)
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
        if target.exists():
            target_info = os.lstat(target)
            if (not stat.S_ISDIR(target_info.st_mode) or target_info.st_mode & (0o022 | 0o7000)
                    or any(target.iterdir())):
                raise SnapshotError("restore target must be absent or empty; refusing overwrite")
    if not apply:
        return {"mode": "dry-run", "archive_sha256": report["archive_sha256"],
                "entry_count": report["entry_count"], "device_count": report["device_count"],
                "orphan_count": report["orphan_count"]}
    for label, target in target_map.items():
        target.mkdir(mode=0o700, parents=False, exist_ok=True)
    try:
        directories_to_sync = set(target_map.values())
        for record in manifest["entries"]:
            relative = pathlib.PurePosixPath(record["path"]).parts
            label = relative[1]
            destination = target_map[label].joinpath(*relative[2:])
            if record["type"] == "directory":
                destination.mkdir(mode=record["mode"] & 0o750, parents=True, exist_ok=True)
                directories_to_sync.add(destination)
                continue
            destination.parent.mkdir(mode=0o750, parents=True, exist_ok=True)
            directories_to_sync.add(destination.parent)
            fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, record["mode"] & 0o700)
            try:
                payload = content[record["path"]]
                view = memoryview(payload)
                while view:
                    written = os.write(fd, view)
                    view = view[written:]
                os.fsync(fd)
                os.fchmod(fd, record["mode"] & 0o750)
            finally:
                os.close(fd)
        for label, target in target_map.items():
            os.chmod(target, manifest_root_mode(manifest, label))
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
    except Exception:
        raise SnapshotError("restore failed; partial target state was retained for inspection")
    return {"mode": "apply", "archive_sha256": report["archive_sha256"],
            "entry_count": report["entry_count"], "device_count": report["device_count"],
            "orphan_count": report["orphan_count"], "owner_restored": False}


def manifest_root_mode(manifest: dict, label: str) -> int:
    for item in manifest.get("root_metadata", []):
        if item.get("label") == label:
            return item["mode"] & 0o750
    raise SnapshotError("snapshot root mode is missing")


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    inventory = subparsers.add_parser("inventory")
    inventory.add_argument("--data-dir", action="append", type=parse_data_dir, required=True)
    create = subparsers.add_parser("create")
    create.add_argument("--data-dir", action="append", type=parse_data_dir, required=True)
    create.add_argument("--output", required=True, type=pathlib.Path)
    create.add_argument("--apply", action="store_true")
    verify = subparsers.add_parser("verify")
    verify.add_argument("--archive", required=True, type=pathlib.Path)
    verify.add_argument("--expected-sha256")
    restore = subparsers.add_parser("restore")
    restore.add_argument("--archive", required=True, type=pathlib.Path)
    restore.add_argument("--expected-sha256", required=True)
    restore.add_argument("--target-dir", action="append", type=parse_data_dir, required=True)
    restore.add_argument("--apply", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    try:
        if args.command == "inventory":
            with WriterGuards([root for _, root in args.data_dir]):
                records, content = scan_roots(args.data_dir)
                _validate_required_state(records)
                result = {"mode": "read-only", "entry_count": len(records), "file_count": len(content),
                          "bytes": sum(map(len, content.values())), "device_count": _device_count(records, content),
                          "orphan_count": _orphan_count(records, content)}
        elif args.command == "create":
            result = create_snapshot(args.data_dir, args.output, args.apply)
        elif args.command == "verify":
            report, _ = verify_snapshot(args.archive, args.expected_sha256)
            result = {key: value for key, value in report.items() if key != "manifest"}
        else:
            result = restore_snapshot(args.archive, args.target_dir, args.expected_sha256, args.apply)
    except (SnapshotError, OSError, ValueError) as exc:
        print("SERVER_STATE_SNAPSHOT=FAIL: " + str(exc), file=sys.stderr)
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
