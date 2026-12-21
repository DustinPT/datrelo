# Datrelo 脚本开发手册

本文面向为 Datrelo 编写“软件数据备份脚本”的开发人员。目标是让脚本可以直接接入 Datrelo 的脚本管理、任务创建、备份执行，以及可选的恢复流程。

Datrelo 是一款面向个人电脑的轻量级数据备份与恢复工具，通过 Web 界面统一管理本地数据的备份任务，并将备份结果保存到 S3 兼容存储。它同时支持两类任务：

- 目录备份：直接把本地目录同步到远端。
- 软件数据备份：由 Python 脚本负责导出软件自身的数据，并可按需声明恢复能力；Datrelo 负责调度执行、参数管理、备份上传、历史记录保存和恢复入口。

这份手册聚焦第二类场景。也就是说，你编写的不是一个独立运行的完整备份系统，而是接入 Datrelo 的一个“软件备份适配器”：脚本负责理解目标软件的数据结构并完成导出，并可在需要时补充恢复实现；Datrelo 负责把这套能力接入统一的任务管理和备份流程。

## 1. 你需要实现什么

每个 Datrelo 脚本都是一个单独的 Python 文件，至少需要承担以下职责：

1. 响应 `--schema`，向标准输出返回参数模型。
2. 根据运行时环境变量执行 `backup`，以及可选的 `restore`。

最小行为要求：

- `python your_script.py --schema` 返回合法 JSON Schema，退出码为 `0`。
- 备份时把产物写入 `BACKUP_DIR`。
- 如果脚本声明了恢复能力，恢复时从 `BACKUP_DIR` 读取已下载的备份文件并执行恢复。
- 成功返回 `0`，失败返回非 `0`。

参考实现：[`examples/sample_backup.py`](file:///Users/wengjing/vscode/datrelo/examples/sample_backup.py)

## 2. 脚本生命周期

### 2.1 注册脚本

当用户在 Web 界面上传脚本时，Datrelo 会执行：

```bash
python your_script.py --schema
```

系统会校验：

- 命令是否成功退出
- 标准输出是否为合法 JSON
- Schema 是否符合 Datrelo 一期支持范围

如果校验失败，脚本不会注册成功。

### 2.2 执行备份

备份时，Datrelo 会：

1. 创建独立临时目录。
2. 将备份参数写入 JSON 配置文件。
3. 注入运行环境变量。
4. 以临时目录作为当前工作目录执行脚本。
5. 脚本退出成功后，递归上传 `BACKUP_DIR` 内的全部文件。

注意：系统只上传文件，不上传空目录占位。因此需要保留目录结构时，应至少让目录中存在实际文件。
如无特殊需要，建议优先将备份结果打成一个或少量压缩包再写入 `BACKUP_DIR`，这样通常可以减少小文件数量，降低上传开销，并减少本地临时目录与远端存储的磁盘占用。
如果实现上可行，建议直接将源文件打包写入压缩包，而不是先落到额外的临时目录或中间文件后再二次打包，以减少不必要的文件 IO。

### 2.3 执行恢复（可选）

只有在脚本 Schema 声明了 `restore` 参数组时，Datrelo 才会提供恢复入口。恢复时，Datrelo 会：

1. 下载选定历史备份中的全部文件到临时目录。
2. 将“历史备份时的 backup 参数”和“本次填写的 restore 参数”合并写入配置文件。
3. 使用生成该备份时对应的脚本版本执行恢复。

这意味着：

- 恢复逻辑必须兼容旧版本备份产物。
- 一次备份未来总是由当时的脚本版本负责恢复，而不是任务当前绑定的最新版本。

## 3. Schema 协议

### 3.1 调用方式

脚本必须支持：

```bash
python your_script.py --schema
```

要求：

- 标准输出只能输出 Schema JSON。
- 不要在 `--schema` 模式下向标准输出打印日志。
- 失败时返回非 `0`，并把错误写到标准错误。

### 3.2 根结构

根节点必须是对象，并定义 `backup` 参数组。`restore` 参数组可选；如果脚本不支持恢复，可以完全省略。

推荐模板：

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "type": "object",
  "required": ["backup"],
  "properties": {
    "backup": {
      "type": "object",
      "title": "备份参数",
      "properties": {},
      "required": [],
      "additionalProperties": false
    }
  },
  "additionalProperties": false
}
```

如果脚本支持恢复，建议继续声明 `restore` 参数组；即使恢复阶段没有额外参数，也可以保留空的 `properties`，这样系统会把它识别为“支持恢复但无需额外恢复参数”。

### 3.3 一期支持的字段类型

当前仅支持以下基础类型：

- `string`
- `integer`
- `number`
- `boolean`

不支持：

- `object` 类型字段
- `array`
- `oneOf` / `anyOf` / `allOf`
- 嵌套对象
- 自定义复杂结构

### 3.4 参数组允许的关键字

`backup` 和 `restore` 参数组仅允许使用：

- `type`
- `title`
- `description`
- `properties`
- `required`
- `additionalProperties`

### 3.5 单个字段允许的关键字

每个字段仅允许使用：

- `type`
- `title`
- `description`
- `default`
- `enum`
- `minimum`
- `maximum`
- `minLength`
- `maxLength`
- `pattern`

额外约束：

- 每个字段都必须提供 `title`。
- `enum` 仅支持 `string`、`integer`、`number` 类型字段。
- `required` 中列出的字段名必须已经在 `properties` 中定义。
- `minimum` / `maximum` 只能用于数字字段。
- `minLength` / `maxLength` / `pattern` 只能用于字符串字段。

### 3.6 一个可直接使用的示例

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "type": "object",
  "required": ["backup"],
  "properties": {
    "backup": {
      "type": "object",
      "title": "备份参数",
      "properties": {
        "source": {
          "type": "string",
          "title": "待备份目录",
          "description": "需要备份的本地目录绝对路径"
        },
        "include_meta": {
          "type": "boolean",
          "title": "包含目录清单",
          "default": true
        }
      },
      "required": ["source"],
      "additionalProperties": false
    },
    "restore": {
      "type": "object",
      "title": "恢复参数",
      "properties": {
        "target": {
          "type": "string",
          "title": "恢复目标目录",
          "description": "将备份内容还原到的本地目录绝对路径"
        },
        "overwrite": {
          "type": "boolean",
          "title": "覆盖同名文件",
          "default": true
        }
      },
      "required": ["target"],
      "additionalProperties": false
    }
  },
  "additionalProperties": false
}
```

## 4. 运行时协议

### 4.1 环境变量

执行脚本时，Datrelo 会注入以下环境变量：

| 变量 | 含义 |
|---|---|
| `BACKUP_ACTION` | 当前操作，值为 `backup` 或 `restore` |
| `BACKUP_DIR` | 当前操作目录。备份时为输出目录，恢复时为输入目录 |
| `BACKUP_TASK_ID` | 任务 ID |
| `BACKUP_RUN_ID` | 本次执行 ID |
| `BACKUP_CONFIG_FILE` | 本次执行的 JSON 配置文件路径 |

同时，脚本的当前工作目录也会被设置为 `BACKUP_DIR`。

### 4.2 配置文件格式

备份时：

```json
{
  "backup": {
    "source": "/Users/demo/AppData"
  },
  "restore": {}
}
```

恢复时：

```json
{
  "backup": {
    "source": "/Users/demo/AppData"
  },
  "restore": {
    "target": "/Users/demo/RecoveredAppData",
    "overwrite": true
  }
}
```

建议脚本统一从 `BACKUP_CONFIG_FILE` 读取配置，不要依赖命令行参数传业务参数。

### 4.3 成功与失败

- 退出码 `0`：执行成功
- 非 `0`：执行失败

备份失败后，本次结果不会被记录为可恢复备份。

## 5. 建议的脚本结构

建议按下面的结构组织脚本。以下示例展示的是“不提供恢复能力”的最小模板：

```python
#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "required": ["backup"],
    "properties": {
        "backup": {
            "type": "object",
            "title": "备份参数",
            "properties": {},
            "additionalProperties": False,
        },
    },
    "additionalProperties": False,
}


def load_config() -> dict:
    path = os.environ.get("BACKUP_CONFIG_FILE")
    if not path:
        raise SystemExit("缺少环境变量 BACKUP_CONFIG_FILE")
    return json.loads(Path(path).read_text(encoding="utf-8"))


def run_backup(config: dict) -> int:
    backup_dir = Path(os.environ["BACKUP_DIR"])
    # 向 backup_dir 写入备份产物
    return 0


def main() -> int:
    if "--schema" in sys.argv:
        print(json.dumps(SCHEMA, ensure_ascii=False))
        return 0

    config = load_config()
    action = os.environ.get("BACKUP_ACTION")
    if action == "backup":
        return run_backup(config)
    print(f"未知操作: {action}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
```

如果你需要恢复能力，可以在 `properties` 下额外声明 `restore` 参数组，并补充 `run_restore()` 与 `action == "restore"` 分支。

## 6. 本地开发与调试

### 6.1 校验 Schema

在仓库根目录执行：

```bash
uv run python path/to/your_script.py --schema
```

重点检查：

- 退出码是否为 `0`
- 输出是否为合法 JSON
- 输出中是否混入了调试日志

### 6.2 本地模拟一次备份

```bash
TMP_DIR="$(mktemp -d)"
CONFIG_FILE="$(mktemp)"

cat > "$CONFIG_FILE" <<'EOF'
{"backup":{"source":"/absolute/source/path"},"restore":{}}
EOF

BACKUP_ACTION=backup \
BACKUP_DIR="$TMP_DIR" \
BACKUP_TASK_ID=1 \
BACKUP_RUN_ID=1001 \
BACKUP_CONFIG_FILE="$CONFIG_FILE" \
uv run python path/to/your_script.py
```

执行后检查：

- 产物是否都写到了 `"$TMP_DIR"` 内
- 目录结构是否符合恢复需要
- 脚本是否返回 `0`

### 6.3 本地模拟一次恢复

先把测试备份文件放入临时目录，再执行：

```bash
TMP_DIR="/path/to/mock-backup-dir"
CONFIG_FILE="$(mktemp)"

cat > "$CONFIG_FILE" <<'EOF'
{"backup":{"source":"/absolute/source/path"},"restore":{"target":"/absolute/restore/path","overwrite":true}}
EOF

BACKUP_ACTION=restore \
BACKUP_DIR="$TMP_DIR" \
BACKUP_TASK_ID=1 \
BACKUP_RUN_ID=1002 \
BACKUP_CONFIG_FILE="$CONFIG_FILE" \
uv run python path/to/your_script.py
```

## 7. 编写建议

### 7.1 日志

- `--schema` 模式下不要向标准输出打印任何日志。
- 运行模式下可以输出必要日志，Datrelo 会采集标准输出和标准错误。
- 不要打印敏感信息，如访问令牌、密码、私钥、Cookie。
- 不要输出超大日志；系统对单次采集日志有长度截断。

### 7.2 备份产物设计

- 保持备份目录结构稳定，便于旧版本恢复。
- 尽量生成明确、可审计的产物，如 `manifest.json`、元数据文件或导出结果文件。
- 如无特殊需要，建议将导出结果打成一个或少量压缩包，避免产生大量小文件。这样通常能减少上传对象数量，并减少本地临时目录与远端存储的磁盘占用。
- 如果实现上可行，尽量直接将源文件写入压缩包，避免先展开到额外的临时目录或中间文件后再打包，以减少不必要的文件 IO。
- 恢复逻辑不要依赖运行机上的临时外部状态，应尽量只依赖 `BACKUP_DIR` 中的产物和传入参数。

### 7.3 错误处理

- 外部依赖不存在时尽早失败，并给出可定位的错误信息。
- 用户参数非法时直接返回失败，不要静默忽略。
- 需要人工处理的问题写到标准错误，便于在执行日志中定位。

### 7.4 幂等性

能做的话，尽量让恢复逻辑支持重复执行。常见方式：

- 提供 `overwrite` 之类的显式开关
- 对已存在目标做清晰判断
- 避免一半覆盖、一半跳过但又没有日志说明

## 8. 常见坑位

### 8.1 `--schema` 模式打印了普通日志

这会导致 Datrelo 解析 JSON 失败，脚本无法注册。

### 8.2 备份产物写到了 `BACKUP_DIR` 之外

系统只会上传 `BACKUP_DIR` 内的文件，写到别处的内容不会进入备份。

### 8.3 恢复依赖当前任务参数而不是历史备份参数

恢复时传入的 `backup` 参数来自历史快照，不一定等于当前任务最新配置。脚本要以配置文件中的内容为准。

### 8.4 升级脚本后破坏旧备份兼容性

历史备份会继续使用旧脚本版本恢复。如果你的产物格式会变化，需要同步维护旧版本恢复路径，或者通过版本化目录/元数据明确区分。

## 9. 上传前检查清单

- [ ] `uv run python your_script.py --schema` 能成功输出合法 JSON
- [ ] Schema 至少包含 `backup`；如支持恢复，再声明 `restore`
- [ ] 每个字段都定义了 `title`
- [ ] 没有使用 Datrelo 一期不支持的复杂类型
- [ ] 备份时所有产物都写入 `BACKUP_DIR`
- [ ] 如无特殊需要，备份产物已优先打成一个或少量压缩包，避免产生大量小文件
- [ ] 如果实现上可行，已尽量直接将源文件打包进压缩包，避免额外的临时目录、中间文件和不必要的文件 IO
- [ ] 恢复时只依赖 `BACKUP_DIR` 和配置文件即可执行
- [ ] 失败时返回非 `0`
- [ ] 不会在日志中打印敏感信息

## 10. 参考文件

- 协议示例：[`examples/sample_backup.py`](file:///Users/wengjing/vscode/datrelo/examples/sample_backup.py)
- 协议校验实现：[`src/datrelo/services/schema_service.py`](file:///Users/wengjing/vscode/datrelo/src/datrelo/services/schema_service.py)
- 运行时执行实现：[`src/datrelo/services/software_run_service.py`](file:///Users/wengjing/vscode/datrelo/src/datrelo/services/software_run_service.py)
