import { sqliteTable, text, integer, index, uniqueIndex } from "drizzle-orm/sqlite-core";

export const devices = sqliteTable("devices", {
  id: text("id").primaryKey(),
  owner: text("owner").notNull(),
  label: text("label").notNull(),
  tokenHash: text("token_hash").notNull(),
  createdAt: integer("created_at").notNull(),
  enrollmentExpires: integer("enrollment_expires").notNull(),
  lastSeen: integer("last_seen"),
  hostname: text("hostname"),
  platform: text("platform"),
  arch: text("arch"),
  revokedAt: integer("revoked_at"),
  agentMode: text("agent_mode").notNull().default("diagnostics"),
  sessionId: text("session_id"),
  sessionExpiresAt: integer("session_expires_at"),
  sessionContinuous: integer("session_continuous").notNull().default(0),
}, t => [uniqueIndex("device_token").on(t.tokenHash), index("device_owner").on(t.owner)]);

export const jobs = sqliteTable("jobs", {
  id: text("id").primaryKey(),
  deviceId: text("device_id").notNull().references(() => devices.id),
  owner: text("owner").notNull(),
  command: text("command").notNull(),
  kind: text("kind").notNull().default("hostname"),
  privilege: text("privilege").notNull().default("user"),
  reason: text("reason").notNull().default(""),
  timeoutSeconds: integer("timeout_seconds").notNull().default(120),
  sessionId: text("session_id"),
  status: text("status").notNull(),
  createdAt: integer("created_at").notNull(),
  startedAt: integer("started_at"),
  finishedAt: integer("finished_at"),
  output: text("output"),
  exitCode: integer("exit_code"),
}, t => [index("jobs_device_status").on(t.deviceId,t.status), index("jobs_owner").on(t.owner)]);
