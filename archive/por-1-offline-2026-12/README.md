# Quant Lab POR-1 GitHub 最小归档预览

**仅供本地预览。候选待人工签收，未批准发布或部署。**

拟归档范围为这份简要说明、从固定 Git 基线 `0fa96ca5efe5fdb0c96f734b6b9a115e07808aff` 重建的单份补丁，以及对应校验清单。补丁只覆盖四个纸面观察源码文件和三个相关测试文件。已在临时基线文件上实际应用补丁，并核对七个结果文件的 SHA-256。两次历史 Windows 离线回归各为 33/33，人工签收尚未完成。 [候选源码补丁](candidate-from-baseline.patch) [基线、路径及摘要](preview-manifest.json)

发布选择只允许这三个预览文件，完整本地 ZIP 与阶段目录不在范围。排除真实或演示以外的密钥、令牌、公钥信任库及密钥托管配置、真实调度与签发回执、账本、行情快照和拒绝响应、Windows 事件和主机标识、账户或用户路径、原运行日志、原输入文件清单及本机敏感配置。补丁筛查了常见本机路径与凭据模式。未来发布前仍须对确切文件逐项人工审阅，核验公开基线可用性和发布授权。

实际部署 No-Go，7/28 天自然观察未启动。正式研究维持 `insufficient_evidence`，生产及实盘交易维持 No-Go。


The patch targets the historical baseline above. It is archived as a document; it does not apply cleanly to the preflight main commit 78a6179.
