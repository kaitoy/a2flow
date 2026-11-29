import path from 'path';
import type { NextConfig } from 'next';
import { BASE_CSP } from './src/lib/csp';

const nextConfig: NextConfig = {
  // Self-contained server bundle consumed by frontend/Dockerfile.
  output: 'standalone',
  outputFileTracingRoot: __dirname,
  // Next 16.3 writes AGENTS.md / CLAUDE.md into frontend/ on every dev and
  // build. This repo curates its own agent instructions (root CLAUDE.md and
  // .claude/rules/), so opt out of the generated ones.
  agentRules: false,
  // TypeScript 7 has no compiler API for `next build` to type-check through,
  // so run its `tsc` CLI instead.
  experimental: {
    useTypeScriptCli: true,
  },
  // The /api/* and /openapi.json → backend proxy lives in src/proxy.ts, so it
  // can read BACKEND_BASE_URL at container start instead of at build time.
  // BASE_CSP says why images and media are locked down. /api-doc is left out
  // because its route sends BASE_CSP plus a per-request script-src nonce, and
  // a header set here would replace the route's.
  async headers() {
    return [
      {
        source: '/:path((?!api-doc$).*)',
        headers: [{ key: 'Content-Security-Policy', value: BASE_CSP }],
      },
    ];
  },
  turbopack: {
    resolveAlias: {
      crypto: './src/lib/crypto-shim.ts',
    },
  },
};

export default nextConfig;
