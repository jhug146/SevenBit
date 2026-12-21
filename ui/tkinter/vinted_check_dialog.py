import queue
import threading
import tkinter as tk

_COLOURS = {"Green": "#148920", "Amber": "#b36b00", "Red": "#b01717"}


class VintedCheckDialog:
    """Runs the Vinted form check in the background and shows the result."""

    def __init__(self, parent_window, vinted_dest):
        self.parent_window = parent_window
        self.vinted_dest = vinted_dest
        self.running = False
        self.win = None

    def show(self):
        if self.running:
            return
        self._close()
        self.running = True
        self.messages = queue.Queue()

        self.win = tk.Toplevel(self.parent_window)
        self.win.protocol("WM_DELETE_WINDOW", self._close)
        self.win.title("Check Vinted")
        self.win.iconphoto(False, tk.PhotoImage(file="images/icon.png"))
        self.heading = tk.Label(self.win, text="Checking the Vinted form...", font=("Helvetica", 16))
        self.heading.pack(padx=15, pady=10)
        self.text = tk.Text(self.win, width=90, height=18, wrap="word")
        self.text.pack(padx=15, pady=(0, 15))
        self._write("This fills in a made-up listing in the Vinted browser window, then leaves the page.\n"
                    "It adds no photos and never presses Upload or Save draft.\n")

        threading.Thread(target=self._work, daemon=True).start()
        self._poll()

    def _work(self):
        # Runs off the main thread, so it only talks to the window through the queue
        try:
            report = self.vinted_dest.check_form(notify=lambda m: self.messages.put(("note", m)))
            self.messages.put((report.status.value, report.summary()))
        except Exception as e:
            self.messages.put(("failed", f"The check could not run: {e}"))

    def _poll(self):
        while not self.messages.empty():
            kind, message = self.messages.get()
            self._write(message + "\n")
            if kind != "note":
                self.running = False
                if self.win:
                    self.heading.configure(text="Could not check" if kind == "failed" else kind,
                                           fg=_COLOURS.get(kind, "black"))
        if self.running:
            self.parent_window.after(200, self._poll)

    def _write(self, message):
        if self.win:
            self.text.insert("end", message + "\n")
            self.text.see("end")

    def _close(self):
        if self.win:
            self.win.destroy()
            self.win = None
