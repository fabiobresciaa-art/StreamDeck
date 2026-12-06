"""
QR window for Phone Deck: shows the link for your phone as a big QR code.
Opened with:  py deck.py --qr   (or double-click "Show QR.pyw")
"""
import urllib.request

from qr import QR

BG, PANEL, INK, MUTED, CYAN, GREEN, RED = "#04060b", "#0b1220", "#e8fbff", "#8fa6b8", "#00e5ff", "#3dffa0", "#ff3d6e"


def deck_running(port):
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{port}/mode", timeout=1).read(64)
        return True
    except Exception:
        return False


def show(get_addresses, port, token, start_deck, stop_deck=None, mode="wifi"):
    """get_addresses(): [(ip, adapter_name), ...] best first (re-checked while the window is open)."""
    import tkinter as tk

    root = tk.Tk()
    root.title(f"Phone Deck - {'USB' if mode == 'usb' else 'Wi-Fi'}")
    root.configure(bg=BG)
    root.resizable(False, False)
    try:
        root.attributes("-topmost", True)
        root.after(1500, lambda: root.attributes("-topmost", False))
    except tk.TclError:
        pass

    state = {"addrs": [], "urls": []}
    choice = tk.IntVar(value=0)

    tk.Label(root, text="Scan with your iPhone camera", bg=BG, fg=INK,
             font=("Segoe UI", 16, "bold")).pack(padx=24, pady=(20, 2))
    tk.Label(root, text=("USB mode - iPhone on the cable with Personal Hotspot on" if mode == "usb"
                         else "Wi-Fi mode - phone and computer on the same Wi-Fi"),
             bg=BG, fg=CYAN, font=("Segoe UI", 10, "bold")).pack(padx=24)
    tk.Label(root, text="Only needed the first time, or if the address below changes.",
             bg=BG, fg=MUTED, font=("Segoe UI", 10)).pack(padx=24)

    size = 320
    canvas = tk.Canvas(root, width=size, height=size, bg="white", highlightthickness=3,
                       highlightbackground=CYAN)
    canvas.pack(padx=24, pady=16)

    link = tk.Label(root, text="", bg=BG, fg=CYAN, font=("Consolas", 10), wraplength=360, justify="left")
    link.pack(padx=24)
    box = tk.Frame(root, bg=PANEL, padx=12, pady=8)

    def draw(*_):
        canvas.delete("all")
        if not state["urls"]:
            canvas.create_rectangle(0, 0, size + 10, size + 10, fill=PANEL, outline="")
            canvas.create_text(size // 2, size // 2, fill=INK, width=size - 40, font=("Segoe UI", 11),
                               text="Waiting for the iPhone on USB…\n\n1. Plug in the cable\n"
                                    "2. iPhone: Settings → Personal Hotspot →\n    Allow Others to Join\n"
                                    "3. Tap Trust if asked\n\nThis updates by itself.")
            link.config(text="")
            return
        url = state["urls"][min(choice.get(), len(state["urls"]) - 1)]
        q = QR(url)
        border = 3
        n = q.size + border * 2
        cell = size // n
        off = (size - cell * n) // 2
        canvas.create_rectangle(0, 0, size + 10, size + 10, fill="white", outline="")
        for y in range(q.size):
            for x in range(q.size):
                if q.mod[y][x]:
                    x0 = off + (x + border) * cell
                    y0 = off + (y + border) * cell
                    canvas.create_rectangle(x0, y0, x0 + cell, y0 + cell, fill="black", outline="")
        link.config(text=url)

    def rebuild_choices():
        for w in box.winfo_children():
            w.destroy()
        if len(state["addrs"]) > 1:
            box.pack(padx=24, pady=(12, 0), fill="x", before=status)
            tk.Label(box, text="Page keeps loading on the phone? Try another address:", bg=PANEL, fg=MUTED,
                     font=("Segoe UI", 9)).pack(anchor="w")
            for i, (ip, name) in enumerate(state["addrs"][:5]):
                tk.Radiobutton(box, text=f"{ip}   ({name})", variable=choice, value=i, command=draw,
                               bg=PANEL, fg=INK, selectcolor=BG, activebackground=PANEL, activeforeground=INK,
                               font=("Segoe UI", 10), anchor="w").pack(fill="x")
        else:
            box.pack_forget()

    def update_addresses():
        addrs = get_addresses()
        if [a for a, _ in addrs] != [a for a, _ in state["addrs"]]:
            state["addrs"] = addrs
            state["urls"] = [f"http://{ip}:{port}/?token={token}" for ip, _ in addrs]
            choice.set(0)
            rebuild_choices()
            draw()
        root.after(3000, update_addresses)

    status = tk.Label(root, text="", bg=BG, font=("Segoe UI", 10, "bold"))
    status.pack(padx=24, pady=(12, 4))
    row = tk.Frame(root, bg=BG)
    row.pack(padx=24, pady=(4, 20))

    def copy():
        if not state["urls"]:
            return
        root.clipboard_clear()
        root.clipboard_append(state["urls"][choice.get()])
        copy_btn.config(text="Copied ✓")
        root.after(1500, lambda: copy_btn.config(text="Copy link"))

    def start():
        start_deck()
        status.config(text="Starting…", fg=MUTED)
        root.after(2000, refresh)

    def stop():
        if stop_deck:
            stop_deck()
        status.config(text="Stopping…", fg=MUTED)
        root.after(1200, refresh)

    btn = dict(bg=PANEL, fg=INK, activebackground=CYAN, activeforeground=BG, relief="flat",
               font=("Segoe UI", 10, "bold"), padx=14, pady=6, cursor="hand2")
    copy_btn = tk.Button(row, text="Copy link", command=copy, **btn)
    copy_btn.pack(side="left", padx=4)
    start_btn = tk.Button(row, text="Start deck", command=start, **btn)
    stop_btn = tk.Button(row, text="Stop deck", command=stop, **btn)
    tk.Button(row, text="Close", command=root.destroy, **btn).pack(side="left", padx=4)

    def refresh():
        if deck_running(port):
            status.config(text="● Deck is running", fg=GREEN)
            start_btn.pack_forget()
            if stop_deck:
                stop_btn.pack(side="left", padx=4, before=copy_btn)
        else:
            status.config(text="● Deck isn't running - the phone can't connect yet", fg=RED)
            stop_btn.pack_forget()
            start_btn.pack(side="left", padx=4, before=copy_btn)

    draw()
    update_addresses()
    refresh()
    root.mainloop()
