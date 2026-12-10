# Deploy on one EC2 instance

Run the Next.js app and PostgreSQL with Docker Compose on a single instance. This does not use Terraform or Kubernetes.

## Instance

Use a small Ubuntu instance. Install Docker Engine and the Compose plugin, then clone this repository onto the instance.

Open SSH from a restricted address and HTTP (and HTTPS, once you add certificates) to the world. Do not open port 3000 or 5433 in the security group. The app is reached through the reverse proxy. Postgres is published on the host at 5433 only so a local client can reach it; that port should stay private.

## Environment

Create `.env` in the repository directory. `.env.example` lists the names. Fill in real values on the instance and do not commit them.

- `AWS_REGION`
- `AWS_BUCKET_NAME`
- `AWS_ACCESS_KEY_ID`
- `AWS_SECRET_ACCESS_KEY`
- `OPENAI_API_KEY`

Compose passes those through to the `app` service. It sets `DATABASE_URL` itself to `postgresql://rag_user:rag_password@postgres:5432/rag_support`. The host is the Compose service name, port 5432 inside the network. That is not the host address `localhost:5433` used by `npm run dev`. The user and password match `compose.yaml` and are for this private database only.

## Migrations

Start the database, apply the committed migrations from the app image, then start the app.

```bash
docker compose up -d postgres
docker compose run --rm --workdir /opt/prisma-cli app \
  node node_modules/prisma/build/index.js migrate deploy
docker compose up -d --build app
```

`migrate deploy` applies files in `prisma/migrations`. It does not create new migrations. If the migrate command cannot connect, check `docker compose ps` and wait until `postgres` is healthy, then run it again.

## Reverse proxy

Install nginx on the host and proxy to `127.0.0.1:3000`. Buffering must be off. Otherwise streamed chat tokens sit in the proxy until the whole answer is finished.

```nginx
server {
    listen 80;
    server_name _;

    location / {
        proxy_pass http://127.0.0.1:3000;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header Connection "";

        proxy_buffering off;
        proxy_cache off;
        gzip off;
        proxy_read_timeout 300s;
        add_header X-Accel-Buffering no;
    }
}
```

`POST /api/chat` with `Accept: text/event-stream` is the streaming route.

## Check

```bash
curl -sS http://127.0.0.1:3000/api/health
```

`{"ok":true}` means the app can run `SELECT 1` against Postgres. `{"ok":false}` with HTTP 503 means it cannot. The body does not include the database error.
