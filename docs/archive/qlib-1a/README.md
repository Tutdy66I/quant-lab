# QLIB-1A 阶段封存

2026-12-01

QLIB-1A 主动研发已暂停。QLIB-1B、项目集成、生产及实盘交易维持 No-Go，正式研究维持 `insufficient_evidence`。本记录仅归档工程结论。

## 已验证

- 项目基线 `54263f12d4c994aecd531ca924f2bd1dac291f2f`。Qlib 官方 v0.9.8 源码固定提交 `54355232463878d2eebb91fe0ee5fa7fa1f5976c`，已核验官方 Tag、Git 对象完整性及 MIT 许可证。 [官方源码发布](https://github.com/microsoft/qlib/releases/tag/v0.9.8)
- Windows Build Tools 2022 17.14.45、MSVC v143、MSBuild 和 Windows SDK 10.0.26100.0 已验收。CPython 3.12.14 x64 人工 C++ 扩展完成编译、链接、导入及调用。
- 固定源码依赖 `mlflow<3.13`。公开高危与严重公告的版本区间覆盖该约束内的稳定版本。上游 PR #2399 在封存时仍 Open，变更聚焦 FileStore 默认选择，现行版本上限仍在。 [固定依赖声明](https://github.com/microsoft/qlib/blob/54355232463878d2eebb91fe0ee5fa7fa1f5976c/pyproject.toml) · [CVE-2026-4035](https://github.com/advisories/GHSA-g35p-px32-whv6) · [CVE-2026-116690](https://github.com/advisories/GHSA-m65p-9j7q-6w33) · [上游 PR](https://github.com/microsoft/qlib/pull/2399)

## 封存限制\n\n- QLIB-0 原始交付件及其历史 SHA-256 未定位。现有记录来自后续会话。\n- 本轮仅核对封存与指纹，未重跑历史测试。工具链验收沿用 R2 的原始运行证据。\n\n## 待验收

符合安全要求的完整依赖锁、完整传递依赖审计、Qlib Wheel 构建、独立离线安装、Recorder 和四项 API 的运行回归、四类安全负例及网络与文件隔离均待验收。

## 恢复条件

可核验的上游兼容修复或单独授权的补丁评估，完整依赖安全准入，受控构建和离线运行验收，以及新的明确执行授权。没有自动恢复或定期复查安排。

