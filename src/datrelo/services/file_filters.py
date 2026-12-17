"""目录同步的路径过滤规则。

综合以下规则判断某个相对路径是否纳入同步范围：

- 源目录及其子目录中的 ``.gitignore`` 规则；
- 任务配置的 Include Pattern（非空时必须命中其一）；
- 任务配置的 Exclude Pattern（命中即排除）。
"""

from __future__ import annotations

from pathlib import Path

import pathspec


def _build_spec(text: str | None) -> pathspec.PathSpec | None:
    if not text:
        return None
    lines = [line.strip() for line in text.splitlines()]
    lines = [line for line in lines if line and not line.startswith("#")]
    if not lines:
        return None
    return pathspec.PathSpec.from_lines("gitwildmatch", lines)


class PathFilter:
    """目录备份/恢复共用的路径过滤规则。"""

    def __init__(
        self,
        source_dir: str,
        *,
        use_gitignore: bool,
        include_patterns: str,
        exclude_patterns: str,
    ) -> None:
        self.source_dir = Path(source_dir)
        self.use_gitignore = use_gitignore
        self.include_spec = _build_spec(include_patterns)
        self.exclude_spec = _build_spec(exclude_patterns)
        self._gitignores: list[tuple[str, pathspec.PathSpec]] | None = None

    # ---- .gitignore ----

    def _load_gitignores(self) -> list[tuple[str, pathspec.PathSpec]]:
        specs: list[tuple[str, pathspec.PathSpec]] = []
        if not self.use_gitignore or not self.source_dir.is_dir():
            return specs
        for path in self.source_dir.rglob(".gitignore"):
            if not path.is_file():
                continue
            try:
                lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            spec = pathspec.PathSpec.from_lines("gitwildmatch", lines)
            rel_dir = path.parent.relative_to(self.source_dir).as_posix()
            if rel_dir == ".":
                rel_dir = ""
            specs.append((rel_dir, spec))
        # 浅层规则先应用，深层规则后覆盖，近似 git 的层级优先级
        specs.sort(key=lambda item: item[0].count("/"))
        return specs

    def _is_gitignored(self, rel_path: str) -> bool:
        if self._gitignores is None:
            self._gitignores = self._load_gitignores()
        ignored = False
        for rel_dir, spec in self._gitignores:
            if rel_dir and not rel_path.startswith(rel_dir + "/"):
                continue
            sub = rel_path[len(rel_dir) + 1 :] if rel_dir else rel_path
            result = spec.check_file(sub)
            if result.include is not None:
                ignored = bool(result.include)
        return ignored

    # ---- 判定 ----

    def is_managed(self, rel_path: str) -> bool:
        """判断文件是否在同步/恢复范围内。"""
        rel = rel_path.replace("\\", "/").lstrip("/")
        if self.exclude_spec and self.exclude_spec.match_file(rel):
            return False
        if self.include_spec and not self.include_spec.match_file(rel):
            return False
        if self.use_gitignore and self._is_gitignored(rel):
            return False
        return True

    def is_dir_pruned(self, rel_dir: str) -> bool:
        """判断目录是否可被剪枝（仅依据排除与 gitignore 规则）。"""
        rel = rel_dir.replace("\\", "/").lstrip("/") + "/"
        if self.exclude_spec and self.exclude_spec.match_file(rel):
            return True
        if self.use_gitignore and self._is_gitignored(rel):
            return True
        return False
