FROM node:24-bookworm-slim AS deps
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci

FROM node:24-bookworm-slim AS build
WORKDIR /app
COPY --from=deps /app/node_modules ./node_modules
COPY . .
ENV AWS_REGION=us-east-1
ENV NEXT_TELEMETRY_DISABLED=1
RUN npx prisma generate && npm run build && npm prune --omit=dev

FROM node:24-bookworm-slim AS runner
WORKDIR /app
ENV NODE_ENV=production
ENV NEXT_TELEMETRY_DISABLED=1
ENV HOSTNAME=0.0.0.0
ENV PORT=3000
RUN addgroup --system --gid 1001 nodejs \
  && adduser --system --uid 1001 nextjs
COPY --from=build /app/public ./public
COPY --from=build --chown=nextjs:nodejs /app/.next/standalone ./
COPY --from=build --chown=nextjs:nodejs /app/.next/static ./.next/static
# Prisma CLI lives here so migrate deploy does not replace the server's modules.
COPY --from=build --chown=nextjs:nodejs /app/node_modules /opt/prisma-cli/node_modules
COPY --from=build --chown=nextjs:nodejs /app/package.json /opt/prisma-cli/package.json
COPY --from=build --chown=nextjs:nodejs /app/prisma.config.ts /opt/prisma-cli/prisma.config.ts
COPY --from=build --chown=nextjs:nodejs /app/prisma /opt/prisma-cli/prisma
USER nextjs
EXPOSE 3000
CMD ["node", "server.js"]
