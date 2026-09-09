import { Pool } from "pg";

let pool: Pool | null = null;

export function getPool(): Pool {
  if (pool) return pool;

  const connectionString = process.env.DATABASE_URL;

  if (!connectionString) {
    throw new Error("DATABASE_URL is not configured");
  }

  const sslSetting = process.env.DB_SSL?.toLowerCase();

  const config = {
    connectionString,
    max: Number(process.env.DB_POOL_MAX ?? 10),
    idleTimeoutMillis: 30_000,
    connectionTimeoutMillis: 5_000,
    ...(sslSetting === "true"
      ? {
          ssl: {
            rejectUnauthorized:
              process.env.DB_SSL_REJECT_UNAUTHORIZED !== "false",
          },
        }
      : sslSetting === "false"
        ? { ssl: false }
        : {}),
  };

  pool = new Pool(config);

  return pool;
}

export async function checkDatabaseConnection(): Promise<boolean> {
  try {
    await getPool().query("SELECT 1");
    return true;
  } catch (error) {
    console.error("[readiness] PostgreSQL connection failed:", error);
    return false;
  }
}
