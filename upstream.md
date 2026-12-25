# 上游来源记录

## 雷达快照（2026-12-26）

schemadiff 的问题域灵感来自当日开源雷达 `radar/2026-12-26/scored.json` 的 B 档条目，以及 API schema 演进中“旧客户端载荷在新版校验器下是否仍然合法”这一通用工程问题。以下字段照录自该快照；星标数只是当日记录，不代表实时数据。

| 字段 | 快照值 |
| --- | --- |
| 上游仓库 | [`prisma/orm`](https://github.com/prisma/orm) |
| 定位描述（原文） | “The Prisma ORM: write your application in TypeScript with human-readable queries instead of SQL. Host your database on Prisma Postgres and your app on Prisma Compute.” |
| 主要语言 | TypeScript |
| 许可证（SPDX） | Apache-2.0 |
| 星标数 | 47756 |
| Fork 数 | 2620 |
| 创建时间 / 最近推送 | 2019-06-20 / 2026-12-25T17:12:12Z |
| 雷达等级 / 分数 | B / 36.1 |
| 雷达理由 | `push<=3d`, `permissive`, `seen` |

公开 JSON Schema 规范（draft-07、2020-12）只作为公开标准的概念背景被参考：`type`、`required`、`properties`、`additionalProperties`、`enum`、数值/字符串/数组边界、`$ref`、注解与 `format` 的语义属于规范本身。本项目没有复制任何规范文本、测试套件或上游仓库的代码、文档、Schema 模型、迁移 DSL 或示例。

## 采用了什么，没有采用什么

- **只借鉴问题域**：数据库/API 契约（schema）会随版本演进，需要判断一次变更对既有合法数据意味着什么。这是通用的契约演进问题，不是对上游实现细节的复刻。
- **没有复制**上游的源代码、类型定义、schema 语言、迁移引擎、提示词、配置、文档、测试、资产、标识或界面。没有克隆或检索其源码来抄写实现。上游是 TypeScript 的 ORM；schemadiff 是独立的 Python 标准库实现，只读取两份 JSON Schema 文本并比较它们的校验约束方向，**不连接数据库、不做 ORM、不生成迁移、不调用 LLM**。
- **不是替代品**：schemadiff 不能安装、配置或代替上游工具，也不提供查询、建模、迁移或数据库托管能力。二者只在“schema 契约发生变化时如何评估兼容性”这一宽泛问题上相邻。
- **没有使用上游名称、商标或标识**作为背书，也没有暗示上游作者审阅或认可本项目。

## 许可证边界

上游项目依据 Apache-2.0 发布（以上为雷达元数据；本项目未分发其源码或衍生作品）。schemadiff 的原创代码、规则、测试、示例和文档由本项目以 **MIT** 许可发布，完整文本见 [LICENSE](LICENSE)。因为未复制上游作品，本项目不是上游的衍生作品；若将来需要引用上游代码，应另行保留其许可证与归属声明。

## 原创声明

实现定位、比较方向的定义、规则集与规则 ID/措辞、有限值域逐值校验（内置三值校验器）、`$ref` 本地解析与不可判定处理、finding 数据模型（severity/rule/path/old_path/new_path/old_value/new_value/reason）、中文报告、JSON 报告、CLI、测试与 CI 均为 schemadiff 独立设计。规则中涉及的 JSON Schema 关键字名称与语义是公开标准的一部分，不来自对任何上游仓库的复制。
