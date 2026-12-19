# ADR 0003 · 默认启动核心服务，按需启用演示环境

**状态**　已采纳，依据 [#57](https://github.com/neobinary997/OpsPilot/issues/57) 和后续部署范围调整补录。

## 背景

首次查看报告无需构建 Java 应用。若每次启动都要求订单服务和监控组件就绪，演示依赖的下载或故障会阻塞核心服务。

## 决策

[根 Compose](../../compose.yaml) 默认只常驻 Python API 和专用 PostgreSQL。初始化凭据的容器完成后退出。[首页](../../apps/backend/src/opspilot/demo/application.py)使用随镜像发布的固定开发快照，复用调度、裁决和报告链路。诊断 API 与私有报告保留认证。

`demo` 配置额外启动订单服务、库存服务、订单数据库、Prometheus 和 Loki，供在线实验验证。Grafana 由独立实验栈提供，Alertmanager 由旁路告警栈提供。正式样本、答案和注入记录不进入产品镜像。

## 影响与复议条件

两种模式复用诊断数据库卷和凭据。切回核心模式需显式停止演示组件。首页成功不能证明在线取证正常，按[启动验收](../evaluation.md#57-本地一键体验验收)分别检查请求计数、日志关联和报告复用。

当前 Compose 面向本地体验。接入外部监控、拆分 API 与 Worker 或开放远程访问时，重新审查网络、身份和持久化边界，参见 [#55](https://github.com/neobinary997/OpsPilot/issues/55)。
