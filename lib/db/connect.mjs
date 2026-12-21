// Opens the database that DATABASE_URL points at. Plain JavaScript so the site
// (lib/db/index.ts) and scripts/migrate.mjs connect in exactly the same way.
import mysql from "mysql2";
import pg from "pg";

/** Vercel's Neon/Postgres integrations set DATABASE_URL or POSTGRES_URL. */
export const databaseUrl = () => process.env.DATABASE_URL ?? process.env.POSTGRES_URL;

/**
 * The start of the URL picks the database: postgres:// or postgresql:// is Postgres, mysql:// or mariadb:// is MySQL.
 * Errors never include the URL, because it holds the password.
 *
 * @param {string} url
 * @param {{ max: number, multipleStatements?: boolean }} options multipleStatements is for running schema files on
 *   MySQL (Postgres always allows it).
 * @returns {{ dialect: "postgres", pool: import("pg").Pool } | { dialect: "mysql", pool: import("mysql2/promise").Pool }}
 */
export function connect(url, { max, multipleStatements = false }) {
  if (/^\s*postgres(ql)?:\/\//i.test(url)) {
    // Serverless functions get a few connections each; use the pooled URL from your provider.
    const pool = new pg.Pool({ connectionString: url, max, idleTimeoutMillis: 10_000 });
    // An idle connection was dropped. The pool replaces it; without a listener, Node would treat this as a crash.
    pool.on("error", (error) => console.error("[db] Idle connection lost:", error.message));
    return { dialect: "postgres", pool };
  }
  if (/^\s*(mysql|mariadb):\/\//i.test(url)) {
    return { dialect: "mysql", pool: createMysqlPool(url, max, multipleStatements) };
  }
  throw new Error("DATABASE_URL must start with postgres:// or postgresql:// (Postgres), or mysql:// or mariadb:// (MySQL).");
}

/** @param {string} url @param {number} max @param {boolean} multipleStatements */
function createMysqlPool(url, max, multipleStatements) {
  if (!isMysqlUrl(url)) {
    throw new Error(
      "DATABASE_URL isn't a valid MySQL address. It should look like mysql://user:password@127.0.0.1:3306/database, " +
        "with special characters in the password percent-encoded (@ is %40, # is %23, / is %2F, % is %25).",
    );
  }
  const pool = mysql.createPool({
    uri: url,
    multipleStatements,
    connectionLimit: max,
    // mysql2 only closes idle connections when maxIdle is below the limit.
    maxIdle: max - 1,
    idleTimeout: 10_000,
    gracefulEnd: true,
    // Send and read dates as UTC, and get JSON columns as text from every server (MariaDB and MySQL differ otherwise).
    timezone: "Z",
    jsonStrings: true,
  });
  // Runs before the first query on each new connection. UTC matches the timezone option above, and "read committed" is
  // what Postgres uses. Hosts choose their own sql_mode, and Hostinger's silently cuts off values that are too long, so
  // set the usual strict one. If one fails, close the connection, so the query waiting behind it fails too instead of
  // running with the wrong settings.
  pool.on("connection", (connection) => {
    const closeOnError = (/** @type {Error | null} */ error) => {
      if (error) connection.destroy();
    };
    connection.query(
      "set time_zone = '+00:00', sql_mode = 'STRICT_TRANS_TABLES,NO_ENGINE_SUBSTITUTION'",
      closeOnError,
    );
    connection.query("set session transaction isolation level read committed", closeOnError);
  });
  // Better Auth needs this promise version of the pool too: it looks for the `pool` property inside it.
  return pool.promise();
}

/** Has a host and database name, and mysql2 will be able to decode every part. */
function isMysqlUrl(/** @type {string} */ url) {
  try {
    const { hostname, pathname, username, password } = new URL(url);
    decodeURIComponent(username + password);
    return Boolean(hostname && decodeURIComponent(pathname).length > 1);
  } catch {
    return false;
  }
}
