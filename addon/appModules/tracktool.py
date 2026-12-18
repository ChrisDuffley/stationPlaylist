# StationPlaylist Track Tool
# An app module for NVDA
# Copyright 2014-2027 Joseph Lee, released under gPL.
# Functionality is based on JFW scripts for SPL Track Tool by Brian Hartgen.

# Track Tool allows a broadcaster to manage track intros, cues and so forth.
# Each track is a list item with descriptions such as title, file name, intro time and so forth.
# One can press TAB to move along the controls for Track Tool.

# Python 3.15/NVDA 2027.1 (compatibility with 3.14 and earlier): list lazily importable modules
__lazy_modules__ = [
	"appModules.splcommon",  # SPL common services
]

import addonHandler
import api
import controlTypes
import inputCore
import scriptHandler
import tones
import ui
from NVDAObjects import NVDAObject
from NVDAObjects.IAccessible import sysListView32

from .skipTranslation import translate
from .splcommon import splappmod, splbase, splcarts, splconfig

addonHandler.initTranslation()


class TrackToolItem(splbase.SPLTrackItem):
	"""An entry in Track Tool, used to implement some exciting features."""

	def reportFocus(self):
		# Play a beep when intro exists.
		# Hardcoded "intro" column position constant (sixth column as defined by Track Tool internal interface).
		if self._getColumnContentRaw(5) not in (None, ""):
			tones.beep(550, 100)
		super().reportFocus()

	@property
	def exploreColumns(self) -> list[str]:
		return splconfig.SPLConfig["ExploreColumns"]["TrackTool"]


class AppModule(splappmod.AppModule):
	def __init__(self, processID: int, appName: str | None=None):
		super().__init__(processID, appName)
		# Load config database and user interface.
		self.onAppModuleInit()

	def terminate(self):
		super().terminate()
		# Close app module subsystems, config, and the user interface.
		self.onAppModuleTerminate()

	def chooseNVDAObjectOverlayClasses(self, obj: NVDAObject, clsList: list[NVDAObject]) -> None:
		# Detect unlabeled controls whose labels are next to them (written to the screen).
		# Return right after detecting these.
		if splbase.useScreenLabelForUnlabeledObject(
			obj, [
				"TTagForm.UnicodeClass"  # Track properties
			]
		):
			clsList.insert(0, splbase.SPLUnlabeledControl)
			return
		if obj.windowClassName == "TTntListView.UnicodeClass":
			if obj.role == controlTypes.Role.LISTITEM:
				clsList.insert(0, TrackToolItem)
			elif obj.role == controlTypes.Role.LIST:
				clsList.insert(0, sysListView32.List)
		super().chooseNVDAObjectOverlayClasses(obj, clsList)

	def event_NVDAObject_init(self, obj: NVDAObject):
		if obj.windowClassName == "TStatusBar" and obj.role == controlTypes.Role.STATICTEXT and not obj.name:
			# Status bar labels are not found in Track Tool but is written to the screen.
			obj.name = obj.displayText
		elif obj.windowClassName == "TTabSheet":
			# Silence description text because it is very verbose.
			obj.description = None

	# Handle native Track Tool commands.

	# Announce track sort status (column, ascending/descending).
	# Number row gestures come from cart keys list.
	columnSortKeys = splcarts.cartKeys[12:]

	@scriptHandler.script(gestures=[f"kb:alt+{i}" for i in splcarts.cartKeys[12:]])
	def script_reportTrackColumnSort(self, gesture: inputCore.InputGesture):
		gesture.send()
		fg = api.getForegroundObject()
		if not fg.windowClassName.startswith("TIntroTiming"):
			return
		column = self.columnSortKeys.index(gesture.displayName.split("+")[-1])
		# Get the last child included in list children, not last child as the former is column headers.
		columnHeader = fg.getChild(-2).children[-1].getChild(column).name
		# Up arrow (↑) = ascending, down arrow (↓) = descending
		match columnHeader[0]:
			case "↑":
				direction = translate("{column} (ascending)".format(column=columnHeader.strip("↑↓")))
			case "↓":
				direction = translate("{column} (descending)".format(column=columnHeader.strip("↑↓")))
			case _:
				direction = columnHeader
		ui.message(direction)
