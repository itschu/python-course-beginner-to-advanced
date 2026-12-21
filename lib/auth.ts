import "server-only";

import { betterAuth } from "better-auth";
import { nextCookies } from "better-auth/next-js";

import { pool } from "@/lib/db";
import { authStatus } from "@/lib/auth-status";

function vercelOrigins(): string[] {
  return [process.env.VERCEL_URL, process.env.VERCEL_BRANCH_URL, process.env.VERCEL_PROJECT_PRODUCTION_URL]
    .filter((host): host is string => Boolean(host))
    .map((host) => `https://${host}`);
}

function baseURL(): string | undefined {
  if (process.env.BETTER_AUTH_URL) return process.env.BETTER_AUTH_URL;
  if (process.env.VERCEL_PROJECT_PRODUCTION_URL) return `https://${process.env.VERCEL_PROJECT_PRODUCTION_URL}`;
  return undefined;
}

function createAuth() {
  const status = authStatus();
  if (!status.enabled || !pool) return null;
  return betterAuth({
    database: pool,
    secret: process.env.BETTER_AUTH_SECRET,
    baseURL: baseURL(),
    trustedOrigins: vercelOrigins(),
    emailAndPassword: { enabled: true, minPasswordLength: 8, autoSignIn: true },
    socialProviders: status.github
      ? {
          github: {
            clientId: process.env.GITHUB_CLIENT_ID!,
            clientSecret: process.env.GITHUB_CLIENT_SECRET!,
          },
        }
      : undefined,
    session: { expiresIn: 60 * 60 * 24 * 30, updateAge: 60 * 60 * 24 },
    // Sign-in attempts are limited per visitor, so Better Auth must know who is who. Behind Hostinger's proxy the real
    // address is the last one in x-forwarded-for, and naming a proxy makes Better Auth read the list from that end
    // (anything a visitor adds is further left). Vercel sends a single address, which works the same either way.
    advanced: { ipAddress: { trustedProxies: ["127.0.0.1"] } },
    plugins: [nextCookies()],
  });
}

/** null when accounts aren't configured (no database or secret). */
export const auth = createAuth();

export type Session = NonNullable<Awaited<ReturnType<NonNullable<typeof auth>["api"]["getSession"]>>>;
