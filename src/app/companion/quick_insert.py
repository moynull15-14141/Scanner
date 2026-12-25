"""Quick Insert floating panel (tkinter; Windows runtime unverified).
Global shortcut default: Ctrl+Shift+Space (configurable)."""
SHORTCUT = "ctrl+shift+space"


def show_panel(profiles, on_select):
    import tkinter as tk
    root = tk.Tk()
    root.title("SCANER Quick Insert")
    root.attributes("-topmost", True)
    search = tk.Entry(root)
    search.pack(fill="x")
    listing = tk.Listbox(root)
    listing.pack(fill="both", expand=True)
    for profile in profiles:
        listing.insert("end", profile)
    listing.bind("<Double-Button-1>",
                 lambda _e: on_select(listing.get(listing.curselection())))
    root.mainloop()
