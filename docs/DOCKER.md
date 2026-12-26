# Docker 部署（非 fnOS / Linux）

硬盘哨兵可以在普通 Linux 主机上用 Docker 运行，不需要飞牛 fnOS。当前镜像为 **linux/amd64**，因为内置的 `HDSentinel` console 和 `smartctl` 是 x86_64 二进制。

Docker 模式通过 `/dev`、`/sys` 和 `smartctl` 访问真实磁盘，监控、SMART、表面测试、坏道检测和历史快照能力与 fnOS 版一致。

## 快速开始

在项目根目录执行，直接拉取 GitHub Container Registry 上已发布的镜像：

```bash
docker compose pull
docker compose up -d
```

也可以从当前源码构建：

```bash
docker compose up -d --build
```

打开：

```text
http://<NAS_IP>:18766/
```

数据会保存在仓库根目录的 `data/` 下：

```text
data/settings.json
data/hdsentinel.db
```

`docker compose down` 不会删除 `data/`。升级代码后重新构建即可：

```bash
docker compose build --no-cache
docker compose up -d
```

镜像地址：`ghcr.io/gwenliang/hdsentinel-fnos:1.11.5`。GitHub Actions 会在 `main` / 标签推送时重新构建并发布镜像；镜像包为公开可拉取。

如果 18766 已被本机其他服务占用，可以修改宿主机端口：

```bash
HDS_PORT=18767 docker compose up -d
```

## Compose 做了什么

`docker-compose.yml` 会：

```yaml
privileged: true
```

镜像内运行的应用需要直接读取裸盘并执行 `smartctl`、`SG_IO`、表面读写测试和坏道检测，因此必须开放 raw disk 权限。

挂载：

```yaml
- ./data:/data              # 设置、SQLite、快照、事件
- /dev:/dev                 # SATA / SAS / NVMe 块设备
- /sys:/sys:ro              # lsblk、SMR zoned、设备信息
- /run/udev:/run/udev:ro    # 设备元数据
- /proc/1/mountinfo:/host/mountinfo:ro
```

最后一项是为了让容器知道**宿主机上哪些磁盘正在挂载**。容器拥有独立 mount namespace，`lsblk` 在容器内默认看不到宿主机挂载点；应用会读取宿主机 `mountinfo` 并合并到 lsblk 信息里，保证挂载盘不会被误判为“可写测试”的盘。

如果不挂载 `mountinfo`，界面可能仍能显示磁盘，但写入/修复保护会不完整，**不要这样运行**。

## 不用 Compose 时

使用已发布镜像：

```bash
docker run -d \
  --name hdsentinel \
  --restart unless-stopped \
  --init \
  --privileged \
  -p 18766:18766 \
  -e TZ=Asia/Shanghai \
  -e HDS_HOST_MOUNTINFO=/host/mountinfo \
  -v "$(pwd)/data:/data" \
  -v /dev:/dev \
  -v /sys:/sys:ro \
  -v /run/udev:/run/udev:ro \
  -v /proc/1/mountinfo:/host/mountinfo:ro \
  ghcr.io/gwenliang/hdsentinel-fnos:1.11.5
```

或者先本地构建：`docker build -t hdsentinel-fnos:1.11.5 .`，把最后一行替换为 `hdsentinel-fnos:1.11.5`。

健康检查：

```bash
curl http://127.0.0.1:18766/api/health
```

## 安全说明

- 容器必须使用 `privileged: true` 才能操作裸盘。请只在可信宿主机运行。
- Web UI 默认没有登录认证，端口请只暴露给局域网或通过反向代理限制访问。
- 破坏性测试和修复仍需要应用内设置破坏性测试口令，并在页面中输入确认词。
- 容器内没有 `systemd-inhibit`，表面测试/坏道检测的“阻止系统休眠”选项在 Docker 下不会生效；如有需要请在宿主机侧关闭休眠。
- 容器内不能执行 fnOS 的应用中心生命周期操作，系统盘挂载保护依赖宿主机 `mountinfo` 和 `lsblk`。
- 不要把宿主机的 Docker socket、整个 `/` 或系统盘挂进容器。

## 从 fnOS 应用迁移数据

如果要把已经在飞牛上运行的配置迁到 Docker：

```text
/vol1/@appdata/hdsentinel/settings.json   -> ./data/settings.json
/vol1/@appdata/hdsentinel/hdsentinel.db   -> ./data/hdsentinel.db
```

停止旧应用后再复制，避免 SQLite 正在写入。不要公开 `settings.json`，里面可能包含 PushPlus Token、Webhook 地址和破坏性测试口令；它已从 Git 忽略。

## 已验证与限制

已在 fnOS 的 Docker 环境实测：

- 5 块 SATA / SAS / NVMe 盘均可被识别；
- 版本 API 返回 `1.11.5`；
- Docker healthcheck 为 `healthy`；
- `/dev/nvme0n1`、`/dev/sda`、`/dev/sdb`、`/dev/sdc`、`/dev/sdd` 均因挂载/RAID/SMR 保护被锁定写测试，只读操作仍可用；
- 测试容器使用临时 `data` 和测试端口，未影响 fnOS 版原应用。

限制：

- 仅支持 Linux x86_64 和 Docker/Compose v2。
- 需要访问宿主机块设备；不能运行在 Docker Desktop 的 macOS/Windows VM 中，也不支持 rootless Docker。
- 不支持在容器内加载/卸载宿主机文件系统，也不替代飞牛的应用中心。

## 相关文件

- [`Dockerfile`](../Dockerfile)
- [`docker-compose.yml`](../docker-compose.yml)
- [`app/server/surface.py`](../app/server/surface.py)：宿主 mountinfo 合并和磁盘占用保护
- [`README.md`](../README.md)：fnOS 安装、功能和 API 说明
