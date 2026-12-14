
def build_nginx_config(
    tls_port,
    backend_port,
    certificate_path,
    private_key_path,
):
    for port in (tls_port, backend_port):
        if not isinstance(port, int) or not 1 <= port <= 65535:
            raise ValueError("Ungültiger Port.")

    # Die Pfade stammen ausschließlich aus unserem kontrollierten
    # Verzeichnisbaum und dürfen keine Zeilenumbrüche enthalten.
    for path in (certificate_path, private_key_path):
        if "\n" in path or "\r" in path:
            raise ValueError("Ungültiger Zertifikatspfad.")

    return f"""
server {{
    listen {tls_port} ssl;
    server_name _;

    ssl_certificate {certificate_path};
    ssl_certificate_key {private_key_path};

    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_session_cache shared:SSL:10m;
    ssl_session_timeout 10m;

    location / {{
        proxy_pass http://127.0.0.1:{backend_port};
        proxy_http_version 1.1;

        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto https;

        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
    }}
}}
"""