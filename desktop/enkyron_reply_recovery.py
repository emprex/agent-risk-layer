"""Local recovery for the one active reply window. Never a send queue."""
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QMessageBox

if __package__:
    from .enkyron_mail_outgoing import verified_outgoing, discard_new_outgoing
else:
    from enkyron_mail_outgoing import verified_outgoing, discard_new_outgoing


class ReplyRecovery:
    def __init__(self, window):
        self.window = window
        v = self.view = window.mail_inbox
        self.path = None
        self.timer = QTimer(v.reply_editor)
        self.timer.setSingleShot(True)
        self.timer.setInterval(3000)
        self.timer.timeout.connect(self.save)
        for signal in (v.reply_body.textChanged, v.reply_cc.textChanged,
                       v.reply_bcc.textChanged, v.reply_all_toggle.toggled):
            signal.connect(self.queue)

    def queue(self, *_):
        if self.path and self.view.reply_send.isEnabled():
            self.status("Unsaved changes")
            self.timer.start()

    def status(self, message):
        self.view.reply_from.setText(self.sender + "  ·  " + message)

    def stop(self):
        self.timer.stop()
        self.path = None

    def begin(self, context):
        self.stop()
        v = self.view
        self.sender = "From: " + str(v._mailboxes.get(context["mailbox"]) or context["mailbox"])
        self.threaded = bool(context.get("thread_id"))
        source = context.get("email_id" if self.threaded else "draft_id")
        if not source:
            return
        profile = getattr(self.window, "operator_profile_state", None) or {}
        operator = profile.get("current") or {}
        scope = [operator.get("id") or operator.get("display_name"), self.sender,
                 context["mailbox"], context.get("thread_id"), source, context["recipient"]]
        digest = hashlib.sha256(json.dumps(scope).encode()).hexdigest()
        home = Path(os.environ.get("XDG_DATA_HOME") or Path.home()/".local/share")
        path = home / "enkyron" / "reply-recovery" / (digest + ".json")
        try:
            if path.parent.is_symlink() or path.is_symlink():
                raise ValueError
            if path.exists():
                buttons = QMessageBox.StandardButton
                choice = QMessageBox.question(v.reply_editor, "Resume unsent message?",
                    "Restore the local copy for this message, including any Cc/Bcc and files?\n"
                    "Discard permanently removes the copy. Cancel leaves it untouched.",
                    buttons.Yes | buttons.Discard | buttons.Cancel, buttons.Cancel)
                if choice == buttons.Cancel:
                    v.hide_reply_editor()
                    return
                if choice == buttons.Discard:
                    self.discard_snapshot(path)
                else:
                    if path.is_symlink() or path.stat().st_size > 16 * 1024 * 1024:
                        raise ValueError
                    self.restore(json.loads(path.read_text(encoding="utf-8")))
                    self.status("Restored locally · Check recipients and files")
            self.path = path
            if v.reply_all_toggle.isChecked():
                self.queue()
        except (OSError, ValueError, TypeError, KeyError, IndexError, OverflowError, AttributeError):
            v.hide_reply_editor()
            QMessageBox.warning(v, "Cannot restore message",
                "Check the local recovery file and attachments. Nothing was sent.")

    def discard_snapshot(self, path):
        # Never remove a bound draft or a different set of staged files.
        key = None
        if self.threaded and path.stat().st_size <= 16 * 1024 * 1024:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                candidate = data["key"]
                if (re.fullmatch(r"new-[a-f0-9]{32}", candidate)
                        and data["files"] and verified_outgoing(candidate)[0] == data["files"]):
                    key = candidate
            except (OSError, ValueError, KeyError, TypeError):
                pass  # A broken snapshot can still be discarded.
        path.unlink()
        if key:
            try:
                discard_new_outgoing(key)
            except OSError:
                QMessageBox.warning(self.view, "Attachments", "Local file cleanup failed.")

    def restore(self, data):
        v = self.view
        body = v.reply_body
        if self.threaded:
            key = data["key"]
            if not re.fullmatch(r"new-[a-f0-9]{32}", key) or verified_outgoing(key)[0] != data["files"]:
                raise ValueError("Attachment recovery mismatch")
            if not isinstance(data["cc"], str) or not isinstance(data["bcc"], str) or type(data["all"]) is not bool:
                raise ValueError("Invalid recovered recipients")
        body.pictures.clear()
        body.setPlainText(data["text"])
        body.setUndoRedoEnabled(False)
        try:
            body.apply_runs(data["runs"])
            if not body.complete():
                raise ValueError
        finally:
            body.setUndoRedoEnabled(True)
        v.reply_signature.block = data["signature"]
        if self.threaded:
            self.window._m05_reply_file_key = key
            self.window._m05_outgoing_show(key, v.m05_reply_file_label)
            v.reply_cc.setText(data["cc"])
            v.reply_bcc.setText(data["bcc"])
            v.reply_all_toggle.setChecked(data["all"])
            if (data["cc"] or data["bcc"]) and v.reply_people_panel.isHidden():
                v.toggle_reply_participants()

    def has_content(self):
        v = self.view
        return bool((v.reply_body.toPlainText().strip() and not v.reply_signature.signature_only())
                    or v.reply_cc.text() or v.reply_bcc.text() or v.reply_all_toggle.isChecked()
                    or (self.threaded and v.m05_reply_file_label.review_files))

    def save(self):
        self.timer.stop()
        v = self.view
        if not self.path:
            return False
        if not v.reply_send.isEnabled():
            self.timer.start()
            return False
        try:
            if not self.has_content():
                self.path.unlink(missing_ok=True)
                v.reply_from.setText(self.sender)
                return True
            if not v.reply_body.complete():
                raise ValueError
            data = dict(text=v.reply_body.toPlainText(), runs=v.reply_body.runs(),
                        signature=v.reply_signature.block)
            if self.threaded:
                if verified_outgoing(self.window._m05_reply_file_key)[0] != v.m05_reply_file_label.review_files:
                    raise ValueError("Attachment recovery mismatch")
                data.update(key=self.window._m05_reply_file_key,
                            files=v.m05_reply_file_label.review_files,
                            cc=v.reply_cc.text(), bcc=v.reply_bcc.text(),
                            all=v.reply_all_toggle.isChecked())
            raw = json.dumps(data).encode()
            if len(raw) > 16 * 1024 * 1024:
                raise ValueError
            folder = self.path.parent
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            if folder.is_symlink():
                raise ValueError
            tmp = tempfile.NamedTemporaryFile(dir=folder, delete=False)
            try:
                with tmp:
                    tmp.write(raw)
                    tmp.flush()
                    os.fsync(tmp.fileno())
                os.replace(tmp.name, self.path)
            finally:
                Path(tmp.name).unlink(missing_ok=True)
            self.status("Saved locally · Reopen from original message")
            return True
        except (OSError, ValueError, TypeError):
            self.status("Not saved · Check files, formatting and storage")
            return False

    def forget(self):
        try:
            if self.path:
                self.path.unlink(missing_ok=True)
            self.stop()
            return True
        except OSError:
            QMessageBox.warning(self.view.reply_editor, "Local copy still present",
                                "Could not remove the recovery copy. Check storage permissions.")
            return False

    def confirm_close(self):
        if self.has_content():
            buttons = QMessageBox.StandardButton
            choice = QMessageBox.question(self.view.reply_editor, "Save unsent message?",
                "Save locally to resume from the original message? Nothing will be sent.",
                buttons.Save | buttons.Discard | buttons.Cancel, buttons.Save)
            if choice == buttons.Save:
                return self.save()
            if choice != buttons.Discard:
                return False
        if not self.forget():
            return False
        if self.threaded:
            try:
                discard_new_outgoing(self.window._m05_reply_file_key)
            except OSError:
                QMessageBox.warning(self.view, "Attachments", "Local file cleanup failed.")
        return True
