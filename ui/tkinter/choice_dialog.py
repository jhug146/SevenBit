from . import popup
from .utils import display_error


class ChoiceDialog(popup.Popup):
    """Lists the options as rows; clicking one chooses it and closes the window.

    get_options returns the names to show, get_current the one in use,
    and choose(name) switches to it, returning False if that failed."""

    def __init__(self, parent_window, title, subtitle, colour, get_options, get_current, choose, on_success):
        super().__init__(parent_window, title, subtitle, colour)
        self.get_options = get_options
        self.get_current = get_current
        self.choose = choose
        self.on_success = on_success

    def build(self, body):
        try:
            options = self.get_options()
        except Exception as e:
            options = []
            popup.add_note(body, f"Couldn't read the list: {e}")
        current = self.get_current()
        for name in options:
            row = popup.add_row(body, name, None, lambda name=name: self._pick(name))
            if name == current:
                popup.add_tag(row, "\u2713 CURRENT", popup.GREEN)
        popup.add_footer_button(body, "Cancel", self.close, colour="#555555")

    def _pick(self, name):
        self.close()
        if name == self.get_current():
            return
        try:
            ok = self.choose(name)
        except Exception as e:
            display_error(f"Couldn't switch to {name}:\n{e}")
            return
        if ok is False:
            display_error(f"Couldn't switch to {name}")
            return
        self.on_success()
