import tkinter as tk

from upload.upload import parse_delay
from . import popup

_BLUE = "#133e72"
_RED = "#b01717"
_BORDER = "#c4c4c4"
_DELAY_HINT = "Leave blank for no delay"


class UploadOptionsDialog(popup.Popup):
    """Asks how long to wait between items and which items to upload, then starts the upload."""

    def __init__(self, parent_window):
        super().__init__(parent_window, "Upload", "Choose which items to upload.", _BLUE)
        self.last_delay = ""  # kept so the next upload starts with the same delay

    def open(self, upload, start=""):
        """start: SKU to suggest as the starting point."""
        self.close()
        self.upload = upload
        self.start = start
        self.show()

    def build(self, body):
        card = self._add_card(body)
        words = tk.Frame(card, bg=popup.ROW)
        words.pack(side="left", fill="x", expand=True)
        self._add_title(words, "Delay between items")
        self.delay_note = tk.Label(words, text=_DELAY_HINT, font=(popup.FONT, 10), bg=popup.ROW, fg=popup.MUTED,
                                   anchor="w", justify="left", wraplength=175)
        self.delay_note.pack(fill="x")
        tk.Label(card, text="minutes", font=(popup.FONT, 11), bg=popup.ROW, fg=popup.TEXT).pack(side="right")
        self.delay_var = tk.StringVar(self.win, value=self.last_delay)
        self.delay_entry = self._add_entry(card, self.delay_var, width=6, justify="center")
        self.delay_entry.pack(side="right", padx=8, ipady=4)
        self.delay_var.trace_add("write", lambda *_: self._show_delay_note(_DELAY_HINT))

        card = self._add_card(body)
        self._add_button(card, self.upload_all)
        self._add_title(card, "All items")

        card = self._add_card(body)
        self._add_title(card, "Specific SKUs")
        self.skus_var = tk.StringVar(self.win)
        self._add_button(card, self.upload_specific)
        self._add_entry(card, self.skus_var, self.upload_specific).pack(side="left", fill="x", expand=True, ipady=4)

        card = self._add_card(body)
        self._add_title(card, "From one SKU to another")
        self.start_var = tk.StringVar(self.win, value=self.start)
        self.end_var = tk.StringVar(self.win)
        self._add_button(card, self.upload_range)
        self._add_entry(card, self.start_var, self.upload_range, width=10).pack(
            side="left", fill="x", expand=True, ipady=4)
        tk.Label(card, text="to", font=(popup.FONT, 11), bg=popup.ROW, fg=popup.MUTED).pack(side="left", padx=6)
        self._add_entry(card, self.end_var, self.upload_range, width=10).pack(
            side="left", fill="x", expand=True, ipady=4)
        popup.add_note(body, "Leave the second SKU blank to go to the end.")

    # ── Starting the upload ───────────────────────────────────────────────────

    def upload_all(self):
        self._begin(self.upload.upload_all)

    def upload_specific(self):
        self._begin(self.upload.upload_skus, self.skus_var.get())

    def upload_range(self):
        self._begin(self.upload.upload_from, self.start_var.get(), self.end_var.get())

    def _begin(self, start_upload, *args):
        """Start an upload, unless the delay is wrong: then say why and leave the window open."""
        raw = self.delay_var.get()
        try:
            delay = parse_delay(raw)
        except ValueError as e:
            self._show_delay_note(str(e), wrong=True)
            self.delay_entry.focus_set()
            self.delay_entry.selection_range(0, "end")
            return
        self.last_delay = raw.strip()
        self.close()
        start_upload(*args, delay_minutes=delay)

    def _show_delay_note(self, text, wrong=False):
        self.delay_note.configure(text=text, fg=_RED if wrong else popup.MUTED)
        self.delay_entry.configure(highlightbackground=_RED if wrong else _BORDER,
                                   highlightcolor=_RED if wrong else _BLUE)

    # ── Building blocks ───────────────────────────────────────────────────────

    @staticmethod
    def _add_card(parent):
        card = tk.Frame(parent, bg=popup.ROW, padx=14, pady=10)
        card.pack(fill="x", pady=4)
        return card

    @staticmethod
    def _add_title(parent, text):
        tk.Label(parent, text=text, font=(popup.FONT, 13, "bold"), bg=popup.ROW, fg=popup.TEXT,
                 anchor="w").pack(fill="x", pady=(0, 4))

    @staticmethod
    def _add_entry(parent, variable, on_enter=None, **options):
        entry = tk.Entry(parent, textvariable=variable, font=(popup.FONT, 12), relief="flat", highlightthickness=1,
                         highlightbackground=_BORDER, highlightcolor=_BLUE, **options)
        if on_enter:
            entry.bind("<Return>", lambda _event: on_enter())
        return entry

    @staticmethod
    def _add_button(parent, command):
        tk.Button(parent, text="Upload", command=command, font=(popup.FONT, 11), bg=popup.GREEN, fg="white",
                  activebackground=popup.GREEN, activeforeground="white", relief="flat", padx=12, pady=2,
                  cursor="hand2").pack(side="right", padx=(10, 0))
