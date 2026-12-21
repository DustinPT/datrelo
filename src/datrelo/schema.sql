-- Datrelo 一期数据结构
-- 结构化元数据统一存放在 SQLite 中；脚本文件、临时目录与执行日志存放在文件系统。

PRAGMA foreign_keys = ON;

-- 远端存储配置（一期仅 S3 兼容存储）
CREATE TABLE IF NOT EXISTS storage_config (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    name           TEXT NOT NULL UNIQUE,
    backend_type   TEXT NOT NULL DEFAULT 's3',
    endpoint       TEXT,
    region         TEXT,
    bucket         TEXT NOT NULL,
    access_key     TEXT NOT NULL,
    secret_key_enc TEXT NOT NULL,
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL
);

-- 脚本（逻辑脚本，名称唯一）
CREATE TABLE IF NOT EXISTS script (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

-- 脚本版本（每次上传生成一个新版本，历史版本不可被静默替换）
CREATE TABLE IF NOT EXISTS script_version (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    script_id   INTEGER NOT NULL REFERENCES script(id) ON DELETE CASCADE,
    version     INTEGER NOT NULL,
    file_path   TEXT NOT NULL,
    schema_json TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    UNIQUE (script_id, version)
);

-- 备份任务公共信息
CREATE TABLE IF NOT EXISTS task (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    name              TEXT NOT NULL,
    task_type         TEXT NOT NULL,               -- directory | software
    enabled           INTEGER NOT NULL DEFAULT 1,
    schedule_cron     TEXT,                        -- 5 段 cron 表达式，为空表示仅手动执行
    storage_config_id INTEGER NOT NULL REFERENCES storage_config(id),
    remote_path       TEXT NOT NULL,
    created_at        TEXT NOT NULL,
    updated_at        TEXT NOT NULL
);

-- 目录备份任务专属配置
CREATE TABLE IF NOT EXISTS directory_task_config (
    task_id          INTEGER PRIMARY KEY REFERENCES task(id) ON DELETE CASCADE,
    source_dir       TEXT NOT NULL,
    use_gitignore    INTEGER NOT NULL DEFAULT 1,
    include_patterns TEXT NOT NULL DEFAULT '',     -- 每行一个 glob
    exclude_patterns TEXT NOT NULL DEFAULT '.DS_Store
._*
.Spotlight-V100/
.Trashes/
Thumbs.db
desktop.ini'
);

-- 软件数据备份任务专属配置
CREATE TABLE IF NOT EXISTS software_task_config (
    task_id           INTEGER PRIMARY KEY REFERENCES task(id) ON DELETE CASCADE,
    script_version_id INTEGER NOT NULL REFERENCES script_version(id),
    backup_params_json TEXT NOT NULL DEFAULT '{}',
    retention_count   INTEGER NOT NULL DEFAULT 0
);

-- 目录同步台账
CREATE TABLE IF NOT EXISTS sync_ledger (
    task_id      INTEGER NOT NULL REFERENCES task(id) ON DELETE CASCADE,
    rel_path     TEXT NOT NULL,
    size         INTEGER NOT NULL,
    mtime        REAL NOT NULL,
    content_hash TEXT,
    remote_key   TEXT NOT NULL,
    synced_at    TEXT NOT NULL,
    PRIMARY KEY (task_id, rel_path)
);

-- 软件备份历史（仅保存成功备份）
CREATE TABLE IF NOT EXISTS software_backup (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id           INTEGER NOT NULL REFERENCES task(id) ON DELETE CASCADE,
    run_id            INTEGER,
    script_version_id INTEGER NOT NULL REFERENCES script_version(id),
    schema_snapshot   TEXT NOT NULL,
    backup_params_json TEXT NOT NULL,
    remote_prefix     TEXT NOT NULL,
    file_count        INTEGER NOT NULL DEFAULT 0,
    total_size        INTEGER NOT NULL DEFAULT 0,
    created_at        TEXT NOT NULL
);

-- 执行记录
CREATE TABLE IF NOT EXISTS run_record (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id           INTEGER NOT NULL REFERENCES task(id) ON DELETE CASCADE,
    run_type          TEXT NOT NULL,               -- backup | restore
    task_type         TEXT NOT NULL,               -- directory | software
    trigger_type      TEXT NOT NULL,               -- manual | schedule
    status            TEXT NOT NULL,               -- queued | running | success | failed
    stage             TEXT,                        -- 最近阶段
    restore_backup_id INTEGER,                     -- 软件恢复所选的备份 ID
    restore_target    TEXT,                        -- 目录恢复目标
    started_at        TEXT NOT NULL,
    finished_at       TEXT,
    duration_ms       INTEGER,
    error_stage       TEXT,
    error_message     TEXT,
    log_path          TEXT,
    summary           TEXT
);

-- 执行产物清单
CREATE TABLE IF NOT EXISTS run_file (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id   INTEGER NOT NULL REFERENCES run_record(id) ON DELETE CASCADE,
    rel_path TEXT NOT NULL,
    size     INTEGER NOT NULL DEFAULT 0,
    action   TEXT NOT NULL                         -- uploaded|updated|deleted|skipped|downloaded|overwritten|removed
);

CREATE INDEX IF NOT EXISTS idx_run_record_task ON run_record(task_id);
CREATE INDEX IF NOT EXISTS idx_run_record_status ON run_record(status);
CREATE INDEX IF NOT EXISTS idx_software_backup_task ON software_backup(task_id);
CREATE INDEX IF NOT EXISTS idx_run_file_run ON run_file(run_id);
