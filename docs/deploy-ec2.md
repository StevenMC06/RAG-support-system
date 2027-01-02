# Run on one EC2 instance

Run the Python service and PostgreSQL with Docker Compose on a single instance, for private use through an SSH tunnel. These steps have not been tested on an instance since the Next.js app was removed.

The service has no login. Do not put it behind a public reverse proxy or open its port until it has authentication.

## Instance

Use a small Ubuntu instance. Install Docker Engine with the Compose plugin, and Node.js 24 for the database migrations. Clone this repository onto the instance.

Open only SSH, from a restricted address. Do not open port 8000 or 5433 in the security group. Compose publishes the service on the instance's `127.0.0.1:8000`, and Postgres on 5433.

## Environment

Copy `.env.example` to `.env` in the repository directory and fill in real values. Do not commit it.

- `DATABASE_URL` (keep the example value; the migration command uses it)
- `AWS_REGION`
- `AWS_BUCKET_NAME`
- `AWS_ACCESS_KEY_ID`
- `AWS_SECRET_ACCESS_KEY`
- `OPENAI_API_KEY`

Compose passes the AWS and OpenAI values to the `backend` service and sets its `DATABASE_URL` itself, with host `postgres` and port 5432.

## Start

```bash
npm ci
docker compose up -d --wait postgres
npx prisma migrate deploy
docker compose up -d --build backend
```

`migrate deploy` applies the files in `prisma/migrations`. It does not create new migrations.

## Open the admin page

On your own computer:

```bash
ssh -N -L 8000:127.0.0.1:8000 ubuntu@your-instance
```

Then open <http://127.0.0.1:8000/admin>. Use the same port on both sides, because the page accepts only a local address that matches the request.

## Check

On the instance:

```bash
curl -sS http://127.0.0.1:8000/api/health
```

`{"ok":true}` means the database answered and the `vector` extension is installed. `{"ok":false}` with HTTP 503 means one of those failed. The body does not include the database error.
