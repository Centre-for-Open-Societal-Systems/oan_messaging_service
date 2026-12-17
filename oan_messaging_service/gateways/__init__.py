"""Outbound gateways: one module per provider, each with ``send(...) -> Result`` that never raises."""

import os
import re
import ssl
import tempfile
import textwrap
from contextlib import contextmanager
from dataclasses import dataclass


@dataclass(frozen=True)
class Result:
	"""What the gateway call proved.

	``outcome``: ``sent`` (accepted by the provider), ``rejected`` (a definite refusal),
	``not_sent`` (provably never queued; ``retryable`` says whether to try again) or
	``unknown`` (it may have been queued: never resent).
	"""

	outcome: str
	status: str  # http_<code> / tg_<code>, or a short transport token
	provider_message_id: str | None = None
	failure_code: str | None = None
	retryable: bool = False
	retry_after: int | None = None  # seconds the provider asked us to wait
	pushed_at: str | None = None  # 8028: the ``pushdatetime`` sent (EAT); None when nothing was sent
	response_ms: int | None = None  # time from the request to its answer or failure


def result(outcome: str, status: str, failure: str | None = None, **kw) -> Result:
	return Result(outcome, status[:64], failure_code=failure, **kw)


_PEM = re.compile(r"-----BEGIN ([A-Z0-9 ]+)-----(.*?)-----END \1-----", re.DOTALL)


def normalize_pem(text: str) -> str:
	"""PEM blocks with their line breaks restored.

	A pasted PEM loses its newlines in a one-line field; the base64 body is wrapped again at 64
	characters. Raises ``ValueError`` when ``text`` holds no PEM block.
	"""
	blocks = []
	for label, body in _PEM.findall(text or ""):
		data = re.sub(r"\s+", "", body)
		blocks.append(
			f"-----BEGIN {label}-----\n" + "\n".join(textwrap.wrap(data, 64)) + f"\n-----END {label}-----\n"
		)
	if not blocks:
		raise ValueError("no PEM block found")
	return "".join(blocks)


@contextmanager
def tls_files(cert: str, key: str, ca: str | None = None):
	"""Write the client certificate, key and optional CA to private temp files for one request.

	Yields ``(cert_path, key_path, ca_path | None)`` and deletes the files afterwards. The pair
	is loaded once here, so a key that does not match its certificate raises ``ValueError``
	before anything is sent.
	"""
	with tempfile.TemporaryDirectory() as folder:  # mode 0700
		paths = []
		for name, pem in (("client.crt", cert), ("client.key", key), ("ca.crt", ca)):
			if not pem:
				paths.append(None)
				continue
			path = os.path.join(folder, name)
			# The path is a fixed name inside a fresh private temp folder: no user input reaches it.
			descriptor = os.open(path, os.O_WRONLY | os.O_CREAT, 0o600)
			with open(descriptor, "w") as handle:  # nosemgrep: frappe-security-file-traversal
				handle.write(normalize_pem(pem))
			paths.append(path)
		try:
			ssl.create_default_context().load_cert_chain(paths[0], paths[1])
		except (ssl.SSLError, OSError):
			raise ValueError("the client certificate and key could not be loaded together") from None
		yield tuple(paths)
