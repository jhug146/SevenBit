import tkinter as tk

from upload.destinations.sku_codec import convert_lines, sku_to_code, code_to_sku

_FONT = "Helvetica"
_BG = "#ffffff"
_MUTED = "#666666"
_RED = "#b01717"
_BLUE = "#133e72"
_GREY = "#555555"
_HINT = "Type or paste into either box, one per line."


class SkuConverterDialog:
    """Two linked boxes: typing SKUs fills in the Vinted codes, and the other way round."""

    def __init__(self, parent_window):
        self.parent_window = parent_window
        self.win = None

    def show(self):
        if self.win and self.win.winfo_exists():
            self.win.lift()
            self.sku_box.focus_set()
            return

        self.win = tk.Toplevel(self.parent_window, bg=_BG, padx=20, pady=16)
        self.win.title("SKU Converter")
        self.win.resizable(False, False)
        self.win.iconphoto(False, tk.PhotoImage(file="images/icon.png"))

        self.last_text = {}
        self.sku_box = self._add_box("SKUs", 0)
        self.code_box = self._add_box("Vinted codes", 1)
        self._link(self.sku_box, self.code_box, sku_to_code)
        self._link(self.code_box, self.sku_box, code_to_sku)

        self.note = tk.Label(self.win, text=_HINT, font=(_FONT, 10), bg=_BG, fg=_MUTED, anchor="w")
        self.note.grid(row=3, column=0, sticky="w", padx=6, pady=(12, 0))
        self._button("Clear", _GREY, self._clear).grid(row=3, column=1, sticky="e", padx=6, pady=(12, 0))
        self.sku_box.focus_set()

    def _add_box(self, heading, column):
        tk.Label(self.win, text=heading, font=(_FONT, 13, "bold"), bg=_BG).grid(row=0, column=column)
        box = tk.Text(self.win, width=24, height=12, font=("Consolas", 13), relief="solid", borderwidth=1,
                      padx=8, pady=6, undo=True)
        box.grid(row=1, column=column, padx=6, pady=6)
        self._button("Copy", _BLUE, lambda: self._copy(box)).grid(row=2, column=column)
        self.last_text[box] = ""
        return box

    def _button(self, text, colour, command):
        return tk.Button(self.win, text=text, command=command, font=(_FONT, 12), bg=colour, fg="white",
                         relief="flat", padx=16, pady=4, cursor="hand2")

    def _link(self, source, target, convert):
        def on_change(_event):
            if not source.edit_modified():
                return
            source.edit_modified(False)
            text = source.get("1.0", "end-1c")
            if text == self.last_text[source]:
                return  # this change came from the other box, not the user
            self.last_text[source] = text
            result, failed = convert_lines(text, convert)
            self._set_text(target, result)
            if failed:
                self.note.configure(text=f"Not recognised: {failed} (shown as ?)", fg=_RED)
            else:
                self.note.configure(text=_HINT, fg=_MUTED)

        # <<Modified>> also catches pasting and cutting with the mouse, which key events miss
        source.bind("<<Modified>>", on_change)

    def _set_text(self, box, text):
        self.last_text[box] = text
        box.delete("1.0", "end")
        box.insert("1.0", text)

    def _copy(self, box):
        self.win.clipboard_clear()
        self.win.clipboard_append(box.get("1.0", "end-1c").strip("\n"))

    def _clear(self):
        self._set_text(self.sku_box, "")
        self._set_text(self.code_box, "")
        self.note.configure(text=_HINT, fg=_MUTED)
        self.sku_box.focus_set()
