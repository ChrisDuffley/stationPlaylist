# Part of stationPlaylist add-on for NVDA
# Copyright 2026-2027 Marco Steinebach <studio@windyradio.de>, released under GPL.

# Provides a dialog to easily create command-break notes for studio and creator.
# Uses breakNotes.json to save the breakNotes itself and
# helpTexts.txt for the corresponding help texts.

# Python 3.15/NVDA 2027.1 (compatibility with 3.14 and earlier): list lazily importable modules
__lazy_modules__ = [
	"appModules.splcommon",  # SPL common services
	"appModules.splcommon.breakNoteDialog",  # Break notes management an user interface
]

import weakref

import gui
import ui
import wx

from .. import splactions
from .dialogs import (
	CartDialog,
	DSPEffectDialog,
	FavoriteDialog,
	FileTypeDialog,
	FolderDialog,
	HookDialog,
	NumberDialog,
	PathDialog,
	PlayerVolumeDialog,
	PlayFileDialog,
	RecordAllDialog,
	TextDialog,
)
from .storage import ELEMENT_VALUES_FILE, BreakNoteStorage
from .types import NUMBER_PATTERN, bnType


class BreakNoteDialog(wx.Dialog):
	_instance: "weakref.ReferenceType[BreakNoteDialog] | None" = None

	@classmethod
	def closeOpenDialog(cls) -> None:
		instance = cls._instance() if cls._instance else None
		if instance is not None:
			instance.Close()

	def __new__(cls, *args, **kwargs):
		# Make this a singleton.
		instance = cls._instance() if cls._instance else None
		if instance is None:
			return super().__new__(cls)
		raise RuntimeError("An instance of BreakNoteDialog is active")

	def __init__(self, parent: gui.MainFrame, obj, elements, storage: BreakNoteStorage, filterSelection=0):
		inst = BreakNoteDialog._instance() if BreakNoteDialog._instance else None
		if inst:
			return
		# Use a weakref so the instance can die.
		BreakNoteDialog._instance = weakref.ref(self)

		super().__init__(parent, wx.ID_ANY, title="Create a break note")
		self.obj = obj
		self.elements = elements
		self.storage = storage
		self.filterSelection = filterSelection
		self.productVersion = obj.appModule.productVersion
		splactions.SPLActionAppTerminating.register(self.onAppTerminate)

		mainSizer = wx.BoxSizer(wx.VERTICAL)
		breakNoteHelper = gui.guiHelper.BoxSizerHelper(self, orientation=wx.VERTICAL)

		breakNoteHelper.addItem(wx.StaticText(self, label=(
			"select a break note in the list. Press the space bar to edit the "
			"parameters of the selected break note, if any."
		)))

		filterSizer = gui.guiHelper.BoxSizerHelper(self, orientation=wx.HORIZONTAL)
		self.elementFilter = filterSizer.addLabeledControl(
			"&Filter:", wx.Choice, choices=[
				"show all break notes",
				"show favorite break notes",
			]
		)
		self.elementFilter.SetSelection(self.filterSelection)
		self.elementFilter.Bind(wx.EVT_CHOICE, self.updateElementList)
		editFavoritesButton = wx.Button(self, label="&Edit favorites")
		editFavoritesButton.Bind(wx.EVT_BUTTON, self.editFavorites)
		filterSizer.addItem(editFavoritesButton)
		breakNoteHelper.addItem(filterSizer.sizer, flag=wx.ALL, border=gui.guiHelper.BORDER_FOR_DIALOGS)

		self.elementList = breakNoteHelper.addLabeledControl("&Select a break note to create:", wx.ListBox)
		self.visibleElements = []
		self.elementList.Bind(wx.EVT_LISTBOX, self.updateHelpText)
		self.elementList.Bind(wx.EVT_LISTBOX, self.saveSelectedElement)
		self.elementList.Bind(wx.EVT_KEY_DOWN, self.showElementMenu)
		self.helpLabel = breakNoteHelper.addItem(wx.StaticText(self, label="&Help text:"))
		self.helpField = breakNoteHelper.addItem(wx.TextCtrl(
			self,
			style=wx.TE_MULTILINE | wx.TE_READONLY,
		), flag=wx.LEFT | wx.RIGHT | wx.EXPAND)

		self.textInPlaylist = breakNoteHelper.addLabeledControl("&Text to be displayed in the playlist:", wx.TextCtrl)
		self.textInPlaylist.Bind(wx.EVT_TEXT, self.updateTextInPlaylist)
		self.duration = breakNoteHelper.addLabeledControl("&Duration:", wx.TextCtrl)
		self.duration.Bind(wx.EVT_TEXT, self.updateDuration)
		self.concurrentBreakNoteCheckbox = breakNoteHelper.addItem(wx.CheckBox(self, label="This is a &concurrent break note"))
		self.concurrentBreakNoteCheckbox.Bind(wx.EVT_CHECKBOX, self.updateConcurrentBreakNoteCheckbox)

		breakNoteHelper.addDialogDismissButtons(wx.OK | wx.CANCEL, separated=True)
		self.Bind(wx.EVT_BUTTON, self.onOk, id=wx.ID_OK)
		self.Bind(wx.EVT_BUTTON, self.onCancel, id=wx.ID_CANCEL)
		self.Bind(wx.EVT_CLOSE, self.onClose)
		mainSizer.Add(breakNoteHelper.sizer, border=gui.guiHelper.BORDER_FOR_DIALOGS, flag=wx.ALL)

		self.SetSizerAndFit(mainSizer)
		self.updateElementList()
		# Sometimes filter combo box receives system focus, so queue a corrective focus event.
		wx.CallAfter(self.elementList.SetFocus)

	def getSelectedElement(self):
		# The list contains only the currently visible subset of elements.
		selection = self.elementList.GetSelection()
		return self.visibleElements[selection] if selection >= 0 else None

	def updateHelpText(self, event):
		selectedElement = self.getSelectedElement()
		self.helpField.SetValue(selectedElement.helpText if selectedElement else "")
		self.textInPlaylist.ChangeValue(
			selectedElement.textInPlaylist if selectedElement else ""
		)
		self.duration.ChangeValue(selectedElement.duration if selectedElement else "")
		self.concurrentBreakNoteCheckbox.SetValue(
			selectedElement.isConcurrent if selectedElement else False
		)
		event.Skip()

	def saveSelectedElement(self, event):
		selection = self.elementList.GetSelection()
		if selection >= 0:
			selectedElement = self.visibleElements[selection]
			# Remnant of previous break note dialog design (part of the overlay class)
			for elementIndex, element in enumerate(self.elements):  # type: ignore
				element.isLastSelected = element is selectedElement
			self.saveElementValues(self.elements)
		self.updateHelpText(event)

	def updateElementList(self, event=None):
		# Rebuild the list after changing the filter or favorite flags while
		# retaining the current selection whenever possible.
		self.filterSelection = self.elementFilter.GetSelection()
		self.saveElementValues(self.elements)
		selectedElementID = (
			self.getSelectedElement().ID if self.elementList.GetSelection() >= 0 else None
		)
		self.visibleElements = sorted(
			[
				element for element in self.elements
				if element.isAvailableInVersion(self.productVersion)
				and (self.filterSelection == 0 or element.isFavorite)
			],
			# There is no easy way to add types to lambda function arguments/return values.
			key=lambda element: element.name.lower(),  # type: ignore
		)
		self.elementList.SetItems(
			[self.getElementLabel(element) for element in self.visibleElements]
		)
		selectedIndex = next(
			(
				elementIndex
				for elementIndex, element in enumerate(self.visibleElements)
				if element.ID == (selectedElementID or 0)
			),
			wx.NOT_FOUND,
		)
		if selectedIndex == wx.NOT_FOUND and not selectedElementID:
			selectedIndex = next(
				(
					elementIndex
					for elementIndex, element in enumerate(self.visibleElements)
					if element.isLastSelected
				),
				wx.NOT_FOUND,
			)
		if selectedIndex != wx.NOT_FOUND:
			self.elementList.SetSelection(selectedIndex)
			self.updateHelpText(wx.CommandEvent())
		else:
			self.updateHelpText(wx.CommandEvent())

	def editFavorites(self, event):
		if self.editElementFavorites(self, self.elements):
			self.updateElementList()
		event.Skip()

	def updateTextInPlaylist(self, event):
		selectedElement = self.getSelectedElement()
		if selectedElement:
			selectedElement.textInPlaylist = self.textInPlaylist.GetValue()
			self.saveElementValues(self.elements)
		event.Skip()

	def updateDuration(self, event):
		selectedElement = self.getSelectedElement()
		value = self.duration.GetValue().strip()
		if selectedElement and (not value or value.isdigit() and int(value) > 0):
			selectedElement.duration = value
			self.saveElementValues(self.elements)
		event.Skip()

	def updateConcurrentBreakNoteCheckbox(self, event):
		selectedElement = self.getSelectedElement()
		if selectedElement:
			selectedElement.isConcurrent = self.concurrentBreakNoteCheckbox.GetValue()
			self.saveElementValues(self.elements)
		event.Skip()

	def showElementMenu(self, event):
		if event.GetKeyCode() != wx.WXK_SPACE:
			event.Skip()
			return

		selectedElement = self.getSelectedElement()
		if selectedElement is None:
			return

		def setElementValue(value):
			selectedElement.value = value
			self.saveElementValues(self.elements)

		# Check element type (options/configuration interface).
		match selectedElement.type:
			case bnType.onOff:
				setElementValue(0 if selectedElement.value == 1 else 1)
				self.elementList.SetString(
					self.elementList.GetSelection(), self.getElementLabel(selectedElement)
				)
			case bnType.number:
				numberValue = self.getNumberValue(self, selectedElement)
				if numberValue is not None:
					setElementValue(numberValue)
			case bnType.text:
				enteredText = self.getTextValue(self, selectedElement)
				if enteredText is not None:
					setElementValue(enteredText)
			case bnType.typeAndDir | bnType.typeAndFile:
				value = self.getTypeAndPathValue(self, selectedElement)
				if value is not None:
					setElementValue(value)
			case bnType.file:
				with wx.FileDialog(
					self,
					message=f"Select a file for {selectedElement.name}",
					style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST,
				) as fileDialog:
					if gui.displayDialogAsModal(fileDialog) == wx.ID_OK:
						setElementValue(fileDialog.GetPath())
			case bnType.dir:
				with wx.DirDialog(
					self,
					message=f"Select a folder for {selectedElement.name}",
					style=wx.DD_DEFAULT_STYLE | wx.DD_DIR_MUST_EXIST,
				) as dirDialog:
					if gui.displayDialogAsModal(dirDialog) == wx.ID_OK:
						setElementValue(dirDialog.GetPath())
			case bnType.menu:
				menu = wx.Menu()
				menuItems = {}
				for menuIndex, menuLabel in enumerate(selectedElement.menuItems):
					menuItem = menu.Append(wx.ID_ANY, menuLabel)
					menuItems[menuItem.GetId()] = menuIndex

				def saveMenuValue(menuEvent):
					setElementValue(menuItems[menuEvent.GetId()])
					menuEvent.Skip()

				for menuItem in menu.GetMenuItems():
					menu.Bind(wx.EVT_MENU, saveMenuValue, menuItem)

				try:
					self.elementList.PopupMenu(menu)
				finally:
					menu.Destroy()
			# Some break notes need dedicated dialogs because their parameter
			# syntax combines several values (for example cart type and number).
			case bnType.special:
				# ID 44: player volumes
				if selectedElement.code == "PlayerVol":
					value = self.getPlayerVolumeValue(self, selectedElement)
					if value is not None:
						setElementValue(value)
					return
				# ID 31: insert a cart sequentially, ID 32: insert a cart overlapping
				if selectedElement.code in ("C", "O"):
					value = self.getCartValue(self, selectedElement.code, selectedElement)
					if value is not None:
						setElementValue(value)
					return
				# ID 46: record to file
				if selectedElement.ID == 46:
					value = self.getRecordAllValue(self, selectedElement)
					if value is not None:
						setElementValue(value)
					return
				# ID 27: hook playback
				if selectedElement.ID == 27:
					value = self.getHookValue(self, selectedElement)
					if value is not None:
						setElementValue(value)
					return
				# ID 19: DSP toggle
				if selectedElement.code == "Dsp":
					value = self.getDSPValue(self, selectedElement)
					if value is not None:
						setElementValue(value)
					return
			case bnType.typeAndDir:
				# ID 24: folder - insert all files
				if selectedElement.ID == 24:
					value = self.getFolderValue(self, selectedElement)
					if value is not None:
						setElementValue(value)
					return
				# ID 25: folder - insert file with position
				if selectedElement.ID == 25:
					value = self.getFolderValue(self, selectedElement, showPosition=True)
					if value is not None:
						setElementValue(value)
					return
				# ID 26: folder - insert all files randomly
				if selectedElement.ID == 26:
					value = self.getFolderValue(self, selectedElement)
					if value is not None:
						setElementValue(value)
					return
			case bnType.typeAndFile:
				# ID 43: play a file
				if selectedElement.ID == 43:
					value = self.getPlayFileValue(self)
					if value is not None:
						setElementValue(value)
					return
			case _:  # No parameters or unknown element type
				ui.message(_("No parameters for the selected break note"))

	def saveElementValues(self, elements, path=ELEMENT_VALUES_FILE):
		self.storage.filterSelection = self.filterSelection
		self.storage.saveElementValues(elements, path)

	def editElementFavorites(self, parent, elements):
		favoriteStates = FavoriteDialog(parent, elements).getValues()
		if favoriteStates is None:
			return False
		for element, isFavorite in zip(elements, favoriteStates):
			element.isFavorite = isFavorite
		self.saveElementValues(elements)
		return True

	def _formatNumericValue(self, value):
		if isinstance(value, int):
			return str(value)
		normalized = format(value, "f")
		if "." in normalized:
			normalized = normalized.rstrip("0").rstrip(".")
		if normalized in ("-0", "-0.0"):
			return "0"
		return normalized or "0"

	def getNumberValue(self, parent, element):
		kind = element.kind
		title = f"enter {kind} for {element.name}"
		if element.unit:
			title += f" in {element.unit}"
		if element.minimum is not None and element.maximum is not None:
			title += f", between {element.minimum} and {element.maximum}"
		label = kind
		allowEmpty = element.allowEmpty
		minimum = element.minimum
		maximum = element.maximum

		while True:
			enteredValue = NumberDialog(parent, title, f"&{label}").getValue()
			if enteredValue is None:
				return None

			if allowEmpty and not enteredValue:
				return ""
			if not enteredValue or enteredValue in {"+", "-", ".", "+.", "-."}:
				numberValue = None
			else:
				if not NUMBER_PATTERN.fullmatch(enteredValue):
					numberValue = None
				else:
					try:
						numberValue = float(enteredValue)
					except ValueError:
						numberValue = None

			if (
				numberValue is not None
				and (minimum is None or numberValue >= minimum)
				and (maximum is None or numberValue <= maximum)
				and numberValue != 0
			):
				return self._formatNumericValue(numberValue)

			wx.MessageBox(
				(
					f"Please enter a number between {minimum} and {maximum}."
					if minimum is not None and maximum is not None
					else "Please enter a number."
				),
				"Invalid number",
				wx.OK | wx.ICON_ERROR,
				parent,
			)

	def getTextValue(self, parent, element):
		enteredText = TextDialog(
			parent,
			element.textValues,
			title=f"Enter text for {element.name}",
		).getValue()
		if enteredText is None:
			return None

		if not enteredText.strip():
			wx.MessageBox(
				"Please enter some text.",
				"Invalid text",
				wx.OK | wx.ICON_ERROR,
				parent,
			)
			return None

		if enteredText not in element.textValues:
			element.textValues += (enteredText,)
		return enteredText

	def getTypeAndPathValue(self, parent, element):
		typeCode = FileTypeDialog(parent).getValue()
		if typeCode is None:
			return None
		path = PathDialog(parent, element.type == bnType.typeAndDir).getValue()
		return None if path is None else (typeCode, path)

	def getPlayerVolumeValue(self, parent, element):
		return PlayerVolumeDialog(parent, element).getValue()

	def getCartValue(self, parent, breakNoteCode, element):
		showPosition = breakNoteCode == "C"
		return CartDialog(parent, element, showPosition=showPosition).getValue()

	def getRecordAllValue(self, parent, element):
		return RecordAllDialog(parent, element).getValue()

	def getHookValue(self, parent, element):
		return HookDialog(parent, element).getValue()

	def getDSPValue(self, parent, element):
		return DSPEffectDialog(parent, element).getValue()

	def getFolderValue(self, parent, element, showPosition=False):
		return FolderDialog(parent, element, showPosition=showPosition).getValue()

	def getPlayFileValue(self, parent):
		return PlayFileDialog(parent).getValue()

	def getElementLabel(self, element):
		if element.type == bnType.onOff:
			state = "on" if element.value == 1 else "off"
			return f"{element.name} ({state})"
		return element.name

	def onOk(self, evt: wx.CommandEvent):
		# Validate duration field vlaue (must be empty or number above 0).
		value = self.duration.GetValue().strip()
		if value and (not value.isdigit() or int(value) <= 0):
			wx.MessageBox(
				"Duration must be empty or a number greater than 0.",
				"Invalid duration",
				wx.OK | wx.ICON_ERROR,
				self,
			)
			self.duration.SetFocus()
			return
		self.obj.insertBreakNote(self.getSelectedElement(), self.filterSelection)
		self.Destroy()

	def onCancel(self, evt: wx.CommandEvent):
		self.obj.insertBreakNote(None, self.filterSelection)
		self.Destroy()

	def onClose(self, evt: wx.CloseEvent):
		self.obj.insertBreakNote(None, self.filterSelection)
		evt.Skip()

	def onAppTerminate(self):
		self.obj.insertBreakNote(None, self.filterSelection, showMessage=False)
		self.Destroy()
