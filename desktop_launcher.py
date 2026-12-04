"""Tk desktop entry point for the Windows downloader. All network work runs off Tk's thread."""
from queue import Empty, Queue
from threading import Event, Thread
import re
import sys
import tkinter as tk
from tkinter import filedialog, ttk

import download_hearthstone as cdn
from desktop_text import GAME_NAMES, TEXT, UI_LANGUAGES


def catalog_page(page):
    """Read one page of the same US desktop history used by the exact-version resolver."""
    history = cdn.catalog("seqn", file="versions", page=page)
    versions = []
    for row in history["results"]:
        version = cdn.us_record(row["seqn"])["version_name"]
        if re.fullmatch(r"[0-9]+(?:\.[0-9]+){3,4}", version) and version not in versions:
            versions.append(version)
    more = bool(history["results"]) and page * history["per_page"] < history["total"]
    return versions, more


class Cancelled(Exception):
    pass


def run_job(version, locales, folder, reuse, check, stop, send):
    def checkpoint():
        if stop.is_set():
            raise Cancelled()

    transferring = False

    def report(stage, *values):
        nonlocal transferring
        checkpoint()
        if stage == "prepare":
            transferring = True
        send("stage", stage, *values)

    args = ["--platform", "windows", "--version", version, "--languages", ",".join(locales)]
    if check:
        args.append("--check")
    else:
        if reuse:
            args.extend(["--reuse", reuse])
        args.extend(["--", folder])
    result = ("available",) if check else ("done", folder)
    try:
        cdn.main(args, checkpoint=checkpoint, report=report,
                 log=lambda line, **kwargs: send("log", str(line)))
    except Cancelled:
        result = ("cancelled",)
    except Exception as exc:
        send("log", f"{type(exc).__name__}: {exc}")
        if isinstance(exc, cdn.OutputFolderError):
            result = ("bad_folder",)
        elif isinstance(exc, cdn.SpaceError):
            result = ("space",)
        elif isinstance(exc, cdn.LanguageError):
            result = ("unsupported",)
        elif isinstance(exc, cdn.Missing):
            result = ("missing",)
        else:
            result = ("failed" if transferring else "indeterminate",)
    if stop.is_set():
        result = ("cancelled",)
    send("finished", *result)


class Launcher:
    def __init__(self, root, *, load_catalog=True):
        self.root = root
        self.events = Queue()
        self.stop = None
        self.closing = False
        self.page = 1
        self.more_pages = True
        self.catalog_status = "candidates"
        self.status = ("unchecked",)
        self.show_logs = False
        self.language = tk.StringVar(root, UI_LANGUAGES[0])
        self.version = tk.StringVar(root, cdn.PIN)
        self.folder = tk.StringVar(root)
        self.reuse = tk.StringVar(root)
        self.locales = {code: tk.BooleanVar(root, code == "enUS") for code in cdn.LANGUAGES}
        self.labels = {}
        self.editable = []

        frame = ttk.Frame(root, padding=16)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(1, weight=1)
        frame.rowconfigure(11, weight=1)

        def labeled(widget, key, row, column, **layout):
            self.labels[widget] = key
            widget.grid(row=row, column=column, sticky="w", padx=(0, 8), pady=4, **layout)
            return widget

        labeled(ttk.Label(frame), "ui", 0, 0)
        languages = ttk.Combobox(frame, textvariable=self.language, values=UI_LANGUAGES, state="readonly", width=18)
        languages.grid(row=0, column=1, sticky="w")
        languages.bind("<<ComboboxSelected>>", lambda _: self.translate())

        labeled(ttk.Label(frame), "version", 1, 0)
        self.versions = ttk.Combobox(frame, textvariable=self.version, values=(cdn.PIN,), state="readonly", width=23)
        self.versions.grid(row=1, column=1, sticky="ew", padx=(0, 8))
        self.catalog_button = ttk.Button(frame, command=self.load_page)
        self.catalog_button.grid(row=1, column=2, sticky="ew")
        self.catalog_label = ttk.Label(frame, wraplength=530)
        self.catalog_label.grid(row=2, column=0, columnspan=3, sticky="w")

        labeled(ttk.Label(frame), "locales", 3, 0)
        labeled(ttk.Label(frame), "base", 3, 1, columnspan=2)
        choices = ttk.Frame(frame)
        choices.grid(row=4, column=0, columnspan=3, sticky="ew", pady=(0, 8))
        for i, (code, var) in enumerate(self.locales.items()):
            button = ttk.Checkbutton(choices, text=f"{GAME_NAMES[code]} ({code})", variable=var)
            button.grid(row=i // 3, column=i % 3, sticky="w", padx=(0, 12), pady=2)
            choices.columnconfigure(i % 3, weight=1)
            self.editable.append(button)

        for row, key, var in [(5, "output", self.folder), (6, "reuse", self.reuse)]:
            labeled(ttk.Label(frame), key, row, 0)
            entry = ttk.Entry(frame, textvariable=var, width=32)
            entry.grid(row=row, column=1, sticky="ew", padx=(0, 8))
            button = labeled(ttk.Button(frame, command=lambda v=var, k=key: self.browse(v, k)), "browse", row, 2)
            self.editable.extend((entry, button))
        buttons = ttk.Frame(frame)
        buttons.grid(row=7, column=0, columnspan=3, sticky="w", pady=6)
        self.editable.extend([
            labeled(ttk.Button(buttons, command=lambda: self.start(True)), "check", 0, 0),
            labeled(ttk.Button(buttons, command=lambda: self.start(False)), "download", 0, 1),
        ])
        self.cancel = labeled(ttk.Button(buttons, command=self.cancel_job), "cancel", 0, 2)
        self.cancel.state(["disabled"])
        self.status_label = ttk.Label(frame, wraplength=590)
        self.status_label.grid(row=8, column=0, columnspan=3, sticky="w", pady=4)
        self.progress = ttk.Progressbar(frame)
        self.progress.grid(row=9, column=0, columnspan=3, sticky="ew")
        self.details = ttk.Button(frame, command=self.toggle_logs)
        self.details.grid(row=10, column=0, columnspan=3, sticky="w", pady=(8, 0))
        self.log = tk.Text(frame, height=7, width=68, wrap="word", state="disabled")
        self.log.grid(row=11, column=0, columnspan=3, sticky="nsew", pady=(4, 0))
        self.log.grid_remove()

        for var in (self.version, self.folder, self.reuse, *self.locales.values()):
            var.trace_add("write", self.selection_changed)
        self.translate()
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.poll_timer = root.after(50, self.poll)
        if load_catalog:
            self.load_page()

    def tr(self, key, *values):
        return TEXT[key][UI_LANGUAGES.index(self.language.get())].format(*values)

    def translate(self):
        self.root.title(self.tr("title"))
        for widget, key in self.labels.items():
            widget.configure(text=self.tr(key))
        self.catalog_label.configure(text=self.tr(self.catalog_status))
        self.catalog_button.configure(text=self.tr("retry" if self.catalog_status == "catalog_error" else "more"))
        self.details.configure(text=self.tr("hide_log" if self.show_logs else "show_log"))
        self.status_label.configure(text=self.tr(*self.status))

    def selection_changed(self, *_):
        if self.stop is None:
            self.set_status("unchecked")

    def set_status(self, *status):
        self.status = status
        self.status_label.configure(text=self.tr(*status))
        self.progress.stop()
        if status[0] in ("probe", "transfer"):
            self.progress.configure(mode="determinate", maximum=status[2], value=status[1])
        elif status[0] in ("metadata", "preflight", "prepare", "cancelling"):
            self.progress.configure(mode="indeterminate")
            self.progress.start()
        else:
            self.progress.configure(mode="determinate", maximum=1, value=int(status[0] in ("available", "done")))

    def send(self, *event):
        self.events.put(event)

    def load_page(self):
        self.catalog_status = "catalog_loading"
        self.catalog_button.state(["disabled"])
        self.translate()

        def worker(page):
            try:
                self.send("catalog", *catalog_page(page))
            except Exception as exc:
                self.send("catalog_error", str(exc))
        Thread(target=worker, args=(self.page,), daemon=True).start()

    def browse(self, variable, key):
        path = filedialog.askdirectory(parent=self.root, title=self.tr(key), mustexist=(key == "reuse"))
        if path:
            variable.set(path)

    def toggle_logs(self):
        self.show_logs = not self.show_logs
        if self.show_logs:
            self.log.grid()
        else:
            self.log.grid_remove()
        self.translate()

    def append_log(self, line):
        self.log.configure(state="normal")
        self.log.insert("end", line + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def start(self, check):
        if self.stop is not None:
            return
        locales = [code for code, var in self.locales.items() if var.get()]
        folder = self.folder.get().strip()
        if not locales:
            self.set_status("no_locales")
            return
        if not check and not folder:
            self.set_status("no_output")
            return
        self.stop = Event()
        self.versions.state(["disabled"])
        for widget in self.editable:
            widget.state(["disabled"])
        self.cancel.state(["!disabled"])
        self.set_status("metadata")
        Thread(target=run_job, args=(self.version.get(), locales, folder, self.reuse.get().strip(),
                                     check, self.stop, self.send)).start()

    def cancel_job(self):
        if self.stop is not None:
            self.stop.set()
            self.cancel.state(["disabled"])
            self.set_status("cancelling")

    def close(self):
        if self.stop is None:
            self.root.after_cancel(self.poll_timer)
            self.root.destroy()
        else:
            self.closing = True
            self.cancel_job()

    def poll(self):
        while True:
            try:
                kind, *args = self.events.get_nowait()
            except Empty:
                break
            if kind == "log":
                self.append_log(*args)
            elif kind == "stage" and self.stop is not None and not self.stop.is_set():
                self.set_status(*args)
            elif kind == "finished":
                cancelled = self.stop.is_set()
                self.stop = None
                if self.closing:
                    self.root.destroy()
                    return
                self.set_status(*(("cancelled",) if cancelled else args))
                self.cancel.state(["disabled"])
                for widget in [self.versions, *self.editable]:
                    widget.state(["!disabled"])
            elif kind in ("catalog", "catalog_error"):
                if kind == "catalog":
                    versions, self.more_pages = args
                    listed = self.versions.cget("values")
                    self.versions.configure(values=tuple(dict.fromkeys((*listed, *versions))))
                    self.page += 1
                    self.catalog_status = "candidates"
                else:
                    self.append_log(*args)
                    self.catalog_status = "catalog_error"
                if self.more_pages:
                    self.catalog_button.state(["!disabled"])
                self.translate()
        self.poll_timer = self.root.after(50, self.poll)


def main():
    root = tk.Tk()
    smoke = sys.argv[1:] == ["--smoke-test"]
    app = Launcher(root, load_catalog=not smoke)
    if smoke:
        # Exercise bundled Tcl/Tk, translations and the worker without contacting a CDN.
        root.withdraw()
        for language in UI_LANGUAGES:
            app.language.set(language)
            app.translate()
        assert app.version.get() == cdn.PIN
        app.stop = Event()
        app.stop.set()
        Thread(target=run_job, args=(cdn.PIN, ["enUS"], "", "", True, app.stop, app.send)).start()

        def wait_for_worker():
            if app.stop is None:
                root.quit()
            else:
                root.after(25, wait_for_worker)
        root.after(25, wait_for_worker)
        root.after(5000, root.quit)
    root.mainloop()
    if smoke:
        return int(app.status != ("cancelled",))
    return 0


if __name__ == "__main__":
    sys.exit(main())
