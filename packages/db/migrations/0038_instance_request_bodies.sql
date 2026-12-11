CREATE TABLE "instance_request_bodies" (
	"id" bigint PRIMARY KEY GENERATED ALWAYS AS IDENTITY (sequence name "instance_request_bodies_id_seq" INCREMENT BY 1 MINVALUE 1 MAXVALUE 9223372036854775807 START WITH 1 CACHE 1),
	"instance_id" text NOT NULL,
	"at" timestamp with time zone NOT NULL,
	"client_ip" text NOT NULL,
	"method" text NOT NULL,
	"host" text NOT NULL,
	"path" text NOT NULL,
	"content_type" text,
	"body_bytes" bigint NOT NULL,
	"truncated" boolean NOT NULL,
	"body" text NOT NULL
);
--> statement-breakpoint
ALTER TABLE "instance_request_bodies" ADD CONSTRAINT "instance_request_bodies_instance_id_fkey" FOREIGN KEY ("instance_id") REFERENCES "public"."instance_history"("id") ON DELETE cascade ON UPDATE no action;--> statement-breakpoint
CREATE INDEX "instance_request_bodies_match_index" ON "instance_request_bodies" USING btree ("instance_id","method","client_ip","at");