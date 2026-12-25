# schemadiff

[![CI](https://github.com/uppercrusteve/schemadiff/actions/workflows/ci.yml/badge.svg)](https://github.com/uppercrusteve/schemadiff/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.10%2B-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

> **English TL;DR** — `schemadiff` is a zero-dependency Python 3.10+ CLI/library that compares an OLD and a NEW JSON Schema (draft-07 / 2020-12 common subset) and answers one question: **will every instance that was valid under OLD still be valid under NEW?** Each finding is `breaking`, `compatible`, `info` or `unverified`, with a JSON Pointer, before/after values and a Chinese explanation. Anything it cannot reliably decide (regex changes, combinators such as `oneOf`/`not`, unknown keywords, external `$ref`) is reported as `unverified` and is **never** presented as safe.

## 做什么

`schemadiff` 是 **JSON Schema 向后兼容性体检器**：输入旧版、新版两份 JSON Schema，输出逐项发现与总体结论。

**兼容方向（唯一定义）**：向后兼容 = **对新版校验器而言，旧版合法实例是否仍然通过**，即 `旧版接受的实例集合 ⊆ 新版接受的实例集合`。凡是会让旧版合法实例在新版下被拒绝的变化记为 `breaking`；放宽或等价的变化记为 `compatible`；不参与校验的注解、以及"不再声明但旧实例仍可通过"的变化记为 `info`。方向反过来（新版新增的字段/取值能否被旧版接受）**不是**本工具回答的问题。

- **零依赖**：仅用 Python 3.10+ 标准库；可直接 `python -m schemadiff`，也可 `pip install .` 后使用 `schemadiff` 命令，或作为库导入。
- **四种严重级别**，每条 finding 含 `severity`、`rule`、`path`（主 JSON Pointer）、`old_path`/`new_path`（两侧实际位置，缺失为 `null`）、`old_value`/`new_value`（原始前后值）、`reason`（中文原因）。
- **输出**：默认中文文本报告（`--json` 输出机器可读 JSON，字段稳定、与输入键顺序无关）。
- **策略与退出码**：`--fail-on breaking`（默认）、`--fail-on breaking+unverified`、`--fail-on never`，或 `--strict`（等价于 `breaking+unverified`）。退出码：`0` 未命中策略（兼容/仅 info/默认策略下仅 unverified），`1` 命中策略，`2` 输入错误（参数错误、文件不存在、非法 JSON、schema 形状非法、无法解析的本地 `$ref`）。
- **支持范围**：draft-07 / 2020-12 常用校验子集（见下表）；本地 `$ref`（`#`、`#/a/b`、`#anchor`，含 `$defs`/`definitions`）会解析；外部或无法解析的引用不会被联网获取，而是明确标为 `unverified`（本地坏引用属于输入错误，退出码 2）。

### 支持的关键字与判定规则

| 关键字 | `compatible`（放宽/等价） | `breaking`（收紧） | `unverified` / 特殊说明 |
| --- | --- | --- | --- |
| `type` | 类型集合扩大（`integer → number`）、新增 `null`、类型移除、语义等价写法 | 集合缩小（`number → integer`）、移除 `null`、新增类型限制 | `integer ⊂ number` 按原子类型精确比较 |
| `required` | 移除必填字段 | 新增必填字段（旧对象可缺该字段） | 即使新版提供 `default` 仍为 `breaking`：`default` 只是注解，不填充字段、不满足 `required` |
| `properties` | 旧版 `additionalProperties=false` 时新增可选属性；公共属性递归比较中放宽 | 旧版 `additionalProperties=false` 时删除属性定义；公共属性递归中收紧 | 旧版开放（`additionalProperties=true`，默认）时**新增带约束的属性也是 `breaking`**：旧版对同名键本无约束，新版开始约束它。旧版开放时删除属性且新版仍开放 → `info` |
| `additionalProperties` | `false → true/schema`；`schema → true`；schema 放宽 | `true → false`；`true → schema`；`false` 以上收紧；schema 收紧 | schema 形式会递归比较 |
| `enum` / `const` | 取值集合扩大、移除枚举限制、等价写法、旧版有限合法值全部通过新版 | 收窄/替换取值范围、新增枚举限制、旧版合法值被新版其它约束拒绝 | `const` 视为单值枚举；`1 == 1.0` 但 `true != 1`；旧版有 `enum`/`const`（或纯 `null`/`boolean` 类型）时**逐值用三值校验器精确判定**（含组合关键字） |
| 数值：`minimum` / `exclusiveMinimum` / `maximum` / `exclusiveMaximum` | 下界下调/移除、上界上调/移除、等价写法 | 下界上调/新增、上界下调/新增、同一数值从包含变不包含 | 合并计算**有效边界**；`integer` 类型按整数阈值并计入 `multipleOf` 网格；两侧 `multipleOf` 相同时按倍数网格比较 |
| `multipleOf` | 移除、改为旧倍数的因子、整数域等价 | 新增、改为更大/不可整除的倍数 | 用 `Fraction` 按十进制精确比较；`integer` 类型下按"约分后的分子"判定（如 `multipleOf: 0.5` 对整数无约束） |
| 字符串：`minLength` / `maxLength` | 下调最小长度、上调/移除最大长度 | 上调最小长度、下调/新增最大长度 | 仅当新旧两侧都允许 `string` 实例时比较 |
| `pattern` | 移除约束；新版 pattern 属于恒真集合（`""`、`".*"`、`"[\\s\\S]*"`、`"^[\\s\\S]*$"`） | — | **任何其它新增/修改都标 `unverified`**：不对正则语言包含关系做猜测，不冒充兼容也不硬判破坏 |
| 数组：`minItems` / `maxItems` / `uniqueItems` / `items` | 边界放宽、移除 `items`/`uniqueItems`、`items → true`/空约束 | 最小长度上调、最大长度下调/新增、新增 `uniqueItems`、新增或收紧 `items` | `items` 递归比较（路径如 `/items/type`）；数组（元组）形式 `items` 变化 → `unverified` |
| 对象计数：`minProperties` / `maxProperties` | 放宽；`minProperties` 计入 `required` 后有效下界不变视为等价 | `minProperties` 有效下界上调、`maxProperties` 下调/新增 | `required` 的增删由 `required.*` 单独报告 |
| 布尔 schema `true` / `false` | 旧版为 `false`（无合法实例，空洞兼容）；新版为 `true`/仅注解/空对象 | 旧版非空而新版为 `false`；旧版 `true` 而新版加约束 | 新版为 `false` 且旧版含未建模关键字 → `unverified` |
| `format` | — | — | 变化 → `unverified`（draft-07/2020-12 默认是注解，但部分校验器会断言） |
| 注解：`title`、`description`、`default`、`examples`、`$comment`、`readOnly`、`writeOnly`、`deprecated`、`$schema`、`$id`、`$anchor` 等 | — | — | 变化 → `info`；其中 `$schema` 变化会提示未建模方言专属语义 |
| 未支持/复杂关键字 | — | — | `allOf`、`anyOf`、`oneOf`、`not`、`if`/`then`/`else`、`patternProperties`、`propertyNames`、`dependentSchemas`、`dependentRequired`、`dependencies`、`prefixItems`、`additionalItems`、`contains`、`minContains`、`maxContains`、`unevaluatedProperties`、`unevaluatedItems`、`$dynamicRef`、`$recursiveRef`、`$recursiveAnchor`、`$dynamicAnchor`、`$vocabulary`、`contentSchema` 发生变化 → `unverified`；两侧完全相同则相互抵消。**任何未识别关键字**发生变化（如 `x-*`、OpenAPI 的 `nullable`）→ `unverified` |
| `$ref` | 解析后的目标按同一套规则比较 | 目标内出现收紧 | 外部引用、或 `$ref` 带校验同级关键字 → `unverified`；纯循环引用按无约束处理，递归引用有环检测 |
| `$defs` / `definitions` | 仅作为引用目标参与比较，未被引用的定义差异不产生 finding | — | — |

### `unverified` 边界（不把未验证当安全）

- `unverified` 表示"本工具无法可靠判定"，**既不是兼容也不是破坏**；`verdict` 只有在没有 `breaking` 且没有 `unverified` 时才会是 `compatible`/`identical`，否则为 `breaking` 或 `unverified`。JSON 中 `backward_compatible` 相应为 `true` / `false` / `null`。
- 默认策略 `--fail-on breaking` 下，仅含 `unverified` 的报告退出码为 `0`，但报告会明确警告"未验证不等于安全"；**CI 推荐使用 `--strict`（`--fail-on breaking+unverified`）让未验证项一并拦截**。
- 有限值域（旧版有 `enum`/`const`，或纯 `null`/`boolean` 类型且新版引入枚举）会逐个旧版取值跑内置三值校验器（`True`/`False`/`None`）；校验器遇到未知关键字、外部 `$ref`、`$ref` 同级校验、`unevaluated*` 等返回"未知"，此时输出 `unverified`。
- 方法定位：这是**规则级结构比较 + 有限值域精确校验**，不是完整的形式化包含性证明器。未变化的组合关键字不参与局部推理（例如旧版同时有 `oneOf` 与 `minimum`，只改 `minimum` 时仍按局部规则判断）；`patternProperties`/`unevaluatedProperties` 存在时，属性的增删与 `additionalProperties` 变化降级为 `unverified`。跨方言语义差异（如 `$schema` 切换、`format` 断言、`$ref` 同级）不做建模，按 `info`/`unverified` 明示。

### 示例

`examples/user-v1.json` → `examples/user-v2.json` 的演示变更包含全部四种级别：

```text
结论: BREAKING — 存在破坏性变更：旧版合法实例会被新版拒绝

[1] BREAKING  required.added  /required
    旧: ["id", "email"]  →  新: ["id", "email", "displayName"]
[2] BREAKING  type.null_removed  /properties/age/type
    旧: ["integer", "null"]  →  新: "integer"
[3] BREAKING  numeric.lower_bound.tightened  /properties/age/minimum
    旧: 0  →  新: 18
[4] COMPATIBLE  properties.added  /properties/displayName
[5] UNVERIFIED  string.pattern.added  /properties/email/pattern
[6] BREAKING  properties.removed  /properties/legacyCode
[7] COMPATIBLE  enum.widened  /properties/role/enum
[8] BREAKING  array.maxItems.tightened  /properties/tags/maxItems
[9] INFO  annotation.changed  /description
[10] INFO  annotation.changed  /$id

汇总: breaking=5 compatible=2 info=2 unverified=1 total=10
```

（上例为节选，完整输出含每条的原因。）

## 怎么跑

要求 Python 3.10+，无第三方依赖。在仓库根目录：

```bash
# 中文文本报告（默认 --fail-on breaking）
python -m schemadiff examples/user-v1.json examples/user-v2.json

# 机器可读 JSON（含 policy / verdict / backward_compatible / summary / findings）
python -m schemadiff examples/user-v1.json examples/user-v2.json --json

# 严格模式：breaking 或 unverified 都返回退出码 1
python -m schemadiff examples/user-v1.json examples/user-v2.json --strict

# 其它策略
python -m schemadiff old.json new.json --fail-on breaking+unverified
python -m schemadiff old.json new.json --fail-on never
python -m schemadiff --version
```

安装为命令（可选）：

```bash
pip install .
schemadiff old.json new.json --json
```

作为库使用：

```python
from schemadiff import compare, compare_files, load_schema_file, validate_instance

report = compare({"type": "integer"}, {"type": "number"})
assert report.verdict == "compatible" and report.exit_code == 0
print(report.to_text())          # 中文报告
print(report.to_json())          # JSON 字符串
for finding in report.findings:  # Finding: severity, rule, path, old_path, new_path, old_value, new_value, reason
    print(finding.severity, finding.rule, finding.path)
```

JSON 报告顶层结构：

```json
{
  "tool": "schemadiff",
  "version": "0.1.0",
  "direction": "backward: every instance that is valid under the OLD schema must also be valid under the NEW schema",
  "policy": {"fail_on": "breaking", "exit_code": 1},
  "verdict": "breaking",
  "backward_compatible": false,
  "summary": {"breaking": 1, "compatible": 0, "info": 0, "unverified": 0, "total": 1},
  "inputs": {"old": "old.json", "new": "new.json"},
  "findings": [
    {
      "severity": "breaking",
      "rule": "type.narrowed",
      "path": "/type",
      "old_path": "/type",
      "new_path": "/type",
      "old_value": "number",
      "new_value": "integer",
      "reason": "类型集合缩小：……"
    }
  ]
}
```

运行测试（仅标准库 `unittest`）：

```bash
python -m unittest discover -s tests -t . -v
```

CI 配置见 [`.github/workflows/ci.yml`](.github/workflows/ci.yml)：Python 3.10 / 3.12 / 3.13 矩阵，`permissions: contents: read`，`timeout-minutes: 10`，`concurrency` 取消过期运行，并执行 CLI 冒烟检查。

## 上游

问题域取自 2026-12-26 当日开源雷达 B 档条目 [`prisma/orm`](https://github.com/prisma/orm)（Prisma ORM，TypeScript，Apache-2.0，星标 47756）所代表的 schema/ORM 契约演进问题，以及 API schema 演进中"旧载荷在新版校验器下是否仍合法"这一通用问题；公开 JSON Schema 规范（draft-07 / 2020-12）仅作为标准概念背景。**只借鉴问题域，没有复制上游或任何第三方的代码、文档、测试或资产**，也未调用网络或 GitHub API。`prisma/orm` 与本项目没有隶属、赞助或背书关系，本项目不是 ORM、数据库工具或迁移引擎，也不是其替代品。详细来源快照与采用/未采用边界见 [`upstream.md`](upstream.md)。

## 许可

本项目以 **MIT License** 发布，Copyright (c) 2026 uppercrusteve，完整文本见 [`LICENSE`](LICENSE)。上游 `prisma/orm` 的元数据记录为 Apache-2.0；由于未分发其源码或衍生作品，本项目不是上游的衍生作品，也不包含 Apache-2.0 代码。若未来引入任何上游代码，须另行保留其许可证与归属声明。

## 原创

定位与兼容方向定义、规则集及规则 ID/措辞、finding 数据模型、三值校验器（有限值域逐值判定）、本地 `$ref` 解析与环检测、不可判定降级策略、中文/JSON 报告、CLI、示例、测试与 CI 配置均为本项目独立设计实现。关键字名称与校验语义来自公开的 JSON Schema 标准；实现代码、测试用例与文档均为原创，未复制任何上游仓库内容。作者：uppercrusteve。

## 已知限制

- 不支持远程/跨文件 `$ref` 获取，不解析 `$dynamicRef`/`$recursiveRef` 的动态作用域；这些位置标 `unverified`。
- `format` 不断言；`pattern` 不做正则语言包含判定；`patternProperties`、`unevaluated*`、组合关键字（`allOf`/`anyOf`/`oneOf`/`not`/`if`）的结构性变化标 `unverified`（旧版有限值域时由内置校验器逐值判定，属于例外）。
- 规则级判定假设旧版存在满足其它约束的实例；未做一般性的可满足性求解，因此组合约束与局部收紧叠加时可能偏保守（多报 `breaking`，不会把已知破坏报成兼容）。
- 只比较 JSON Schema 校验语义；`readOnly`/`writeOnly`/`deprecated` 等 API 文档语义、OpenAPI 对象模型、`discriminator` 等扩展不建模（变化时按注解 `info` 或未知关键字 `unverified` 处理）。
