from . import popup

# destination name -> line shown under its label
_DESCRIPTIONS = {
    "UK": "List on ebay.co.uk",
    "SQL": "Upload to the Loved Jeans website",
    "Vinted": "List on Vinted",
}


class UploadModeDialog(popup.Popup):
    """Lets the user choose where items are uploaded. Changes apply straight away."""

    def __init__(self, parent_window, upload_mode, accounts):
        super().__init__(parent_window, "Upload Mode", "Choose where items are uploaded.", "#123f69")
        self.upload_mode = upload_mode
        self.accounts = accounts

    def build(self, body):
        destinations = self._destinations()
        for name, label, enabled in destinations:
            if name == self.upload_mode.REQUIRED:
                row = popup.add_row(body, label, _DESCRIPTIONS.get(name), lambda: None)
                popup.add_tag(row, "ALWAYS ON", popup.GREEN)
            else:
                self._add_switch_row(body, name, label, enabled)
        if not destinations:
            popup.add_note(body, "This account can't upload anywhere.")
        popup.add_footer_button(body, "Done", self.close)

    def _destinations(self):
        """(name, label, enabled) for every destination this account can use."""
        allowed = self.accounts.allowed_destinations
        mode = self.upload_mode
        names = [(opt, label) for opt, label in zip(mode.ebay_options, mode.ebay_labels)
                 if opt in mode.VISIBLE_EBAY_OPTIONS]
        names += [(dest.name, dest.label) for dest in mode._website_dests]
        return [(name, label, mode.is_destination_enabled(name)) for name, label in names
                if allowed is None or name in allowed]

    def _add_switch_row(self, parent, name, label, enabled):
        state = {"on": enabled}

        def toggle():
            state["on"] = not state["on"]
            self._set_enabled(name, state["on"])
            draw()

        row = popup.add_row(parent, label, _DESCRIPTIONS.get(name), toggle)
        switch = popup.add_tag(row, "", popup.OFF)
        switch.configure(width=4)

        def draw():
            switch.configure(text="ON" if state["on"] else "OFF", bg=popup.GREEN if state["on"] else popup.OFF)

        draw()

    def _set_enabled(self, name, enabled):
        mode = self.upload_mode
        if name in mode.ebay_options:
            mode.upload_state[mode.ebay_options.index(name)] = int(enabled)
        else:
            mode._website_state[name] = enabled
