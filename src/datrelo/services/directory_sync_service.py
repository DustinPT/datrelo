"""目录镜像同步引擎。

实现本地目录与远端 S3 之间的单向镜像同步，以及反向恢复。
同步过程遵循任务的过滤规则，并通过同步台账减少重复上传。
"""

from __future__ import annotations

import os
import stat
from pathlib import Path

from ..context import AppContext
from ..storage import StorageBackend, StorageError, join_key, normalize_prefix
from .errors import RunError
from .file_filters import PathFilter


class DirectorySyncService:
    """目录备份与恢复的执行逻辑。"""

    def __init__(self, ctx: AppContext) -> None:
        self.ctx = ctx

    def build_filter(self, task: dict) -> PathFilter:
        return PathFilter(
            task["source_dir"],
            use_gitignore=bool(task.get("use_gitignore")),
            include_patterns=task.get("include_patterns") or "",
            exclude_patterns=task.get("exclude_patterns") or "",
        )

    # ---- 扫描 ----

    def _walk_files(self, root: Path, path_filter: PathFilter) -> dict[str, tuple[Path, int, float]]:
        """递归扫描目录，返回受管理文件集合（相对路径 -> 绝对路径、大小、修改时间）。"""
        result: dict[str, tuple[Path, int, float]] = {}
        if not root.is_dir():
            return result
        for current, dirs, files in os.walk(root):
            current_path = Path(current)
            rel_root = current_path.relative_to(root).as_posix()
            if rel_root == ".":
                rel_root = ""
            kept: list[str] = []
            for name in dirs:
                if name == ".git":
                    continue
                rel_dir = f"{rel_root}/{name}" if rel_root else name
                if path_filter.is_dir_pruned(rel_dir):
                    continue
                kept.append(name)
            dirs[:] = kept
            for name in files:
                rel = f"{rel_root}/{name}" if rel_root else name
                if not path_filter.is_managed(rel):
                    continue
                abs_path = current_path / name
                try:
                    st = abs_path.stat()
                except OSError:
                    continue
                if not stat.S_ISREG(st.st_mode):
                    continue
                result[rel] = (abs_path, st.st_size, st.st_mtime)
        return result

    def scan_managed_files(self, task: dict) -> dict[str, tuple[Path, int, float]]:
        """扫描任务源目录中的受管理文件。"""
        path_filter = self.build_filter(task)
        source = Path(task["source_dir"])
        if not source.is_dir():
            raise RunError("config", f"源目录不存在或不是目录：{source}")
        return self._walk_files(source, path_filter)

    @staticmethod
    def _is_same_directory(left: Path, right: Path) -> bool:
        """判断两个目录路径是否指向同一位置。"""
        try:
            return left.resolve() == right.resolve()
        except OSError:
            return left.absolute() == right.absolute()

    # ---- 备份 ----

    def run_backup(
        self, task: dict, backend: StorageBackend, logger
    ) -> dict:
        """执行目录备份（本地 → 远端镜像）。"""
        prefix = normalize_prefix(task["remote_path"])
        if not prefix:
            raise RunError("config", "远端目标路径不能为空")

        logger.log(f"开始目录备份，源目录：{task['source_dir']}")
        managed = self.scan_managed_files(task)
        logger.log(f"受管理文件数量：{len(managed)}")

        remote: dict[str, object] = {}
        try:
            for obj in backend.list_objects(prefix + "/"):
                rel = obj.key[len(prefix) + 1 :]
                if rel:
                    remote[rel] = obj
        except StorageError as exc:
            raise RunError("storage", str(exc))
        logger.log(f"远端已有对象数量：{len(remote)}")

        ledger = self.ctx.ledgers.load_for_task(task["id"])

        actions: list[dict] = []
        ledger_updates: list[dict] = []
        ledger_deletes: list[str] = []
        changed = 0
        skipped = 0

        for rel, (abs_path, size, mtime) in managed.items():
            key = join_key(prefix, rel)
            prev = ledger.get(rel)
            remote_obj = remote.get(rel)
            unchanged = (
                prev is not None
                and remote_obj is not None
                and int(prev["size"]) == size
                and abs(float(prev["mtime"]) - mtime) < 1e-6
                and int(getattr(remote_obj, "size", -1)) == size
            )
            if unchanged:
                skipped += 1
                continue

            existed = remote_obj is not None
            logger.log(("更新" if existed else "上传") + f"：{rel}")
            try:
                etag = backend.upload_file(abs_path, key)
            except StorageError as exc:
                raise RunError("upload", str(exc))
            ledger_updates.append(
                {
                    "rel_path": rel,
                    "size": size,
                    "mtime": mtime,
                    "content_hash": etag,
                    "remote_key": key,
                }
            )
            actions.append(
                {"rel_path": rel, "size": size, "action": "updated" if existed else "uploaded"}
            )
            changed += 1

        for rel, obj in remote.items():
            if rel in managed:
                continue
            logger.log(f"删除远端多余文件：{rel}")
            try:
                backend.delete_object(obj.key)
            except StorageError as exc:
                raise RunError("sync", str(exc))
            ledger_deletes.append(rel)
            actions.append({"rel_path": rel, "size": int(obj.size), "action": "deleted"})

        self.ctx.ledgers.upsert_many(task["id"], ledger_updates)
        self.ctx.ledgers.delete_many(task["id"], ledger_deletes)

        summary = {
            "managed": len(managed),
            "changed": changed,
            "deleted": len(ledger_deletes),
            "skipped": skipped,
        }
        logger.log(
            f"备份完成：上传/更新 {changed}，删除 {len(ledger_deletes)}，跳过 {skipped}"
        )
        return {"actions": actions, "summary": summary}

    # ---- 恢复 ----

    def run_restore(
        self, task: dict, backend: StorageBackend, target_dir: str, logger
    ) -> dict:
        """执行目录恢复（远端 → 本地镜像）。"""
        prefix = normalize_prefix(task["remote_path"])
        if not prefix:
            raise RunError("config", "远端目标路径不能为空")

        path_filter = self.build_filter(task)
        target = Path(target_dir)
        syncs_source_dir = self._is_same_directory(target, Path(task["source_dir"]))
        logger.log(f"开始目录恢复，目标目录：{target}")
        try:
            target.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise RunError("config", f"无法创建恢复目录：{exc}") from exc

        remote_files: dict[str, object] = {}
        try:
            for obj in backend.list_objects(prefix + "/"):
                rel = obj.key[len(prefix) + 1 :]
                if not rel or rel.endswith("/"):
                    continue
                if not path_filter.is_managed(rel):
                    continue
                remote_files[rel] = obj
        except StorageError as exc:
            raise RunError("storage", str(exc))
        logger.log(f"远端受管理文件数量：{len(remote_files)}")

        actions: list[dict] = []
        ledger_updates: list[dict] = []
        current_local = self._walk_files(target, path_filter)
        ledger = self.ctx.ledgers.load_for_task(task["id"]) if syncs_source_dir else {}
        downloaded = 0
        skipped = 0

        for rel, obj in remote_files.items():
            dest = target / rel
            local = current_local.get(rel)
            prev = ledger.get(rel) if syncs_source_dir else None
            unchanged = (
                local is not None
                and prev is not None
                and int(prev["size"]) == local[1]
                and abs(float(prev["mtime"]) - local[2]) < 1e-6
                and prev.get("remote_key") == obj.key
                and int(obj.size) == local[1]
                and (
                    not obj.etag
                    or not prev.get("content_hash")
                    or prev.get("content_hash") == obj.etag
                )
            )
            if unchanged:
                logger.log(f"跳过下载：{rel}")
                actions.append({"rel_path": rel, "size": int(obj.size), "action": "skipped"})
                skipped += 1
                continue

            existed = local is not None
            logger.log(("覆盖" if existed else "下载") + f"：{rel}")
            try:
                backend.download_file(obj.key, dest)
            except StorageError as exc:
                raise RunError("download", str(exc))
            try:
                st = dest.stat()
            except OSError as exc:
                raise RunError("sync", f"读取恢复后的本地文件失败：{exc}") from exc
            if syncs_source_dir:
                ledger_updates.append(
                    {
                        "rel_path": rel,
                        "size": st.st_size,
                        "mtime": st.st_mtime,
                        "content_hash": obj.etag or None,
                        "remote_key": obj.key,
                    }
                )
            actions.append(
                {
                    "rel_path": rel,
                    "size": int(obj.size),
                    "action": "overwritten" if existed else "downloaded",
                }
            )
            downloaded += 1

        local_files = self._walk_files(target, path_filter)
        removed = 0
        for rel in local_files:
            if rel in remote_files:
                continue
            path = target / rel
            logger.log(f"删除本地多余文件：{rel}")
            try:
                path.unlink()
            except OSError as exc:
                raise RunError("sync", str(exc))
            actions.append({"rel_path": rel, "size": 0, "action": "removed"})
            removed += 1

        self._prune_empty_dirs(target)
        if syncs_source_dir:
            self.ctx.ledgers.upsert_many(task["id"], ledger_updates)
            self.ctx.ledgers.delete_many(
                task["id"], [rel for rel in local_files if rel not in remote_files]
            )

        summary = {
            "downloaded": downloaded,
            "skipped": skipped,
            "removed": removed,
        }
        logger.log(f"恢复完成：下载 {downloaded}，跳过 {skipped}，删除本地多余文件 {removed}")
        return {"actions": actions, "summary": summary}

    @staticmethod
    def _prune_empty_dirs(root: Path) -> None:
        """自底向上清理空目录（不删除根目录）。"""
        for current, dirs, files in os.walk(root, topdown=False):
            current_path = Path(current)
            if current_path == root:
                continue
            try:
                if not any(current_path.iterdir()):
                    current_path.rmdir()
            except OSError:
                continue
