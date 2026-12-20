"""KiCad ActionPlugin: a small dialog that lists parts from the backend and installs the chosen one.
Thin on purpose -- all logic lives in core.py (tested without KiCad). Needs KiCad's pcbnew + wx to run."""

import os

import pcbnew
import wx

from . import core

_CONFIG = os.path.join(os.path.expanduser("~"), ".kicad_symbol_ai_url")


def _load_url():
    try:
        with open(_CONFIG, "r", encoding="utf-8") as f:
            return f.read().strip() or core.DEFAULT_URL
    except OSError:
        return core.DEFAULT_URL


def _save_url(url):
    try:
        with open(_CONFIG, "w", encoding="utf-8") as f:
            f.write(url)
    except OSError:
        pass


class _Dialog(wx.Dialog):
    def __init__(self, parent):
        wx.Dialog.__init__(self, parent, title="KiCad Symbol AI - import part", size=(560, 460),
                           style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self.items = []
        box = wx.BoxSizer(wx.VERTICAL)
        row = wx.BoxSizer(wx.HORIZONTAL)
        self.url = wx.TextCtrl(self, value=_load_url())
        self.search = wx.TextCtrl(self, style=wx.TE_PROCESS_ENTER)
        refresh = wx.Button(self, label="Load parts")
        row.Add(wx.StaticText(self, label="Backend:"), 0, wx.ALIGN_CENTER | wx.RIGHT, 6)
        row.Add(self.url, 1, wx.RIGHT, 6)
        row.Add(wx.StaticText(self, label="Search:"), 0, wx.ALIGN_CENTER | wx.RIGHT, 6)
        row.Add(self.search, 1, wx.RIGHT, 6)
        row.Add(refresh, 0)
        box.Add(row, 0, wx.EXPAND | wx.ALL, 8)
        self.listbox = wx.ListBox(self)
        box.Add(self.listbox, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        self.status = wx.StaticText(self, label="Click 'Load parts'.")
        box.Add(self.status, 0, wx.EXPAND | wx.ALL, 8)
        btns = wx.BoxSizer(wx.HORIZONTAL)
        self.install = wx.Button(self, label="Install selected part")
        btns.Add(self.install, 0, wx.RIGHT, 8)
        btns.Add(wx.Button(self, wx.ID_CLOSE, "Close"), 0)
        box.Add(btns, 0, wx.ALIGN_RIGHT | wx.ALL, 8)
        self.SetSizer(box)
        refresh.Bind(wx.EVT_BUTTON, self.on_load)
        self.search.Bind(wx.EVT_TEXT_ENTER, self.on_load)
        self.install.Bind(wx.EVT_BUTTON, self.on_install)
        self.Bind(wx.EVT_BUTTON, lambda e: self.EndModal(wx.ID_CLOSE), id=wx.ID_CLOSE)

    def on_load(self, _event):
        try:
            self.items = core.list_parts(self.url.GetValue(), self.search.GetValue())
            _save_url(self.url.GetValue().strip())
        except core.PluginError as exc:
            self.status.SetLabel(str(exc))
            return
        self.listbox.Set(["%s  (%s)" % (i["part_number"], i.get("status", "")) for i in self.items])
        self.status.SetLabel("%d part(s)" % len(self.items))

    def on_install(self, _event):
        sel = self.listbox.GetSelection()
        if sel == wx.NOT_FOUND:
            self.status.SetLabel("Select a part first.")
            return
        try:
            res = core.import_part(self.url.GetValue(), self.items[sel]["id"])
        except core.PluginError as exc:
            wx.MessageBox(str(exc), "Could not import", wx.OK | wx.ICON_ERROR)
            return
        except Exception as exc:  # never crash KiCad
            wx.MessageBox("Unexpected error: %s" % exc, "Could not import", wx.OK | wx.ICON_ERROR)
            return
        wx.MessageBox(res.summary(), "Part imported", wx.OK | wx.ICON_INFORMATION)


class KicadSymbolAIPlugin(pcbnew.ActionPlugin):
    def defaults(self):
        self.name = "KiCad Symbol AI: import part"
        self.category = "Library"
        self.description = "Import a generated symbol, footprint and 3D model into KiCad"
        self.show_toolbar_button = True

    def Run(self):
        dlg = _Dialog(None)
        try:
            dlg.ShowModal()
        finally:
            dlg.Destroy()
