# 服务端维护

部署到 Linux，运行目录为 /opt/weimingzi-mcp。需要带 SQLite FTS5 的 Python 3.10+、systemd 和 Nginx。使用单独的虚拟环境，依赖见 requirements.txt。将 src 和 deploy 放入运行目录，工作目录下执行以下命令准备依赖和数据。

    python3 -m venv venv
    venv/bin/pip install -r requirements.txt
    venv/bin/python -B src/install.py

也可以将已核对的同版本索引置于 data/search.db，跳过构建。索引只读，不打包发布。更新前保留上一个版本，替换后重启服务。

## 公网入口

Cloudflare 代理域名 mcp.aivmz.dpdns.org，远程管理的 Cloudflare Tunnel 只将该主机名转发到 http://127.0.0.1:18964，其他主机名返回 404。仅对该域名 POST /mcp 关闭浏览器完整性检查以支持非浏览器客户端。

1. 在 /etc/weimingzi-mcp/service.env 写入 PUBLIC_ORIGIN=https://mcp.aivmz.dpdns.org 。安装 deploy/weimingzi-mcp.service 到 /etc/systemd/system。Gunicorn 只监听 127.0.0.1:18963，客户端无需授权。
2. 在 Nginx 的 http 块加载 deploy/weimingzi-limit.conf 和 deploy/location.inc 各一次。后者是独立的回环监听 server 块，不嵌入已有 HTTPS 站点。运行 nginx -t 后重载。只有本地隧道入口可提供 CF-Connecting-IP，按还原后的 IP 限流，平均每秒 4 次请求，允许额外突发 48 次，超出返回 429。
3. 将经过校验的 cloudflared 可执行文件放入 /opt/weimingzi-mcp，将 Cloudflare 的隧道连接凭据保存在仅 root 可读的 /etc/weimingzi-mcp/tunnel-token。此凭据只用于 VPS 到 Cloudflare 的连接，不能发给用户。安装 deploy/weimingzi-tunnel.service 后运行 systemctl daemon-reload 和 systemctl enable --now weimingzi-mcp weimingzi-tunnel。
4. curl http://127.0.0.1:18965/ready 可检查隧道连接。公网服务采用无状态 Streamable HTTP，POST 返回 JSON，通知返回 202，GET 返回 405。不同用户不共享检索次数。
