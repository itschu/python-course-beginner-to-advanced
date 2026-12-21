import "server-only";

import { connect, databaseUrl } from "@/lib/db/connect.mjs";
import { mysqlDatabase } from "@/lib/db/mysql";
import { postgresDatabase } from "@/lib/db/postgres";
import type { Database } from "@/lib/db/types";

type Connection = ReturnType<typeof connect>;

declare global {
  var __pypathConnection: Connection | undefined;
}

function openConnection(): Connection | null {
  const url = databaseUrl();
  return url ? connect(url, { max: 5 }) : null;
}

/** Reused across hot reloads in development. */
const connection = globalThis.__pypathConnection ?? openConnection();
if (connection && process.env.NODE_ENV !== "production") globalThis.__pypathConnection = connection;

/** Shared connection pool, for Better Auth. Use `db` for everything else. */
export const pool = connection?.pool ?? null;

function createDatabase(): Database | null {
  if (!connection) return null;
  return connection.dialect === "mysql" ? mysqlDatabase(connection.pool) : postgresDatabase(connection.pool);
}

/** The site's queries, or null when no database is configured. */
export const db = createDatabase();
