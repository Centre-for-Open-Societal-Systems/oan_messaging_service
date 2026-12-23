app_name = "oan_messaging_service"
app_title = "OAN Messaging Service"
app_publisher = "OpenAgriNet"
app_description = "Send SMS through the 8028 gateway: outbox, dispatch and delivery receipts"
app_email = "admin@openagrinet.org"
app_license = "MIT"

# Every caller app (A2C, Grievance, DA, Auth, ...) installs this app and calls
# oan_messaging_service.api.queue_sms(...) from its own business events.
#
# No send_sms hook is registered here on purpose. A module that still sends through
# Frappe's built-in SMS sender may opt in from its own hooks.py:
#     send_sms = "oan_messaging_service.sms_hook.send_sms"
# Explicit queue_sms calls remain the preferred integration (see README).

# SMS Log (Frappe core) carries the status of every SMS; add the tracking fields to it.
after_install = "oan_messaging_service.install.setup_sms_log_fields"
after_migrate = "oan_messaging_service.install.setup_sms_log_fields"

scheduler_events = {
	"cron": {
		# Picks up rows left Queued (dispatch="scheduler"), retries, and any background job
		# that was lost. A no-op until OAN Messaging Settings is enabled and configured.
		"* * * * *": ["oan_messaging_service.outbox.dispatch_queued"],
		# Pulls the phone-to-chat links for Telegram by phone number; a no-op until configured.
		"*/5 * * * *": ["oan_messaging_service.chat_links.sync"],
	},
	# Privacy: clear text and mask recipients of finished rows after the retention period.
	"daily": [
		"oan_messaging_service.outbox.purge_content",
		# Walks every link, so ones that were deleted at the source are dropped here too.
		"oan_messaging_service.chat_links.sync_full",
	],
}
