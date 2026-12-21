from state.item_type import load_json_file
from .choice_dialog import ChoiceDialog


class AccountDialog(ChoiceDialog):
    def __init__(self, parent_window, accounts, on_success):
        def get_options():
            accounts.refresh_names(load_json_file("user/accounts.json"))
            return accounts.names

        super().__init__(parent_window, "Accounts", "Choose the account to upload with.", "#117f89",
                         get_options, lambda: accounts.current_key, accounts.switch_account, on_success)
