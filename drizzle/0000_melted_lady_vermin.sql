CREATE TABLE `devices` (
	`id` text PRIMARY KEY NOT NULL,
	`owner` text NOT NULL,
	`label` text NOT NULL,
	`token_hash` text NOT NULL,
	`created_at` integer NOT NULL,
	`enrollment_expires` integer NOT NULL,
	`last_seen` integer,
	`hostname` text,
	`platform` text,
	`arch` text,
	`revoked_at` integer
);
--> statement-breakpoint
CREATE UNIQUE INDEX `device_token` ON `devices` (`token_hash`);--> statement-breakpoint
CREATE INDEX `device_owner` ON `devices` (`owner`);--> statement-breakpoint
CREATE TABLE `jobs` (
	`id` text PRIMARY KEY NOT NULL,
	`device_id` text NOT NULL,
	`owner` text NOT NULL,
	`command` text NOT NULL,
	`status` text NOT NULL,
	`created_at` integer NOT NULL,
	`started_at` integer,
	`finished_at` integer,
	`output` text,
	`exit_code` integer,
	FOREIGN KEY (`device_id`) REFERENCES `devices`(`id`) ON UPDATE no action ON DELETE no action
);
--> statement-breakpoint
CREATE INDEX `jobs_device_status` ON `jobs` (`device_id`,`status`);--> statement-breakpoint
CREATE INDEX `jobs_owner` ON `jobs` (`owner`);