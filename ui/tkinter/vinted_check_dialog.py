import os
import queue
import threading
import tkinter as tk
from tkinter import ttk

from upload.destinations.vinted_form import FIELDS
from upload.destinations.vinted_health import HealthStatus

_FONT = "Helvetica"
_BG = "#ffffff"
_TEXT = "#222222"
_MUTED = "#666666"
_GREEN = "#148920"
_BLUE = "#133e72"
_GREY = "#555555"
_WIDTH = 520

# status -> (banner colour, symbol, heading, explanation)
_RESULTS = {
    HealthStatus.GREEN: (_GREEN, "\u2713", "Vinted is working", "Every field works. You're ready to upload."),
    HealthStatus.AMBER: ("#b36b00", "!", "Working, but Vinted has changed",
                         "You can still upload. These things are different:"),
    HealthStatus.RED: ("#b01717", "\u2715", "Vinted uploads are blocked",
                       "Something on the form is broken:"),
}


class VintedCheckDialog:
    """Runs the Vinted form check in the background and shows the result."""

    def __init__(self, parent_window, vinted_dest):
        self.parent_window = parent_window
        self.vinted_dest = vinted_dest
        self.running = False
        self.win = None

    def show(self):
        if self.running:
            if self.win:
                self.win.lift()
            return
        self._close()
        self.running = True
        self.messages = queue.Queue()

        self.win = tk.Toplevel(self.parent_window, bg=_BG)
        self.win.protocol("WM_DELETE_WINDOW", self._close)
        self.win.title("Check Vinted")
        self.win.resizable(False, False)
        self.win.iconphoto(False, tk.PhotoImage(file="images/icon.png"))
        self._show_progress()

        threading.Thread(target=self._work, daemon=True).start()
        self._poll()

    def _work(self):
        # Runs off the main thread, so it only talks to the window through the queue
        try:
            self.messages.put(("report", self.vinted_dest.check_form(notify=lambda m: self.messages.put(("note", m)))))
        except Exception as e:
            self.messages.put(("failed", str(e)))

    def _poll(self):
        while not self.messages.empty():
            kind, content = self.messages.get()
            if kind != "note":
                self.running = False
            if not self.win:
                continue
            if kind == "note":
                self.note.configure(text=content, fg="#b36b00")
            elif kind == "report":
                self._show_report(content)
            else:
                self._show_failure(content)
        if self.running:
            self.parent_window.after(200, self._poll)

    # ── Screens ───────────────────────────────────────────────────────────────

    def _show_progress(self):
        body = self._new_screen(_BLUE, "\u2026", "Checking Vinted", "This usually takes a minute or two.")
        self.progress = ttk.Progressbar(body, mode="indeterminate", length=_WIDTH - 48)
        self.progress.pack(pady=(4, 14))
        self.progress.start(12)
        self.note = self._label(body, "Filling in a made-up listing in Chrome. "
                                      "Nothing is uploaded or saved as a draft.", colour=_MUTED)

    def _show_report(self, report):
        colour, symbol, heading, explanation = _RESULTS[report.status]
        body = self._new_screen(colour, symbol, heading, explanation)
        if report.status is HealthStatus.GREEN:
            self._add_ticks(body)
        else:
            self._add_list(body, report.problems + report.changes)
        if report.repairs:
            self._add_repairs(body, report.repairs)
        self._label(body, f"Checked at {report.checked_at:%H:%M}", size=9, colour=_MUTED)

        buttons = [("Done", _GREEN if report.status is HealthStatus.GREEN else _BLUE, self._close)]
        if report.repairs:
            buttons = [("Apply fix", _GREEN, lambda: self._apply(report.repairs)), ("Not now", _GREY, self._close)]
        if report.status is HealthStatus.RED and not report.repairs:
            buttons.append(("Check again", _GREY, self.show))
        if report.folder:
            buttons.append(("Open details", _GREY, lambda: os.startfile(report.folder)))
        self._add_buttons(body, buttons)

    def _apply(self, repairs):
        """Save the new names, then check again to prove they work."""
        try:
            self.vinted_dest.apply_repairs(repairs)
        except Exception as e:
            self._show_failure(str(e), "The fix could not be saved")
            return
        self.show()

    def _show_failure(self, message, heading="The check could not run"):
        body = self._new_screen(_GREY, "!", heading, "Nothing was uploaded.")
        self._add_list(body, [message])
        self._add_buttons(body, [("Close", _BLUE, self._close), ("Try again", _GREY, self.show)])

    # ── Building blocks ───────────────────────────────────────────────────────

    def _new_screen(self, colour, symbol, heading, explanation):
        """Clear the window, draw the coloured banner and return the frame below it."""
        for child in self.win.winfo_children():
            child.destroy()
        banner = tk.Frame(self.win, bg=colour)
        banner.pack(fill="x")
        tk.Label(banner, text=symbol, font=(_FONT, 32, "bold"), bg=colour, fg="white", width=2).pack(
            side="left", padx=(16, 8), pady=16)
        words = tk.Frame(banner, bg=colour)
        words.pack(side="left", fill="x", expand=True, padx=(0, 16), pady=16)
        for text, font in ((heading, (_FONT, 17, "bold")), (explanation, (_FONT, 11))):
            tk.Label(words, text=text, font=font, bg=colour, fg="white", anchor="w", justify="left",
                     wraplength=_WIDTH - 110).pack(fill="x")
        body = tk.Frame(self.win, bg=_BG)
        body.pack(fill="both", expand=True, padx=24, pady=18)
        tk.Frame(body, bg=_BG, width=_WIDTH - 48).pack()  # keeps every screen the same width
        return body

    @staticmethod
    def _label(parent, text, size=11, colour=_TEXT):
        label = tk.Label(parent, text=text, font=(_FONT, size), bg=_BG, fg=colour, anchor="w",
                         justify="left", wraplength=_WIDTH - 48)
        label.pack(fill="x")
        return label

    @staticmethod
    def _add_ticks(parent):
        """Two columns showing each field that was checked."""
        grid = tk.Frame(parent, bg=_BG)
        grid.pack(fill="x", pady=(0, 14))
        rows = (len(FIELDS) + 1) // 2
        for i, field in enumerate(FIELDS.values()):
            cell = tk.Frame(grid, bg=_BG)
            cell.grid(row=i % rows, column=i // rows, sticky="w", pady=2)
            tk.Label(cell, text="\u2713", font=(_FONT, 12, "bold"), bg=_BG, fg=_GREEN).pack(side="left")
            tk.Label(cell, text=field.label, font=(_FONT, 11), bg=_BG, fg=_TEXT).pack(side="left", padx=(4, 0))
        grid.columnconfigure((0, 1), weight=1, uniform="fields")

    @staticmethod
    def _add_list(parent, lines):
        """A scrollable, selectable list, because a big form change can be long."""
        frame = tk.Frame(parent, bg=_BG)
        frame.pack(fill="both", expand=True, pady=(0, 14))
        text = tk.Text(frame, width=1, height=min(12, max(4, 2 * len(lines))), wrap="word", font=(_FONT, 11),
                       bg="#f5f5f5", fg=_TEXT, relief="flat", padx=10, pady=8, spacing3=4)
        scrollbar = ttk.Scrollbar(frame, command=text.yview)
        text.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        text.pack(side="left", fill="both", expand=True)
        text.tag_configure("line", lmargin2=14)
        text.insert("end", "\n".join(f"\u2022 {line}" for line in lines), "line")
        text.configure(state="disabled")

    def _add_repairs(self, parent, repairs):
        """The new names the check found, for the user to approve."""
        self._label(parent, "Fix found", size=13)
        for key, field in repairs.items():
            how = "found, but not tried" if key in ("photos", "save", "draft") else "tested and works"
            self._label(parent, f"{field.label} ({how})")
            for name, value, colour in (("Old", FIELDS[key].selector, _MUTED), ("New", field.selector, _GREEN)):
                self._label(parent, f"    {name}:  {value}", size=9, colour=colour)
        self._label(parent, "Apply fix updates the app, then runs the check again.", size=9,
                    colour=_MUTED).pack_configure(pady=(6, 8))

    @staticmethod
    def _add_buttons(parent, buttons):
        row = tk.Frame(parent, bg=_BG)
        row.pack(fill="x", pady=(14, 0))
        for text, colour, command in buttons:
            tk.Button(row, text=text, command=command, font=(_FONT, 12), bg=colour, fg="white",
                      relief="flat", padx=16, pady=4, cursor="hand2").pack(side="right", padx=(8, 0))

    def _close(self):
        if self.win:
            self.win.destroy()
            self.win = None
