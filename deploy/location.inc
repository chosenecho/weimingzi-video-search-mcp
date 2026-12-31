server {
    listen 127.0.0.1:18964;
    server_name mcp.aivmz.dpdns.org;
    access_log off;
    set_real_ip_from 127.0.0.1;
    real_ip_header CF-Connecting-IP;

    location = /mcp {
        client_max_body_size 64k;
        limit_req zone=wmz_mcp burst=48 nodelay;
        limit_req_status 429;
        proxy_pass http://127.0.0.1:18963;
        proxy_set_header Host $host;
        proxy_set_header Authorization "";
        proxy_read_timeout 30s;
    }
    location / { return 404; }
}
