# SPL Studio base services
# An app module and global plugin package for NVDA
# Copyright 2018-2026 Joseph Lee, released under GPL.

# Base services for Studio app module and support modules
# These include Studio API handler, layer commands manager, and base track item class.

from typing import Any
import ctypes
from functools import wraps
import enum
import os
import shutil
import wx
import gui
import ui
import api
import windowUtils
import scriptHandler
import inputCore
import globalVars
from winUser import sendMessage
from logHandler import log
from NVDAObjects import NVDAObject
from NVDAObjects.IAccessible import sysListView32
import addonHandler
from winBindings.user32 import dll as user32

addonHandler.initTranslation()

# Studio API handler
# Studio (local and Remote) uses user32.dll::SendMessage function for data/message exchange
# (SendMessage(HWND, user (1024), wParam (API specific argument), lParam (API message)))
# e.g. SendMessage(HWND, 1024, 0, 1 (quit Studio)).

# The API handler requires Studio components to define their own API's.
# This is the case for local (original) and Remote Studio.
# Some API messages are the same for local and Remote Studio.
class StudioAPIAvailability(enum.IntEnum):
	NOAPI = 0  # No API, screen traversal is required
	LOCALAPI = 1  # Local (original) Studio
	REMOTEAPI = 2  # Remote Studio


# Record window handles for local and Remote Studio for use from API handlers.
_SPLWindowHandles: dict[str, int | None] = {}

# Various Studio API/IPC tags (unless noted otherwise, tags apply to local and Remote Studio;
# source: Studio API documentation for developers).
SPLVersion = 2
SPLRestoreFromTNA = 3
SPLPlay = 12
SPLStop = 13
SPLNextTrack = 14
SPLPause = 15
SPLAutomate = 16
SPLMic = 17
SPLLineIn = 18
SPLCartPlayer = 19  # Local Studio
SPLPlaylistHourDuration = 27
SPLFileDuration = 30  # Local Studio
SPLLibraryScanCount = 32  # Local Studio
SPLCartPlaybackTime = 34  # Local Studio
SPLListenerCount = 35  # Local Studio
SPLMetadataStreaming = 36  #Local Studio
SPLVoiceTrackPlaybackTime = 37  # Local Studio
SPLStatusInfo = 39
SPLTrackPlaybackStatus = 104
SPLCurTrackPlaybackTime = 105
SPLSelectTrack = 121
SPLTrackCount = 124  # Local Studio
SPLTrackFilename = 211

# Check if Studio itself is running.
# This is to make sure custom commands for SPL Assistant commands
# and other app module gestures display appropriate error messages.
# Some checks will need to omit message output.
def studioIsRunning(justChecking: bool = False, splComponent: str = "splstudio") -> bool:
	# Keep the boolean flag handy because of message output.
	hwnd = _SPLWindowHandles.get(splComponent)
	isStudioAlive = (hwnd is not None and hwnd == user32.FindWindowW(splComponent, None)) or (
		hwnd is None and user32.FindWindowW(splComponent, None) != 0
	)
	if not isStudioAlive:
		log.debug(f"SPL: Studio ({splComponent}) is not alive")
		if not justChecking:
			# Translators: A message informing users that Studio is not running so certain commands will not work.
			ui.message(_("Studio main window not found"))
	return isStudioAlive


# Set Studio window handle to the given value so the handle itself can remain private.
def setStudioWindowHandle(hwnd: int | None, splComponent: str = "splstudio") -> None:
	if hwnd:
		_SPLWindowHandles[splComponent] = hwnd
	else:
		# When an expired demo version starts, Studio window handle would not be defined.
		_SPLWindowHandles.pop(splComponent, None)


# Use SPL Studio API to obtain needed values.
# A thin wrapper around user32.SendMessage function with Studio handle and WM_USER supplied.
# #45: returns whatever result SendMessage function says.
# If NVDA is in debug mode, print arg, command and other values if accompanied by "--spl-apidebug" option.
# Strengthen this by checking for the handle once more.
# #92: SendMessage function returns something from anything (including from dead window handles),
# so really make sure Studio window handle is alive.
def studioAPI(arg: int, command: int, splComponent: str = "splstudio") -> int | None:
	if not studioIsRunning(justChecking=True, splComponent=splComponent):
		return None
	# Global plugin can also call this function with no Studio window handle value defined.
	# The global plugin can call API for any SPL component that supports API calls.
	hwnd = _SPLWindowHandles.get(splComponent)
	if hwnd is None:
		hwnd = user32.FindWindowW(splComponent, None)
		_SPLWindowHandles[splComponent] = hwnd
	if (studioAPIDebug := "--spl-apidebug" in globalVars.unknownAppArgs):
		log.debug(f"SPL: Studio API wParem is {arg}, lParem is {command}")
	val = sendMessage(hwnd, 1024, arg, command)
	# 64-bit NVDA: Studio API results max out at 32 bits.
	# Is the most significant bit set to 1 (signed integer but NVDA says unsigned)?
	# This results in 32-bit overflow or erroneous messages when a negative integer is expected.
	if val >= 0x80000000:
		# Convert the value into a signed 32-bit integer.
		val = ctypes.c_int32(val).value
	if studioAPIDebug:
		log.debug(f"SPL: Studio API result is {val}")
	# SendMessage function might be stuck while Studio exits, resulting in NULL window handle.
	if not user32.FindWindowW(splComponent, None):
		val = None
		log.debug("Studio window is gone, Studio API result is None")
	return val


# Select a track upon request.
def selectTrack(trackIndex: int) -> None:
	studioAPI(-1, SPLSelectTrack)
	log.debug(f"SPL: selecting track index {trackIndex}")
	studioAPI(trackIndex, SPLSelectTrack)


# Switch focus to SPL Studio window from anywhere.
def focusToSPLWindow(studioWindowChecked: bool = False) -> None:
	# Don't do anything if we're already focus on SPL Studio.
	# Only check if the caller did not check focused object first.
	if not studioWindowChecked and "splstudio" in api.getForegroundObject().appModule.appName:
		return
	# SPLRestoreFromTNA, introduced in 6.21, will restore studio window from the TNA.
	# If it's not minimized to TNA, nothing happens.
	# After restoring if needed, the normal logic can take place.
	if (studioVersion := studioAPI(0, SPLVersion)) is not None and studioVersion >= 621:
		studioAPI(0, SPLRestoreFromTNA)
	try:
		studioWindow = windowUtils.findDescendantWindow(
			api.getDesktopObject().windowHandle, visible=True, className="TStudioForm"
		)
		user32.SetForegroundWindow(studioWindow)
	except LookupError:
		# Translators: presented when SPL Studio window is minimized.
		ui.message(_("SPL Studio is minimized to system tray."))


# Layer commands manager, including the wrapped "finally" function (source: Tyler Spivey's code).
# Other parts of layered commands include low error tone playback and getScript methods (source: Tyler Spivey).
# Type hinted as "Any" because arguments are methods (including the inner wrapped function).
def finally_(func: Any, final: Any):
	"""Calls final after func, even if it fails."""

	def wrap(f: Any):
		@wraps(f)
		def new(*args, **kwargs):
			try:
				func(*args, **kwargs)
			finally:
				final()

		return new

	return wrap(final)


# SPL Playlist item (SPL add-on base object)
# #65: this base class represents track items
# across StationPlaylist suites such as Studio, Creator and Track Tool.
class SPLTrackItem(sysListView32.ListItem):
	"""An abstract class representing track items across SPL suite of applications
	including Studio, Creator, Track Tool, and Remote VT.
	This base class provides common properties, scripts, and methods such as Columns Explorer and others.
	Subclasses should provide custom routines for various attributes, including global ones to suit their needs.

	Each subclass, housed in app modules, is named after the app module name where tracks are encountered,
	such as SPLStudioTrackItem for Studio.
	Subclasses of module-specific subclasses are named after SPL version, for example
	SPL510TrackItem for studio 5.10 if version-specific handling is required.
	Classes representing different parts of an app are given descriptive names such as
	StudioPlaylistViewerItem for tracks found in Studio's Playlist Viewer (main window).
	"""

	@scriptHandler.script(
		description=_(
			# Translators: input help mode message for column explorer commands.
			"Pressing once announces data for a track column, "
			"pressing twice will present column data in a browse mode window"
		),
		# Script decorator can take in a list of gestures, thus take advantage of it.
		gestures=[f"kb:control+nvda+{i}" for i in range(10)],
		category=_("StationPlaylist"),
		speakOnDemand=True,
	)
	def script_columnExplorer(self, gesture: inputCore.InputGesture):
		# Due to the below formula, columns explorer will be restricted to number commands.
		columnPos = int(gesture.displayName.split("+")[-1])
		if columnPos == 0:
			columnPos = 10
		# #115: do not proceed if parent list reports less than 10 columns.
		if columnPos > self.parent.columnCount:
			log.debug(f"SPL: column {columnPos} is out of range for this item")
			# Translators: Presented when column is out of range.
			ui.message(_("Column {columnPosition} not found").format(columnPosition=columnPos))
			return
		columnPos -= 1
		header = None
		# Search for the correct column (child object) based on the header from explore columns list.
		# Because of this, track items must expose individual columns as child objects.
		if hasattr(self, "exploreColumns"):
			# Sometimes, odd Unicode characters such as up arrow (↑) are present.
			# This is seen when items are sorted by columns in ascending and descending order.
			columnHeaders = [child.columnHeaderText.strip("↑↓") for child in self.children]
			header = self.exploreColumns[columnPos]
			# Consult more concrete track item classes about column header changes shown on screen.
			if hasattr(self, "updateColumnHeader"):
				header = self.updateColumnHeader(header)
			if header not in columnHeaders:
				# Translators: Presented when a specific column header is not found.
				ui.message(_("{headerText} not found").format(headerText=header))
				return
			columnPos = columnHeaders.index(header)
		column = self.getChild(columnPos)
		columnContent = column.name
		if header is None:
			header = column.columnHeaderText
		# Empty string (or None) is column content, so make no distinction.
		# However, if column content is None (seen when NVDA restarts while focused on a track item),
		# None will become an empty string ("").
		if columnContent is None:
			columnContent = ""
		columnData = f"{header}: {columnContent}"
		# #61: pressed once will announce column data, twice will present it in a browse mode window.
		if scriptHandler.getLastScriptRepeatCount() == 0:
			ui.message(columnData)
		else:
			# Translators: Title of the column data window.
			ui.browseableMessage(columnData, title=_("Track data"), closeButton=True)

	@scriptHandler.script(
		# Translators: input help mode message for columns viewer command.
		description=_("Presents data for all columns in the currently selected track"),
		gesture="kb:control+NVDA+-",
		category=_("StationPlaylist"),
	)
	def script_trackColumnsViewer(self, gesture: inputCore.InputGesture):
		# Fetch column headers and texts from child columns,
		# meaning columns viewer will reflect visual display order.
		columnContents = [
			"{}: {}".format(
				# Strip arrow characters from column header text if columns are sorted.
				column.columnHeaderText.strip("↑↓"), column.name if column.name is not None else ""
			) for column in self.children
		]
		# Translators: Title of the column data window.
		ui.browseableMessage("\n".join(columnContents), title=_("Track data"), closeButton=True)

	# A friendly way to report track position via location text.
	def _get_locationText(self):
		# Translators: location text for a playlist item (example: item 1 of 10).
		return _("Item {current} of {total}").format(
			current=self.IAccessibleChildID, total=self.parent.rowCount
		)

# Use screen location to retrieve labels.
# This is most effective when the object label is to the left of the unlabeled control.
def screenLabelForUnlabeledControl(obj: NVDAObject) -> str | None:
	labelObj = api.getDesktopObject().objectFromPoint(
		obj.location[0] - 8,  # To the left of the unlabeled control
		obj.location[1] + 8  # Try to place the "cursor" inside the label object
	)
	return labelObj.name if labelObj else None

# List of window class names for unlabeled controls.
unlabeledControlsWindowClassNames: list[str] = [
	"TEdit",
	"TComboBox",
	"TTntEdit.UnicodeClass",
	"TTntComboBox.UnicodeClass",
	"TMemo",
	"TSpinEditMS",
	"TDateTimePicker",
	"TTrackBar"
]

# Detect and label controls based on foreground window class name passed in.
# This is so that different SPL apps can specify the window classes they are interested in.
def useScreenLabelForUnlabeledObject(
	obj: NVDAObject,
	foregroundWindowClassNames: list[str]
) -> bool:
	if obj.windowClassName not in unlabeledControlsWindowClassNames:
		return False
	# Traverse ancestors because fetching foreground object can be unreliable.
	while obj and obj.windowClassName not in foregroundWindowClassNames:
		obj = obj.parent
	return obj is not None

# There are unlabeled controls throughout the SPL suite.
# Thankfully, labels for most of them are to the left of these controls.
# Thus, the following overlay behavior class will add labels to controls via screen location lookup.
class SPLUnlabeledControl(NVDAObject):
	def _get_name(self):
		return screenLabelForUnlabeledControl(self)

	def _get_value(self):
		# For time pickers, window text shows control value.
		return self.windowText if self.windowClassName == "TDateTimePicker" else super().value

# #188 (temporary): store add-on files and data in "stationPlaylist" folder inside the user config folder.
# Stage 1 (26.12): copy file (preserve path compatibility with 26.07.x); stage 2 (27.01): move file.
def relocateSPLFile(filename: str) -> None:
	# Do not write anything in secure mode.
	if globalVars.appArgs.secure:
		return
	splFolder = os.path.join(globalVars.appArgs.configPath, "stationPlaylist")
	newSPLFilePath = os.path.join(splFolder, filename)
	if os.path.isfile(newSPLFilePath):
		return
	legacySPLFilePath = os.path.join(globalVars.appArgs.configPath, filename)
	try:
		# The "stationPlaylist" folder may not exist yet, causing copy and save operations to fail.
		os.makedirs(splFolder, exist_ok=True)
		if os.path.isfile(legacySPLFilePath):
			shutil.copy2(legacySPLFilePath, newSPLFilePath)
	except OSError:
		log.warning(f"SPL: could not relocate {filename}", exc_info=True)
		wx.CallAfter(
			gui.messageBox,
			# Translators: Message displayed if an add-on file such as settings data
			# could not be copied to the "stationPlaylist" folder.
			# {fileName} is the name of the file, {folder} is the destination folder.
			_(
				"Could not copy {fileName} to {folder}. Add-on settings stored in this file may not be loaded."
			).format(fileName=filename, folder=splFolder),
			# Translators: Title of the dialog shown if an add-on file could not be copied.
			_("SPL add-on file copy error"),
			wx.OK | wx.ICON_ERROR,
		)
