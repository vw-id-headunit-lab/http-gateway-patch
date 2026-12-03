# 3001 适配记录

验证日期：2026-12-03。支持固件：2995、3001。

## 差量与摘要

2995 的输入／输出摘要保存在 `manifest.json`，3001 的对应摘要保存在 `compatibility.json`。`targets.tsv` 分别使用 `factory` 和 `factory-3001` 标识；两种固件共用每个程序 12 个范围、57 字节的现有差量，差量文件和 TLS 库均未改变。未知输入和混合两个固件的 B2C／B2B 组合在改动前退出。

3001 重建后的所有可执行节与对应的上游 2995 v5 完全一致；其余差异仅为 GNU build-id、`.rodata` 内构建路径和 `.gnu_debuglink`。两个程序的 `.text` 均为 302524 字节，SHA-256 为 `7ca6a9ea743b4391dba56da5dbc2db34e15e69880dcff4871497bbb7d7bbf10a`。可使用 `scripts/verify_compatibility.py` 和保存在仓库外的完整输入／参考文件复核。

## 运行验证与适用边界

3001 的差量已在 BetterMEB 受管集成中完成远程验证：B2C 50007、B2B 50006 均 active，候选完整摘要、TLS 库加载及五条 UID 选路核验通过。每个端口分别测试百度 HTTP、example.com HTTP、百度明文 443 补 TLS、百度 HTTPS CONNECT，共 8 项返回 HTTP 200，HTTPS 使用正常证书校验。停止后恢复原厂服务路径并撤销本次选路，原厂文件保持不变。

现场为 IPv4 热点；原固定 DNS `221.6.4.66` 超时，代理 UID 查询 `223.5.5.5`、`119.29.29.29` 成功，本仓库采用这两个独立 DNS。IPv6 公网出口可选，table 20 的 IPv4 默认出口仍必须存在。缺少 IPv4 出口时手动部署需等待热点连接后重试；开机恢复单元沿用失败重试。WLAN 出口无需 l2tpeth0 的 PMTU 反馈规则。

仓库 CI 使用动态合成数据，覆盖两套固件的文件补丁、预检、服务应用／回滚、开机资源检查、混合固件拒绝、外部更改和 IPv4 单栈；不携带车机文件。公网测试来自受管集成，不代表独立脚本已在同一车机并行部署；不要与 BetterMEB 网关插件同时启用。独立开机恢复与整车应用验收尚未在 3001 上完成。

已用仓库外保存的真实 3001 文件副本验证 `patch_binary.sh check/apply/check/rollback`：两个程序输出摘要与固定值完全匹配，回滚后逐字节恢复原输入；原始文件未改动。发布包重新打开并通过同一白名单审计。

## 私有输入复核

```sh
python3 scripts/verify_compatibility.py --factory-dir /private/3001-factory \
  --reference-v5-dir /private/upstream-2995-v5
python3 scripts/generate_delta.py --system-version 3001 \
  --factory-dir /private/3001-factory --modified-dir /private/3001-v5 \
  --output /private/new-delta-staging
```

完整输入、重建输出和本机备份必须留在仓库与发布包之外。旧的 2995 原厂／v5 摘要继续受支持；已有部署应先用其原安装目录回滚，再采用更新后的软件包应用。保留原安装目录和状态，遇到外部更改时检查恢复记录。
