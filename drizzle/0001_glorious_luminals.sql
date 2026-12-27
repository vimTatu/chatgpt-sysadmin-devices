ALTER TABLE `devices` ADD `agent_mode` text DEFAULT 'diagnostics' NOT NULL;--> statement-breakpoint
ALTER TABLE `devices` ADD `session_id` text;--> statement-breakpoint
ALTER TABLE `devices` ADD `session_expires_at` integer;--> statement-breakpoint
ALTER TABLE `jobs` ADD `kind` text DEFAULT 'hostname' NOT NULL;--> statement-breakpoint
ALTER TABLE `jobs` ADD `privilege` text DEFAULT 'user' NOT NULL;--> statement-breakpoint
ALTER TABLE `jobs` ADD `reason` text DEFAULT '' NOT NULL;--> statement-breakpoint
ALTER TABLE `jobs` ADD `timeout_seconds` integer DEFAULT 120 NOT NULL;--> statement-breakpoint
ALTER TABLE `jobs` ADD `session_id` text;