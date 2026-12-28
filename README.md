# Datrelo

**Your Personal Data, Always Protected.**

Datrelo 是一款面向个人电脑的轻量级数据备份与恢复管理工具。它通过 Web 界面统一管理个人文件目录和各类软件数据的备份任务，将数据备份到 S3 兼容存储，并在需要时恢复到本地。

项目使用 Python 技术栈开发，目标是部署简单、资源占用低、易于维护。

> 项目状态：一期功能已实现（目录备份/恢复、软件备份/恢复、脚本管理、S3 存储、调度、执行记录与 Web 管理界面）。

## 快速开始

### 免安装运行（推荐）

已发布到 PyPI，可直接使用 [`uvx`](https://docs.astral.sh/uv/) 免安装启动：

```bash
# 启动 Web 服务（默认 http://127.0.0.1:8765）
uvx datrelo

# 指定监听地址、端口和数据目录
uvx datrelo --host 0.0.0.0 --port 8765 --data-dir ./data

# 仅启动服务、不启动定时调度器
uvx datrelo --no-scheduler
```

也可以使用 `pip install datrelo` 或 `pipx install datrelo` 安装后以 `datrelo` 命令运行。

### 源码开发

依赖使用 [`uv`](https://docs.astral.sh/uv/) 管理。

```bash
# 安装依赖
uv sync

# 启动 Web 服务（默认 http://127.0.0.1:8765）
uv run datrelo

# 指定监听地址、端口和数据目录
uv run datrelo --host 0.0.0.0 --port 8765 --data-dir ./data

# 仅启动服务、不启动定时调度器
uv run datrelo --no-scheduler
```

启动后访问 `http://127.0.0.1:8765`，在「存储管理」中配置 S3 兼容存储，再创建目录备份或软件备份任务。

数据默认保存在当前工作目录下的 `data/`（可通过 `--data-dir` 或环境变量 `DATRELO_DATA_DIR` 修改），包含：

- `datrelo.db`：SQLite 数据库，保存任务、脚本、存储配置、备份历史与执行记录。
- `config.toml`：应用配置文件，保存管理员账号（密码以哈希形式存储）。
- `scripts/`：上传的脚本历史版本。
- `logs/`：执行日志。
- `tmp/`：脚本执行使用的临时目录，执行结束后清理。
- `secret.key`：凭据加密密钥（文件权限 `0600`）。

常用环境变量：

| 变量 | 说明 |
|---|---|
| `DATRELO_DATA_DIR` | 数据目录 |
| `DATRELO_SECRET_KEY` | Flask session 密钥 |
| `DATRELO_PYTHON_BIN` | 执行备份脚本所用的 Python 解释器 |
| `DATRELO_SCHEMA_TIMEOUT` | `--schema` 执行超时（秒） |
| `DATRELO_SCRIPT_TIMEOUT` | 备份/恢复脚本执行超时（秒） |
| `DATRELO_LOG_MAX_BYTES` | 单次执行日志大小上限（字节） |
| `DATRELO_MAX_CONCURRENT_RUNS` | 全局并发执行上限，默认 `2`；超出上限的触发会排队等待空位 |

`examples/sample_backup.py` 是一个可参考的脚本示例，演示了 `--schema` 与备份/恢复协议。

面向脚本开发者的完整说明见 [`docs/script-developer-manual.md`](docs/script-developer-manual.md)。

## 访问控制

Datrelo 通过数据目录下的 `config.toml` 配置**单一管理员账号**，整个 Web 界面（除登录页、登出接口与静态资源外）都需要登录后才能访问。未登录访问任意页面都会跳转到登录页，登录成功后回到原目标页面。

### 1. 创建配置文件

在数据目录下创建 `config.toml`（与 `datrelo.db` 同级；若使用 `--data-dir` 或 `DATRELO_DATA_DIR`，配置文件随数据目录一起迁移）：

```toml
[admin]
username = "admin"
password_hash = "scrypt:32768:8:1$....$...."
```

`password_hash` 只保存哈希，不保存明文密码。

### 2. 生成密码哈希

使用项目依赖中的 Werkzeug 生成哈希（与运行时校验算法一致）：

```bash
uv run python -c "from werkzeug.security import generate_password_hash; print(generate_password_hash('你的密码'))"
```

将输出的整行字符串填入 `config.toml` 的 `password_hash` 字段。修改密码时重复该步骤并替换配置值即可。

### 3. 启动与登录

`config.toml` 缺失、TOML 格式错误或 `[admin]` 字段不完整时，服务会启动失败并给出明确提示。配置就绪后正常启动，访问任意页面会先进入登录页；登录态保存在浏览器会话 Cookie 中，关闭浏览器后需重新登录。

为降低暴力尝试的影响，登录页还启用了**进程内全局限速**：连续登录失败达到阈值后，会进入冷却期，后续需等待一段时间才能继续尝试；登录成功后失败计数会立即清零。该限速状态仅保存在内存中，服务重启后会自动重置。

## 发版流程

Datrelo 通过 Git 标签触发 GitHub Actions 自动发布到 PyPI。版本号的唯一事实源是 `pyproject.toml`；包内的 `__version__` 会在运行时动态读取包元数据，无需手动同步，因此发版只需维护一处版本号。

发布新版本：

```bash
# 1. 升级版本号（会同时更新 pyproject.toml 与 uv.lock）
uv version 0.1.12

# 2. 提交版本变更
git add pyproject.toml uv.lock
git commit -m "chore: 发布 0.1.12"

# 3. 打标签并推送（推送标签即触发发布）
git tag v0.1.12
git push origin main
git push origin v0.1.12
```

推送 `v*` 标签后，[`.github/workflows/publish-pypi.yml`](.github/workflows/publish-pypi.yml) 工作流会自动执行：

1. 校验标签版本与 `pyproject.toml` 中的版本一致，不一致则终止发布。
2. 构建 sdist 与 wheel 产物。
3. 通过 PyPI Trusted Publishing（OIDC）发布，无需配置 API Token。

也可在 GitHub Actions 页面手动触发该工作流。发布进度可在 <https://github.com/DustinPT/datrelo/actions> 查看。

注意事项：

- 标签必须采用 `v<版本号>` 格式（如 `v0.1.12`），且与 `pyproject.toml` 中的版本严格一致。
- PyPI 上已发布的版本号不可覆盖或复用；若发现发布内容有误，只能提升版本号后重新发布。

## 功能概览

Datrelo 提供两种备份任务：目录备份和软件数据备份。两种任务共用任务调度、远端存储、执行记录和日志等基础能力，但采用不同的数据管理方式。

### 目录备份

目录备份采用**单向镜像同步**，将本地目录同步到远端，并使远端内容与本地同步范围保持一致。

- 定时执行，也支持手动执行。
- 支持 `.gitignore` 规则。
- 支持配置 Include Pattern 和 Exclude Pattern。
- 新建任务时，Exclude Pattern 默认排除常见系统垃圾文件（如 `.DS_Store`、`Thumbs.db`）。
- 使用同步台账记录文件状态，尽量减少重复扫描和文件比对。
- 新增或修改的文件上传到远端；未变化的文件跳过；本地删除的文件也会从远端删除。
- 支持将远端数据恢复到本地原目录，也可以指定其他恢复目录。
- 恢复时以远端同步内容为准，使本地目标目录与远端同步范围重新一致。

**目录备份不保留历史快照或文件版本。** 远端只保存当前同步状态。误删除或覆盖文件后，如果同步已经完成，无法通过 Datrelo 找回之前的版本。

### 软件数据备份

软件数据备份通过 Python 脚本导出软件自身的数据，再由 Datrelo 将脚本生成的文件上传到远端。

- 定时执行，也支持手动执行。
- 支持使用内置脚本，也支持上传自定义 Python 脚本。
- 每次备份在独立的临时目录中执行，脚本生成的文件会被递归上传。
- 每次备份独立保存，支持选择某一次历史备份进行恢复。
- 每个任务可以配置备份保留数量，系统在新备份成功后清理超出保留数量的旧备份。
- 恢复时下载所选备份到临时目录，再调用对应 Python 脚本完成恢复。

### Python 备份脚本

Datrelo 将备份脚本作为可复用的扩展能力。脚本必须负责备份，是否支持恢复由脚本自己通过 JSON Schema 显式声明。

- 一期只支持 Python 脚本，不配置脚本支持的 OS。
- 添加脚本时，系统自动执行 `python <script.py> --schema` 获取参数模型。
- Schema 必须包含 `backup` 参数组，`restore` 参数组可选。
- 创建备份任务时，只展示并填写 `backup` 参数。
- 只有声明了 `restore` 的备份才支持恢复；执行恢复时，只要求填写 `restore` 参数；该次备份保存的 `backup` 参数会自动与新的 `restore` 参数组合后传给脚本。
- 脚本更新时创建新版本；历史备份记录其使用的脚本版本和备份参数，以便按原版本恢复。

### 远端存储

- 一期支持 S3 兼容存储。
- 存储连接可以由多个备份任务复用。
- 存储后端采用可扩展设计，后续再考虑 FTP、SFTP 等类型。

### Web 管理界面

通过 Web 界面管理备份任务和脚本，查看执行状态、历史记录及日志，并发起恢复操作。界面以简单直观、配置方便为目标。

## 两种备份任务的区别

| 对比项 | 目录备份 | 软件数据备份 |
|---|---|---|
| 数据来源 | 本地目录 | Python 脚本生成的数据 |
| 备份方式 | 单向镜像同步 | 每次执行生成独立备份 |
| 远端数据 | 只保留当前状态 | 保留多份历史备份 |
| 历史版本 | 不支持 | 按任务配置的数量保留 |
| 恢复方式 | 将远端内容同步到本地目录 | 下载所选备份，由 Python 脚本恢复 |
| 参数配置 | 目录及过滤规则 | Schema 自动生成备份、恢复参数表单 |

## Python 脚本协议

### 1. 获取参数模型

每个脚本必须支持 `--schema` 参数：

```bash
python backup.py --schema
```

脚本执行该命令时，必须向标准输出输出合法的 JSON Schema。标准输出只用于返回 Schema，不应混入普通日志。Schema 使用 JSON Schema Draft 2020-12，根对象必须包含 `backup` 参数组；`restore` 参数组可选。

示例：

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "type": "object",
  "properties": {
    "backup": {
      "type": "object",
      "title": "备份参数",
      "properties": {
        "include_history": {
          "type": "boolean",
          "title": "备份浏览历史",
          "default": true
        },
        "profile": {
          "type": "string",
          "title": "浏览器配置目录",
          "default": "Default"
        }
      },
      "required": ["profile"],
      "additionalProperties": false
    },
    "restore": {
      "type": "object",
      "title": "恢复参数",
      "properties": {
        "restore_history": {
          "type": "boolean",
          "title": "恢复浏览历史",
          "default": true
        },
        "restore_extensions": {
          "type": "boolean",
          "title": "恢复浏览器扩展",
          "default": true
        }
      },
      "additionalProperties": false
    }
  },
  "required": ["backup"],
  "additionalProperties": false
}
```

系统在添加脚本时执行 `--schema`，检查命令执行结果、JSON 格式和 Schema 合法性，并保存参数模型。创建任务时，系统根据 `backup` 参数模型生成表单；只有存在 `restore` 参数组的历史备份，才会在恢复入口中出现并生成恢复表单。

一期优先支持常用表单参数类型：`string`、`integer`、`number`、`boolean`、`enum`，以及 `required`、`default`、`description`、数值范围和字符串长度等常用约束。复杂嵌套参数可在后续版本扩展。

### 2. 脚本执行方式

备份和恢复共用同一个 Python 脚本。系统通过环境变量区分操作类型，并通过 JSON 配置文件传递参数。

| 环境变量 | 含义 |
|---|---|
| `BACKUP_ACTION` | 当前操作：`backup` 或 `restore` |
| `BACKUP_DIR` | 当前操作目录：备份时是输出目录，恢复时是输入目录 |
| `BACKUP_TASK_ID` | 备份任务 ID |
| `BACKUP_RUN_ID` | 本次执行 ID |
| `BACKUP_CONFIG_FILE` | 本次执行的 JSON 参数文件路径 |

系统启动脚本时，将 `BACKUP_DIR` 设置为当前工作目录（CWD）。

备份时传入的参数文件示例：

```json
{
  "backup": {
    "include_history": true,
    "profile": "Default"
  },
  "restore": {}
}
```

恢复时，系统读取所选历史备份保存的备份参数，并与用户本次填写的恢复参数组合：

```json
{
  "backup": {
    "include_history": true,
    "profile": "Default"
  },
  "restore": {
    "restore_history": true,
    "restore_extensions": false
  }
}
```

脚本根据 `BACKUP_ACTION` 执行对应逻辑，并从 `BACKUP_CONFIG_FILE` 读取参数。

### 3. 备份执行流程

1. 创建本次备份专用的临时目录。
2. 将临时目录设置为 CWD，并通过 `BACKUP_DIR` 注入。
3. 将任务配置的备份参数写入 JSON 文件。
4. 设置 `BACKUP_ACTION=backup`，启动 Python 脚本。
5. 脚本将备份产物写入 `BACKUP_DIR`。
6. 脚本成功退出后，系统递归上传目录中的所有文件。
7. 上传成功后保存本次备份的元数据和备份参数快照，并清理临时目录。

### 4. 恢复执行流程

1. 用户选择一份历史备份。
2. 系统读取该备份对应的脚本版本、Schema 和备份参数快照。
3. 如果该备份声明了 `restore` 参数组，系统根据 `restore` Schema 展示恢复参数表单；若 `restore` 无字段，则可直接提交恢复。
4. 创建临时恢复目录，将所选备份的文件下载到该目录。
5. 将临时目录设置为 CWD，并通过 `BACKUP_DIR` 注入。
6. 将历史备份参数与本次恢复参数组合，写入 JSON 配置文件。
7. 设置 `BACKUP_ACTION=restore`，启动生成该备份时使用的 Python 脚本版本。
8. 脚本执行结束后清理临时目录。未声明 `restore` 的备份不会出现在恢复入口中。

## 设计原则

- **轻量运行：** 优先选择资源占用低、部署简单的实现，避免引入不必要的服务组件。
- **本地优先：** 任务调度和脚本执行在个人电脑本地完成，远端存储用于保存备份数据。
- **职责清晰：** 目录镜像同步与软件数据归档采用不同的数据管理策略，共用必要的基础设施。
- **可扩展：** 通过 Python 脚本扩展软件备份能力，通过存储后端抽象扩展远端存储类型。
- **可恢复：** 软件备份保存脚本版本和参数快照，确保恢复时能够取得生成该备份时的执行上下文。

## 安全注意事项

自定义备份脚本会在本机执行，具备执行进程权限范围内的系统访问能力。只应添加可信脚本，并尽量使用普通用户权限运行。脚本执行需要设置超时和输出大小限制；访问密钥等敏感参数不应写入普通日志。临时目录应在成功、失败或异常退出后清理。

目录镜像同步会将本地删除和修改同步到远端，恢复也会以远端内容为准更新目标目录。使用前应确认同步方向和目标路径，避免误操作造成数据覆盖或删除。

## 一期范围

一期聚焦以下能力：

- 本地目录到 S3 兼容存储的单向镜像同步，以及反向恢复。
- 基于 Python 脚本的软件数据备份和恢复。
- Python 脚本上传、版本管理和 JSON Schema 自动发现。
- 软件备份数量保留策略。
- 定时调度、手动执行、执行记录和日志。
- 简洁易用的 Web 管理界面。

一期暂不包含：

- 目录备份的历史快照、文件版本和版本回滚。
- Shell 等其他脚本语言。
- FTP、SFTP 等非 S3 存储后端。
- 复杂的脚本依赖隔离和脚本运行环境编排。

## 项目名称

- 产品名称：**Datrelo**
- Git 仓库名称：`datrelo`
- 产品定位：轻量级个人数据备份与恢复管理工具。
