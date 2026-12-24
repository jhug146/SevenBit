"""Buttons that show a date and open a small calendar to change it."""
import calendar
import tkinter as tk
from datetime import date

from .popup import BG, FONT, MUTED, OFF, ROW, ROW_HOVER, TEXT

_SELECTED = "#0f7a80"


def step_month(year, month, step):
    """The year and month a number of months before or after this one."""
    months = year * 12 + month - 1 + step
    return months // 12, months % 12 + 1


class DatePickers(tk.Frame):
    """A row of dates sharing one calendar, which opens underneath. Days after today can't be chosen."""

    def __init__(self, parent, days):
        """:param days: label -> the date it starts on"""
        super().__init__(parent, bg=BG)
        self.days = dict(days)
        self.buttons = {}
        self.open_label = None

        line = tk.Frame(self, bg=BG)
        line.pack(fill="x")
        for label in self.days:
            tk.Label(line, text=label, font=(FONT, 11), bg=BG, fg=MUTED).pack(side="left", padx=(0, 6))
            button = tk.Button(line, font=(FONT, 12), bg=ROW, fg=TEXT, relief="solid", borderwidth=1, padx=8,
                               cursor="hand2", command=lambda label=label: self.toggle(label))
            button.pack(side="left", padx=(0, 16))
            self.buttons[label] = button
        self.calendar = tk.Frame(self, bg=BG)
        self._refresh_buttons()

    def toggle(self, label):
        """Open the calendar for this date, or close it if it is already open."""
        if self.open_label == label:
            self._close()
            return
        self.open_label = label
        self.year, self.month = self.days[label].year, self.days[label].month
        self._draw()
        self.calendar.pack(pady=(10, 0))
        self._refresh_buttons()

    def choose(self, day):
        self.days[self.open_label] = day
        self._close()

    def _close(self):
        self.open_label = None
        self.calendar.pack_forget()
        self._refresh_buttons()

    def _refresh_buttons(self):
        for label, button in self.buttons.items():
            button.configure(text=f"{self.days[label]:%d/%m/%Y} \u25be",
                             bg=ROW_HOVER if label == self.open_label else ROW)

    def _move(self, step):
        self.year, self.month = step_month(self.year, self.month, step)
        self._draw()

    def _draw(self):
        for child in self.calendar.winfo_children():
            child.destroy()
        today = date.today()
        self._cell("\u25c0", 0, 0, lambda: self._move(-1))
        tk.Label(self.calendar, text=f"{calendar.month_name[self.month]} {self.year}", font=(FONT, 12, "bold"),
                 bg=BG, fg=TEXT).grid(row=0, column=1, columnspan=5)
        is_latest = (self.year, self.month) >= (today.year, today.month)
        self._cell("\u25b6", 0, 6, None if is_latest else lambda: self._move(1))

        for column, name in enumerate(calendar.day_abbr):
            tk.Label(self.calendar, text=name, font=(FONT, 9), bg=BG, fg=MUTED).grid(row=1, column=column)
        for row, week in enumerate(calendar.Calendar().monthdayscalendar(self.year, self.month), start=2):
            for column, number in enumerate(week):
                if number:
                    day = date(self.year, self.month, number)
                    self._cell(number, row, column, None if day > today else lambda day=day: self.choose(day),
                               selected=day == self.days[self.open_label])

    def _cell(self, text, row, column, command, selected=False):
        """One small button. It is greyed out if there is no command."""
        tk.Button(self.calendar, text=text, font=(FONT, 11), width=3, relief="flat", borderwidth=0, pady=3,
                  bg=_SELECTED if selected else BG, fg="white" if selected else TEXT, disabledforeground=OFF,
                  activebackground=ROW_HOVER, command=command or "", state="normal" if command else "disabled",
                  cursor="hand2" if command else "").grid(row=row, column=column, padx=1, pady=1)
