"""The shared look for small popup windows: a coloured banner, clickable rows and a footer button."""
import tkinter as tk

FONT = "Helvetica"
BG = "#ffffff"
ROW = "#f5f5f5"
ROW_HOVER = "#e8eef5"
TEXT = "#222222"
MUTED = "#666666"
GREEN = "#148920"
OFF = "#b5b5b5"
WIDTH = 380


class Popup:
    """A single popup window. Showing it again while it is open brings it to the front."""

    def __init__(self, parent_window, title, subtitle, colour):
        self.parent_window = parent_window
        self.title = title
        self.subtitle = subtitle
        self.colour = colour
        self.win = None

    def show(self):
        if self.win:
            self.win.lift()
            return
        self.win = tk.Toplevel(self.parent_window, bg=BG)
        self.win.protocol("WM_DELETE_WINDOW", self.close)
        self.win.title(self.title)
        self.win.resizable(False, False)
        self.win.iconphoto(False, tk.PhotoImage(file="images/icon.png"))

        banner = tk.Frame(self.win, bg=self.colour)
        banner.pack(fill="x")
        tk.Label(banner, text=self.title, font=(FONT, 17, "bold"), bg=self.colour, fg="white",
                 anchor="w").pack(fill="x", padx=20, pady=(16, 0))
        tk.Label(banner, text=self.subtitle, font=(FONT, 11), bg=self.colour, fg="white",
                 anchor="w").pack(fill="x", padx=20, pady=(0, 16))

        body = tk.Frame(self.win, bg=BG)
        body.pack(fill="both", expand=True, padx=20, pady=16)
        tk.Frame(body, bg=BG, width=WIDTH - 40).pack()  # fixes the window width
        self.build(body)

    def build(self, body):
        """Fill in the window below the banner."""
        raise NotImplementedError

    def close(self):
        if self.win:
            self.win.destroy()
            self.win = None


def add_row(parent, title, description, on_click):
    """A clickable row with a bold title and an optional grey line under it.
    Returns the row frame, so a caller can pack something on its right."""
    row = tk.Frame(parent, bg=ROW, cursor="hand2")
    row.pack(fill="x", pady=4)
    words = tk.Frame(row, bg=ROW)
    words.pack(side="left", fill="x", expand=True, padx=14, pady=10)
    tk.Label(words, text=title, font=(FONT, 13, "bold"), bg=ROW, fg=TEXT, anchor="w").pack(fill="x")
    if description:
        tk.Label(words, text=description, font=(FONT, 10), bg=ROW, fg=MUTED, anchor="w").pack(fill="x")

    def on_click_row(_event=None):
        on_click()

    # Bound once the caller has added its own widgets, so they react to clicks too
    row.after_idle(lambda: _bind_row(row, on_click_row))
    return row


def _bind_row(row, on_click):
    if not row.winfo_exists():
        return
    widgets = [row]
    while widgets:
        widget = widgets.pop()
        widgets.extend(widget.winfo_children())
        widget.bind("<Button-1>", on_click)
        if widget.cget("bg") == ROW:
            widget.bind("<Enter>", lambda _e: _paint(row, ROW_HOVER))
            widget.bind("<Leave>", lambda _e: _paint(row, ROW))


def _paint(row, colour):
    widgets = [row]
    while widgets:
        widget = widgets.pop()
        widgets.extend(widget.winfo_children())
        if widget.cget("bg") in (ROW, ROW_HOVER):
            widget.configure(bg=colour)


def add_tag(row, text, colour):
    """A small coloured label on the right of a row, such as ON or CURRENT."""
    tag = tk.Label(row, text=text, font=(FONT, 10, "bold"), bg=colour, fg="white", padx=8, pady=3)
    tag.pack(side="right", padx=14)
    return tag


def add_footer_button(parent, text, command, colour=GREEN):
    tk.Button(parent, text=text, command=command, font=(FONT, 12), bg=colour, fg="white",
              activebackground=colour, activeforeground="white", relief="flat", padx=16, pady=4,
              cursor="hand2").pack(anchor="e", pady=(12, 0))


def add_note(parent, text):
    tk.Label(parent, text=text, font=(FONT, 11), bg=BG, fg=MUTED, anchor="w").pack(fill="x")
