import threading
import tkinter as tk
import tkinter.font
import tkinter.filedialog
import tkinter.messagebox
import requests

from PIL import Image
from PIL.ImageTk import PhotoImage

from ui.interface import BaseUI, AppActions
from .upload_display import ScrollableFrame
from .utils import display_error


def deleter_status_message(account_config):
    try:
        website_data = account_config.website_item
        response = requests.post(account_config.website_url + "/is_deleter_running/", data={
            "username": website_data["username"],
            "password": website_data["password"]
        }, timeout=10)
        if response.text == "True":
            return "Deleter Is Running"
        else:
            return "Deleter Not Running"
    except Exception as _:
        return "Deleter Not Running"


class UI(BaseUI):

    def __init__(self, upload_config, item_list):
        self.upload_config = upload_config
        self.item_list = item_list
        self.upload_type = 0
        self.window = tk.Tk()
        self.scrw, self.scrh = self.window.winfo_screenwidth(), self.window.winfo_screenheight()
        self.window.geometry(f"{int(self.scrw * 0.8)}x{int(self.scrh * 0.8)}")
        self.window.iconphoto(False, PhotoImage(file="images/icon.png"))

        self.main_frame = tk.Frame(self.window, width=self.scrw, height=self.scrh)
        self.main_frame.pack()

        self.middle_frame = tk.Frame(self.main_frame, width=self.scrw * 0.58, height=self.scrh)
        self.right_frame = tk.Frame(self.main_frame, width=self.scrw * 0.42, height=self.scrh)
        self.options_frame = tk.Frame(self.middle_frame, width=self.scrw * 0.65, height=self.scrh * 0.2)
        self.table_frame = tk.Frame(self.middle_frame, borderwidth=1, width=self.scrw * 0.65, height=self.scrh * 0.8)
        self.header_frame = tk.Frame(self.table_frame, width=self.scrw * 0.65, height=self.scrh / 400)
        self.bar_frame = tk.Frame(self.header_frame, width=self.scrw * 0.1, height=self.scrh / 400)

        self.console_font = self.make_font(10)
        self.small_font = self.make_font(12)
        self.big_font = self.make_font(16)

        frames = (
            (self.middle_frame, 0, 0),
            (self.right_frame, self.scrw * 0.58, 0),
            (self.options_frame, 0, 0),
            (self.table_frame, 0, 100),
            (self.header_frame, 0, 0),
            (self.bar_frame, 200, 0)
        )
        for frame in frames:
            frame[0].place(x=frame[1], y=frame[2])

        headers_list = (
            ("Image", 5, 0),
            ("Title", 76, 1),
            ("SKU", 19, 2),
            ("Price", 19, 3)
        )
        for headers in headers_list:
            tk.Label(self.header_frame, text=headers[0], relief="solid", borderwidth=1, width=headers[1], height=int(self.scrh / 400), bg="#e5e5e5").grid(row=0, column=headers[2])

        img = Image.open("images/refresh.png")
        img = img.resize((28,28))
        self.refresh_image = PhotoImage(img)
        self.refresh_button = tk.Button(self.table_frame, image=self.refresh_image, command=self.refresh_table)
        self.refresh_button.place(x=1025, y=0)

    def register_actions(self, actions: AppActions):
        button_details = (
            ("#133ea1", "Import",      actions.import_file,       5,   0),
            ("#133e72", "Upload",      actions.upload,            5,  50),
            ("#117f89", "Accounts",    actions.switch_account,  155,   0),
            ("#129691", "Item Type",   actions.switch_item_type, 155, 50),
            ("#123f69", "Upload Mode", actions.change_upload_mode, 305, 0),
            ("#148920", "Get Status",  actions.get_status,      305,  50),
            ("#0f7a80", "Check Vinted", actions.check_vinted,  455,   0),
            ("#133e72", "Convert SKU", actions.convert_skus,   455,  50),
        )
        for bg, text, cmd, x, y in button_details:
            tk.Button(self.options_frame, font=self.big_font, bg=bg, fg="white", width=10, padx=4, pady=3,
                      text=text, relief="ridge", command=cmd).place(x=x, y=y)

    def set_upload_attr(self, upload):
        self.upload = upload

    def show_error(self, message):
        tkinter.messagebox.showerror("Error", message)

    def show_errors(self, messages):
        if messages:
            tkinter.messagebox.showerror("Error", "\n".join(messages))

    def tick(self):
        self.window.update()

    def run(self):
        self.window.mainloop()

    def save_item(self, n, changes: dict):
        for key, value in changes.items():
            self.item_list.items[n][key] = value

    def _clear_widget(self, widget):
        for child in widget.winfo_children():
            child.destroy()

    def update_title(self, accounts):
        """Show the new title at once, then add the deleter status when the website answers.
        The check runs off the main thread so a slow website doesn't freeze the window."""
        start = f"SevenBit - {accounts.name} - {self.upload_config.name}"
        self.window.title(f"{start} - Checking deleter\u2026")
        self._title_check = getattr(self, "_title_check", 0) + 1
        check, result = self._title_check, []

        threading.Thread(target=lambda: result.append(deleter_status_message(accounts)), daemon=True).start()

        def poll():
            if check != self._title_check:
                return  # a newer update has replaced this one
            if result:
                self.window.title(f"{start} - {result[0]}")
            else:
                self.window.after(100, poll)

        self.window.after(100, poll)

    def make_font(self, size):
        return tkinter.font.Font(self.window, family="Helvetica", size=size)

    def outline_item(self, items, red):
        """
        Outlines the given items in either red or blue.
        :param items: list or integer
        :param red: boolean
        :return: None
        """
        if red:
            for frame in self.frames_list:
                frame.configure(bg="black")
            for frame in items:
                self.frames_list[frame].configure(bg="red")
        else:
            for frame in self.frames_list:
                frame.configure(bg="black")
            self.frames_list[items].configure(bg="blue")

    def view_item(self, n):
        """
        Displays editable information for item n on the right side of the screen
        :param n: integer
        :return: None
        """
        self.item_number = n
        def change_item(up, current):
            """
            Changes the item being currently viewed up or down
            :param up: boolean
            :param current: integer
            :return: None
            """
            if 0 <= current < len(self.item_list.items):
                if up:
                    if (current + 1) < len(self.item_list.items):
                        self.view_item(current+1)
                else:
                    if (current - 1) >= 0:
                        self.view_item(current-1)
            else:
                self.view_item(0)

        self.outline_item(n, False)
        try:
            self._clear_widget(self.img_frame)
        except:
            pass
        try:
            self._clear_widget(self.specifics_frame)
        except:
            pass

        self.window.bind("<Down>", lambda x: change_item(1, n))
        self.window.bind("<Up>", lambda x: change_item(0, n))

        self.til_frame = tk.Frame(self.right_frame, width=self.scrw*0.42, height=self.scrh*0.25)
        self.til_frame.place(x=0, y=0)
        self.img_frame = tk.Frame(self.right_frame, width=self.scrw*0.42, height=self.scrh*0.25)
        self.img_frame.place(x=0, y=225)
        self.specifics_frame = tk.Frame(self.right_frame, width=self.scrw*0.4, height=self.scrh*0.45)
        self.specifics_frame.place(x=0, y=475)

        def show_images():
            """
            Displays the images of the current item and allows the users to delete images and edit their order
            :return: None
            """
            for widget in self.img_frame.winfo_children():
                widget.destroy()

            image_errors = []

            def reorder(number):
                """
                Re-orders the current images by moving the selected image and the following image to the beggining of the images
                :param number: integer
                :return: None
                """
                if number < len(img_paths)-1:
                    popped1 = img_paths.pop(number)
                    popped2 = img_paths.pop(number)
                    img_paths.insert(0, popped2)
                    img_paths.insert(0, popped1)

                    self.item_list.items[n].images = ";".join(img_paths) + ";"
                    show_images()

            def delete_image(number):
                """
                Deletes the image in the specified location
                :param number: integer
                :return: None
                """
                if len(img_paths) > 4:
                    img_paths.pop(number)
                    self.item_list.items[n].images = ";".join(img_paths) + ";"
                    show_images()

            def place_image(path, row, col, count):
                """
                Places the specified image using the .grid() layout system
                :param path: string
                :param row: integer
                :param col: integer
                :param count: integer
                :return: None
                """
                if "http" in path:
                    return None
                imgr, error = self._load_photo_image(path, (110, 110))
                if error:
                    image_errors.append(error)
                    return None
                box = tk.Label(self.img_frame, image=imgr)
                box.image = imgr
                box.grid(row=row, column=col)
                box.bind("<Button 1>", lambda x=count: reorder(count))
                box.bind("<Button 3>", lambda x=count: delete_image(count))

            img_paths = self.item_list.items[n].images.split(";")
            if img_paths[-1] == "":
                img_paths.pop()

            for i, img in enumerate(img_paths):
                if i < 6:
                    place_image(img, 0, i, i)
                else:
                    place_image(img, 1, i - 6, i)

            self.show_errors(image_errors)

        def save_current():
            """
            Save the current layout of the images
            :return: None
            """
            for i, condition_box in enumerate(condition_boxes):
                self.item_list.items[n][f"Condition {i + 1}"] = condition_box.get("1.0", "end").strip().strip("\n")
            for detail in var_dict.keys():
                self.item_list.items[n][detail] = var_dict[detail].get()

            self.refresh_table(n)

        def single_item_upload():
            self.upload.upload_skus(self.item_list.items[n].sku)

        displayed_details = self.upload_config.display_order

        var_dict = {}
        titles = tuple(self.item_list.items[n].keys())

        headers = (
            ("Title", "Title:", 0, 0, 0, 20, 73),
        )
        for (list_pos, label, x1, y1, x2, y2, width) in headers:
            var_dict[list_pos] = tk.StringVar(value=self.item_list.items[n][list_pos])
            tk.Label(self.til_frame, font=self.small_font, text=label).place(x=x1, y=y1)
            tk.Entry(self.til_frame, font=self.small_font, textvariable=var_dict[list_pos], width=width).place(x=x2, y=y2)

        condition_boxes = []
        tk.Label(self.til_frame, font=self.small_font, text="Conditions:").place(x=0, y=45)
        for i, _ in enumerate(self.item_list.items[n].conditions):
            con_box = tk.Text(self.til_frame, font=self.small_font, width=73, height=2)
            con_box.insert(1.0, self.item_list.items[n][f"Condition {i + 1}"])
            con_box.place(x=0, y=65 + i * 40)
            condition_boxes.append(con_box)

        for i, label in enumerate(titles):
            if label in displayed_details:
                var_dict[label] = tk.StringVar(value=self.item_list.items[n][label])
                display_label = label[3:] if label.startswith("IS_") else label
                tk.Label(self.specifics_frame, font=self.small_font, text=display_label).grid(row=i+1, column=0)
                tk.Entry(self.specifics_frame, textvariable=var_dict[label], font=self.small_font, width=60).grid(row=i+1, column=1)

        tk.Button(self.right_frame, text="Save Changes", relief="ridge", font=self.big_font, pady=10, padx=10, command=save_current, bg="#139490", fg="white").place(x=50, y=955)
        tk.Button(self.right_frame, text="Upload Item", relief="ridge", font=self.big_font, pady=10, padx=10, command=single_item_upload, bg="#123da5", fg="white").place(x=500, y=955)
        show_images()

    def refresh_table(self, view_num=0):
        """
        Refreshs the main table of items
        :return: None
        """
        if self.item_list.items is not None:
            if isinstance(self.item_list.items, list):
                try:
                    scroll_pos = self.content_scroll.canvas.yview()[0]
                except AttributeError:
                    scroll_pos = None
                self.show_items()
                if scroll_pos is not None:
                    self.content_scroll.canvas.update_idletasks()
                    self.content_scroll.canvas.yview_moveto(scroll_pos)
                self.view_item(view_num)

    def show_items(self):
        try:
            for child in self.content_frame.winfo_children():
                child.destroy()
        except:
            pass

        self.frames_list = []
        self.scroll_height = len(self.item_list.items) * 42

        self.content_scroll = ScrollableFrame(self.table_frame, self.scroll_height, "#e5e5e5", self.scrw * 0.55)
        self.content_scroll.place(x=0, y=35)
        self.content_frame = tk.Frame(self.content_scroll.scrollable_frame, width=1000, height=2000)
        self.content_frame.place(x=0, y=0)

        image_errors = []
        for c, item in enumerate(self.item_list.items):
            item_frame = tk.Frame(self.content_frame, width=round(self.scrw * 0.9), height=round(self.scrh / 200), borderwidth=1, relief="solid")
            self.frames_list.append(item_frame)
            item_frame.grid(row=c, column=0)
            for detail in ((0, "Path", self.scrh / 150), (1, "Title", self.scrw / 25), (2, "SKU", self.scrw / 100), (3, "Price", self.scrw / 100)):
                if detail[1] != "Path":
                    tk.Label(item_frame, relief="solid", borderwidth=1, text=item[detail[1]], height=round(self.scrh / 500), width=round(detail[2])).grid(row=0, column=detail[0])
                else:
                    path = item[detail[1]].split(";")[0]
                    box, error = self.place_table_image(item_frame, path)
                    if box is not None:
                        box.grid(row=0, column=0)
                    if error:
                        image_errors.append(error)

            tk.Button(item_frame, font=self.small_font, relief="ridge", text="View", height=1, width=round(self.scrw / 100), command=lambda x=c: self.view_item(x)).grid(row=0, column=4)

        self.show_errors(image_errors)

    def get_options(self, upload_obj, start=""):
        """
        Brings up a menu with the different upload options which are:
        normal - Starts from the first item in the file
        specific - Uploads only the specified SKUs
        start_point - Starts from the specified SKU
        :param upload_obj: Upload object
        :param start: string
        :return: None
        """
        self.options_win = tk.Toplevel(self.window)
        self.options_win.geometry("350x115")
        self.options_win.title("Upload Options")
        self.options_win.iconphoto(False, PhotoImage(file="images/icon.png"))

        def normal():
            self.options_win.destroy()
            upload_obj.upload_all()

        def specific():
            self.options_win.destroy()
            upload_obj.upload_skus(self.specific_var.get())

        def start_point():
            self.options_win.destroy()
            upload_obj.upload_from(self.start_point_var.get(), self.end_point_var.get())

        tk.Button(self.options_win, width=15, bg="#146e72", fg="white", font=self.small_font, text="Normal Upload", command=normal).place(x=5, y=5)

        self.specific_var = tk.StringVar()
        self.specific_entry = tk.Entry(self.options_win, width=30, textvariable=self.specific_var)
        self.specific_entry.place(x=155, y=45)
        tk.Button(self.options_win, width=15, bg="#142e65", fg="white", font=self.small_font, text="Specific Items", command=specific).place(x=5, y=40)
        self.specific_entry.bind("<Return>", lambda x: specific())

        self.start_point_var = tk.StringVar(value=start)
        self.end_point_var = tk.StringVar(value="")

        self.start_point_entry = tk.Entry(self.options_win, width=15, textvariable=self.start_point_var)
        self.end_point_entry = tk.Entry(self.options_win, width=15, textvariable=self.end_point_var)
        self.start_point_entry.place(x=155, y=80)
        self.end_point_entry.place(x=245, y=80)

        tk.Button(self.options_win, width=15, bg="#124e71", fg="white", font=self.small_font, text="Starting Point", command=start_point).place(x=5, y=75)
        self.start_point_entry.bind("<Return>", lambda x: start_point())

    def _load_photo_image(self, path, size):
        try:
            img = Image.open(path).resize(size, Image.LANCZOS)
        except FileNotFoundError:
            return None, f"Error loading image: {path}"
        return PhotoImage(img), None

    def place_table_image(self, frame, path):
        if "http" in path:
            path = "images/blank.png"
        imgr, error = self._load_photo_image(path, (34, 30))
        if error:
            return None, error
        box = tk.Label(frame, image=imgr)
        box.image = imgr
        return box, None
