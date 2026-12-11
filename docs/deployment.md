# Deploying AgriVibe to a server

Enough to redeploy from scratch: one virtual server running the repository's `compose.yaml` on live data,
behind nginx with HTTPS. Only the frontend is reachable from the internet.

Live at **https://agrivibe.markui.lk**.

## 1. The server

An OVH VPS (AWS EC2 or any equivalent virtual server works the same way). It is shared with another
site that nginx already serves, so AgriVibe is built to stay out of its way (see the table in section 4).

| Setting | Value | Why |
|---|---|---|
| Image | Ubuntu Server 24.04 LTS or later (this one runs 26.04) | |
| Size | 4 vCPU, 8 GB, 75 GB disk (minimum: 2 vCPU, 4 GB, 20 GB) | Building three Python images needs more than 1 GB of memory |
| Login | SSH key only (password login is off) | |
| Firewall (ufw), inbound | TCP **80** and **443** for nginx; TCP **22** | The frontend is reached only through nginx. The frontend container listens on `127.0.0.1` only, and the backend (8000) and FieldSat (8001) are not published at all |

**SSH.** The brief asks for SSH open to your own IP only. This server is shared with another production
service that is also deployed over SSH, and my home IP is not fixed, so port 22 stays open but accepts
keys only, and fail2ban bans repeated failures. On a dedicated EC2 instance, allow port 22 from your IP
only in the security group instead.

## 2. Docker

Ubuntu's own packages, so nothing outside the Ubuntu archive is installed. `NEEDRESTART_MODE=l` stops
the installer restarting the other services on a shared host:

```bash
ssh ubuntu@<server-ip>
sudo apt-get update
sudo DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=l apt-get install -y docker.io docker-compose-v2
sudo usermod -aG docker ubuntu         # log in again so the group applies
docker compose version
```

## 3. Code and secrets

```bash
git clone https://github.com/Fabien-data/agrivibes.git
cd agrivibes
```

Secrets live in a `.env` file on the server, never in the repository or an image. Copy it from your
machine (run this locally, from the repository folder):

```bash
scp .env ubuntu@<server-ip>:~/agrivibes/.env
```

then on the server: `chmod 600 .env`. It needs `OPENAI_API_KEY`, `PINECONE_API_KEY`,
`COPERNICUS_CLIENT_ID`, `COPERNICUS_CLIENT_SECRET`, `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` and
`MODERATION=true`, plus two values that differ from a local `.env`:

| Variable | On the server | Why |
|---|---|---|
| `FRONTEND_PORT` | `127.0.0.1:7860` | Publishes the frontend on the loopback interface only, for nginx. Docker-published ports bypass ufw, so `7860` alone would be public |
| `LANGFUSE_ENVIRONMENT` | `production` | Compose reads `.env` to fill `${LANGFUSE_ENVIRONMENT}`, so a `development` value copied from your machine would beat the `production` default |

## 4. Start

```bash
docker compose up -d --build
docker compose ps                      # all three "healthy"; fieldsat starts first, the frontend last
```

Production settings, all in the repository or the server's `.env`:

| Requirement | Where |
|---|---|
| No auto-reload | The backend image runs `uvicorn ... --workers 1`, not `fastapi dev` |
| `LANGFUSE_ENVIRONMENT=production` | `compose.yaml`, backend `environment`, and the server's `.env` |
| Timeouts of at least 180 s | nginx `proxy_read_timeout 300s`; `AGRIVIBE_TIMEOUT=180` for the frontend's call to the backend, so the frontend gives up first, with a message |
| Live FieldSat data | The FieldSat image runs `fieldsat.asgi:app`, the live server, with the Copernicus keys from `.env` |
| One backend worker | Conversations and saved fields are in memory (see `docs/extension.md`) |
| Shared host stays safe | `compose.yaml` caps memory (FieldSat 1 GB, backend 1.5 GB, frontend 512 MB: a runaway service is killed and restarted, not the other site) and rotates logs (3 × 10 MB per service). The containers cannot reach services that listen on the host's `127.0.0.1` |

## 5. HTTPS

1. **DNS:** an `A` record `agrivibe.markui.lk → <server-ip>` at the domain's registrar.
2. **nginx site** in `/etc/nginx/sites-available/agrivibe`, linked from `sites-enabled`. Its exact
   `server_name` wins over any wildcard site on the same server, so it only answers this name:

   ```nginx
   server {
       listen 80;
       listen [::]:80;
       server_name agrivibe.markui.lk;
       return 301 https://$host$request_uri;
   }

   server {
       listen 443 ssl;
       listen [::]:443 ssl;
       http2 on;
       server_name agrivibe.markui.lk;
       ssl_certificate /etc/letsencrypt/live/markui.lk/fullchain.pem;      # wildcard *.markui.lk
       ssl_certificate_key /etc/letsencrypt/live/markui.lk/privkey.pem;
       ssl_protocols TLSv1.2 TLSv1.3;

       location / {
           proxy_pass http://127.0.0.1:7860;
           proxy_http_version 1.1;
           proxy_set_header Host $host;
           proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
           proxy_set_header X-Forwarded-Proto $scheme;
           proxy_set_header Upgrade $http_upgrade;
           proxy_set_header Connection $http_connection;
           proxy_buffering off;            # Gradio streams its queue events
           proxy_read_timeout 300s;
           proxy_send_timeout 300s;
       }
   }
   ```

   Without a wildcard certificate, get one for the name with `sudo certbot --nginx -d <name>`.
3. `sudo nginx -t && sudo systemctl reload nginx`. The reload is graceful: other sites keep their
   connections.

## 6. Documents

FieldOracle searches the Pinecone index named by `PINECONE_INDEX` (default `fieldoracle`). Upload the
three sample PDFs once per index. The backend is not published, so send them from a throwaway container
on the Compose network:

```bash
for pair in paddy_cultivation_guide.pdf:cultivation_guide \
            fertiliser_subsidy_circular_2026.pdf:policy \
            minneriya_field_records_2026.pdf:farm_record; do
  docker run --rm --network agrivibes_default -v "$PWD/backend/samples:/samples:ro" curlimages/curl \
    -sS -F "file=@/samples/${pair%%:*}" -F "category=${pair##*:}" http://backend:8000/documents
  echo
done
```

Re-uploading the same PDF does not duplicate it: chunk ids come from the file. Never upload
`backend/corpus_attack/`: it holds the poisoned PDF for the Safety Net tests.

## 7. Check

- Open https://agrivibe.markui.lk and ask "Is my Minneriya paddy field stressed?".
- In Langfuse, the trace appears under environment `production`.
- From your machine, `curl -m 5 http://<server-ip>:8000/health` and `curl -m 5 http://<server-ip>:7860`
  must both **fail**: only nginx is public.
- `docker compose logs backend | grep -E "[0-9]{9}[VvXx]"` finds nothing after a message with a NIC.

## 8. Update, observe, recover

```bash
git pull && docker compose up -d --build        # deploy a new version of main
docker compose logs -f backend                  # follow the backend's log
docker stats --no-stream                        # memory use against each cap
docker compose stop fieldsat                    # failure scenario: answers say satellite/weather data is missing
docker compose start fieldsat
```

The backend loads FieldSat's tools at startup and refuses to start without it, so after a FieldSat
outage that lasted through a backend restart, run `docker compose restart backend` once FieldSat is
healthy. `restart: unless-stopped` brings every service back after a reboot.

## 9. Cost control and teardown

- **OpenAI:** a monthly budget on the project the key belongs to (Settings → Limits).
- **Server:** the VPS has a fixed monthly price, so there is no usage bill to alert on. On EC2, add a
  monthly cost budget with an e-mail alert (Billing → Budgets), for example USD 10.
- **After the viva:** `docker compose down --rmi all`, remove `/etc/nginx/sites-enabled/agrivibe` and
  reload nginx, delete the `agrivibe` DNS record, and rotate the API keys that were on the server.
