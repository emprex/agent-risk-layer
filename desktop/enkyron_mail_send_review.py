"""Advisory pre-send checks. Never send or mutate a draft."""
import re

_ATTACHMENT = re.compile(r"\b(?:attached|attachment|enclosed|pi[eè]ce[s]? jointe[s]?|ci-joint[e]?[s]?)\b", re.I)

def review_warnings(body, groups, attachment_count):
    warnings = []
    if not attachment_count and _ATTACHMENT.search(body):
        warnings.append("The message mentions an attachment, but no file is attached.")
    visible = list(groups.get("to_recipients") or []) + list(groups.get("cc_recipients") or [])
    if len(visible) >= 10:
        warnings.append("Ten or more recipients are visible to each other. Review To, CC and BCC.")
    return warnings

def quick_followup_supported(styles, cc, bcc, files):
    """The legacy follow-up payload contains only one recipient and plain text."""
    return not (styles or cc.strip() or bcc.strip() or files)

def reviewed_recipient_warnings(payload):
    """Use provider-reviewed recipients, including expanded Reply All lists."""
    return review_warnings("", {"to_recipients": payload.get("to", []),
                                "cc_recipients": payload.get("cc", [])}, 0)
