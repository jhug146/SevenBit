import threading
import tkinter as tk
from datetime import date, datetime, timedelta
from tkinter import filedialog, messagebox

from .popup import BG, FONT, MUTED, TEXT, Popup, add_footer_button, add_note, add_row

_SHOWN = "%d/%m/%Y"


def parse_day(text):
    """Read a typed day such as 24/12/2026, 24/12/26 or 2026-12-24."""
    for layout in (_SHOWN, "%d/%m/%y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text.strip(), layout).date()
        except ValueError:
            pass
    raise ValueError(f"\"{text.strip()}\" isn't a date. Type it like 24/12/2026.")


def last_days(count, today):
    """The first and last day of a period of this many days, ending today."""
    return today - timedelta(days=count - 1), today


class VintedSalesDialog(Popup):
    """Asks for a date range, downloads those Vinted sales, then asks where to save them."""

    def __init__(self, parent_window, download):
        """:param download: takes the first and last day (None for all time), returns (CSV bytes, sale count)"""
        super().__init__(parent_window, "Vinted Sales", "Save your Vinted sales as a CSV file", "#0f7a80")
        self.download = download

    def build(self, body):
        self.body = body
        self._show_choices()

    def _show_choices(self):
        self._clear()
        today = date.today()
        for title, days in (("Last week", 7), ("Last month", 30)):
            start, end = last_days(days, today)
            add_row(self.body, title, f"{start:{_SHOWN}} to {end:{_SHOWN}}",
                    lambda start=start, end=end: self._start(start, end))
        add_row(self.body, "All time", "Every sale so far", lambda: self._start(None, None))

        tk.Label(self.body, text="Or choose the dates", font=(FONT, 13, "bold"), bg=BG, fg=TEXT,
                 anchor="w").pack(fill="x", pady=(14, 4))
        line = tk.Frame(self.body, bg=BG)
        line.pack(fill="x")
        self.from_box = self._add_date(line, "From", today.replace(day=1))
        self.to_box = self._add_date(line, "To", today)
        add_footer_button(self.body, "Download", self._start_typed)

    def _add_date(self, parent, label, day):
        tk.Label(parent, text=label, font=(FONT, 11), bg=BG, fg=MUTED).pack(side="left", padx=(0, 6))
        box = tk.Entry(parent, font=(FONT, 12), width=11, relief="solid", borderwidth=1)
        box.insert(0, day.strftime(_SHOWN))
        box.bind("<Return>", lambda _e: self._start_typed())
        box.pack(side="left", padx=(0, 16), ipady=3)
        return box

    def _start_typed(self):
        try:
            start, end = parse_day(self.from_box.get()), parse_day(self.to_box.get())
            if start > end:
                raise ValueError("The From date is after the To date.")
        except ValueError as e:
            messagebox.showerror("Vinted Sales", str(e), parent=self.win)
            return
        self._start(start, end)

    def _start(self, start, end):
        """Download off the main thread, so a slow website doesn't freeze the window."""
        self._clear()
        add_note(self.body, "Downloading your sales\u2026")
        win, result = self.win, []

        def work():
            try:
                result.append((self.download(start, end), None))
            except Exception as e:
                result.append((None, str(e)))

        def poll():
            if self.win is not win:
                return  # the window was closed, so the sales are no longer wanted
            if not result:
                self.parent_window.after(100, poll)
                return
            sales, error = result[0]
            if error:
                messagebox.showerror("Vinted Sales", error, parent=win)
                self._show_choices()
            else:
                self._finish(*sales, start, end)

        threading.Thread(target=work, daemon=True).start()
        self.parent_window.after(100, poll)

    def _finish(self, content, count, start, end):
        if not count:
            messagebox.showinfo("Vinted Sales", "There are no Vinted sales in those dates.", parent=self.win)
            self._show_choices()
            return
        period = f"{start}_to_{end}" if start else "all_time"
        if self._save(content, f"vinted_sales_{period}.csv"):
            self.close()
        else:
            self._show_choices()

    def _save(self, content, filename):
        """Ask where to save until it works. Returns False if the user cancels."""
        while True:
            path = filedialog.asksaveasfilename(
                parent=self.win, title="Save Vinted sales", initialfile=filename,
                defaultextension=".csv", filetypes=[("CSV files", "*.csv")],
            )
            if not path:
                return False
            try:
                with open(path, "wb") as f:
                    f.write(content)
                return True
            except OSError as e:
                messagebox.showerror(
                    "Vinted Sales", f"Couldn't save the file. If it's open in Excel, close it first.\n\n{e}",
                    parent=self.win)

    def _clear(self):
        # The first child is the spacer that fixes the window width
        for child in self.body.winfo_children()[1:]:
            child.destroy()
