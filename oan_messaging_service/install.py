"""Add the delivery-tracking fields this app needs to Frappe's core **SMS Log**.

SMS Log only records that a message was sent. The app also needs a status, retry and
delivery-callback state per message, so it adds these custom fields (all prefixed ``oan_``;
rows written by Frappe's own sender leave them empty). Runs on install and on every migrate.
"""

from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

SMS_LOG = "SMS Log"

FIELDS = [
	{
		"fieldname": "oan_section",
		"fieldtype": "Section Break",
		"label": "OAN Messaging",
		"insert_after": "sent_to",
	},
	{
		"fieldname": "oan_status",
		"fieldtype": "Select",
		"label": "Status",
		"options": "\nQueued\nSent\nDelivered\nFailed\nUnknown",
		"in_list_view": 1,
		"in_standard_filter": 1,
		"search_index": 1,
		"read_only": 1,
	},
	{"fieldname": "oan_confidential", "fieldtype": "Check", "label": "Confidential", "read_only": 1},
	{"fieldname": "oan_needs_attention", "fieldtype": "Check", "label": "Needs Attention", "read_only": 1},
	{
		"fieldname": "oan_purpose",
		"fieldtype": "Select",
		"label": "Purpose",
		"options": "\ntransactional\nalert\nbroadcast\notp",
		"read_only": 1,
	},
	{"fieldname": "oan_source_reference", "fieldtype": "Data", "label": "Source Reference", "read_only": 1},
	{"fieldname": "oan_reference_doctype", "fieldtype": "Data", "label": "Reference DocType", "read_only": 1},
	{"fieldname": "oan_reference_name", "fieldtype": "Data", "label": "Reference Name", "read_only": 1},
	{"fieldname": "oan_event", "fieldtype": "Data", "label": "Event", "read_only": 1},
	{"fieldname": "oan_language", "fieldtype": "Data", "label": "Language", "read_only": 1},
	{"fieldname": "oan_column", "fieldtype": "Column Break"},
	{"fieldname": "oan_expires_at", "fieldtype": "Datetime", "label": "Expires At", "read_only": 1},
	{"fieldname": "oan_attempts", "fieldtype": "Int", "label": "Attempts", "read_only": 1},
	{
		"fieldname": "oan_next_attempt_at",
		"fieldtype": "Datetime",
		"label": "Next Attempt At",
		"search_index": 1,
		"read_only": 1,
	},
	{
		"fieldname": "oan_provider_message_id",
		"fieldtype": "Data",
		"label": "Provider Message ID",
		"search_index": 1,
		"read_only": 1,
	},
	{"fieldname": "oan_provider_status", "fieldtype": "Data", "label": "Provider Status", "read_only": 1},
	{"fieldname": "oan_push_datetime", "fieldtype": "Data", "label": "Push Datetime (EAT)", "read_only": 1},
	{"fieldname": "oan_response_ms", "fieldtype": "Int", "label": "Response Time (ms)", "read_only": 1},
	{"fieldname": "oan_failure_code", "fieldtype": "Data", "label": "Failure Code", "read_only": 1},
	{"fieldname": "oan_delivered_at", "fieldtype": "Datetime", "label": "Delivered At", "read_only": 1},
]


def setup_sms_log_fields() -> None:
	create_custom_fields({SMS_LOG: FIELDS}, update=True)
