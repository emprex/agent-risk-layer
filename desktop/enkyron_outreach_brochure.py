"""Operator-approved local brochure for commercial drafts; no sending authority."""
import hashlib
import stat
from pathlib import Path

BROCHURE_FILENAME = "AgentRiskLayer_AI_Agent_Security_Brochure.pdf"
MAX_BYTES = 10 * 1024 * 1024


def brochure_digest(path):
    file = Path(path)
    info = file.lstat()
    if (file.name != BROCHURE_FILENAME or file.is_symlink()
            or not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= MAX_BYTES):
        raise ValueError("Select the approved AgentRiskLayer brochure PDF (max 10 MB).")
    with file.open("rb") as stream:
        content = stream.read(MAX_BYTES + 1)
    if len(content) != info.st_size or not content.startswith(b"%PDF-"):
        raise ValueError("Brochure is not a stable PDF file.")
    return hashlib.sha256(content).hexdigest()


def attach_brochure(key, path, expected_sha, list_files, add_files, remove_file):
    """Verify both the approved source and the existing attachment store's copy."""
    if brochure_digest(path) != expected_sha:
        raise ValueError("Approved brochure changed; select and approve it again.")
    before = list_files(key)
    if any(item.get("filename") == BROCHURE_FILENAME for item in before):
        raise ValueError("A brochure is already attached; review the existing file.")
    after = add_files(key, [str(path)])
    if (len(after) != len(before) + 1 or after[-1].get("filename") != BROCHURE_FILENAME
            or after[-1].get("sha256") != expected_sha):
        if len(after) == len(before) + 1:
            remove_file(key, len(before))
        raise ValueError("Brochure attachment did not match the approved file.")
    return after[-1]
