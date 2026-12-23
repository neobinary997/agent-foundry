SHELL := /bin/bash
.DEFAULT_GOAL := help
.PHONY: help doctor setup start stop restart status check test backend frontend build package clean deploy upgrade rollback

help:
	@awk -F ':.*## ' '/^[a-z]+:.*## / {printf "  make %-10s %s\n", $$1, $$2}' Makefile

doctor: ## 检查本地开发工具
	@bash scripts/doctor.sh

setup: doctor ## 安装锁定的前端依赖，解析后端编译依赖
	cd frontend && npm ci --ignore-scripts --no-audit --no-fund
	cd backend && mvn -B -ntp compile

start: doctor ## 编译后在后台启动前后端
	@bash scripts/dev.sh start

stop: ## 仅停止由本目录脚本启动的进程
	@bash scripts/dev.sh stop

restart: stop ## 重新构建并启动
	@$(MAKE) start

status: ## 查看本地进程与接口状态
	@bash scripts/dev.sh status

check: ## Shell 语法和 TypeScript 静态检查
	@for script in scripts/*.sh; do bash -n "$$script" || exit 1; done
	cd frontend && ./node_modules/.bin/tsc --noEmit

test: check ## 运行后端单元测试
	cd backend && mvn -B -ntp test

backend:
	cd backend && mvn -B -ntp verify
	@bash scripts/check-jar.sh

frontend:
	cd frontend && npm run build

build: backend frontend ## 测试并构建可执行 JAR 和前端静态文件

package: build ## 生成部署压缩包和 SHA-256 校验文件
	@bash scripts/package.sh

deploy: build ## 构建并部署指定版本，需 VERSION
	@bash scripts/deploy.sh deploy

upgrade: build ## 使用新版本号升级，需 VERSION
	@bash scripts/deploy.sh upgrade

rollback: ## 使用本机保留的旧镜像，需 VERSION
	@bash scripts/deploy.sh rollback

clean: ## 仅清理构建和打包产物
	@bash scripts/dev.sh assert-stopped
	rm -rf backend/target frontend/dist release
