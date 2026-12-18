# SPL Studio metadata streaming manager
# An app module and global plugin package for NVDA
# Copyright 2015-2027 Joseph Lee, released under GPL.
# Metadata and encoders management, including connection, announcement and so on.
# Formerly splmisc module housing miscellaneous services and interfaces (renamed to splmetadata in 2026)
# Split from config module in 2015.

# Python 3.15/NVDA 2027.1 (compatibility with 3.14 and earlier): list lazily importable modules
__lazy_modules__ = [
	"appModules.splcommon",  # SPL common services
]

import os
import threading
import weakref

import addonHandler
import api
import globalVars
import gui
import nvwave
import queueHandler
import speech
import ui
import wx
from gui.nvdaControls import CustomCheckListBox

from ..splcommon import splactions, splbase, splconfig, splconfui

addonHandler.initTranslation()


# Gather streaming flags into a list.
# Raise runtime error if list is nothing
# (thankfully the splbase's StudioAPI will return None if Studio handle is not found).
def metadataList() -> list[int | None]:
	metadata = [splbase.studioAPI(pos, splbase.SPLMetadataStreaming) for pos in range(5)]
	# Make sure None is not included in metadata list, otherwise it results in no metadata data for streams.
	# This could happen if Studio dies while retrieving metadata list with some items returning None.
	if None in metadata:
		raise RuntimeError("Studio handle not found, no metadata list to return")
	return metadata


# Metadata server connector, to be utilized from many modules.
# Servers refer to a list of connection flags to pass to Studio API,
# and if not present, will be pulled from add-on settings.
def metadataConnector(servers: list[bool] | None = None) -> None:
	if servers is None:
		servers = splconfig.SPLConfig["MetadataStreaming"]["MetadataEnabled"]
	for url in range(5):
		dataLo = 0x00010000 if servers[url] else 0xFFFF0000
		splbase.studioAPI(dataLo | url, splbase.SPLMetadataStreaming)


# Metadata status formatter (say something if Studio handle is not found).
def metadataStatus() -> str:
	try:
		streams = metadataList()
	except RuntimeError:
		# Translators: presented when metadata streaming status cannot be obtained.
		return _("Cannot obtain metadata streaming status information")
	# DSP is treated specially.
	# Remove it from the streams list early so only URL's can be checked later.
	dsp = streams.pop(0)
	# Unless all URL's are streaming, use of any function is faster as it returns True
	# whenever anything inside streams list is set to 1.
	if not any(streams):
		if not dsp:
			# Translators: Status message for metadata streaming.
			return _("No metadata streaming URL's defined")
		else:
			# Translators: Status message for metadata streaming.
			return _("Metadata streaming configured for DSP encoder")
	# For others, a simple enumeration will do.
	streamCount = [str(pos) for pos, stream in enumerate(streams, start=1) if stream]
	if len(streamCount) == 1:
		if dsp:
			# Translators: Status message for metadata streaming.
			return _("Metadata streaming configured for DSP encoder and URL {URL}").format(URL=streamCount[0])
		else:
			# Translators: Status message for metadata streaming.
			return _("Metadata streaming configured for URL {URL}").format(URL=streamCount[0])
	else:
		# Prepare URL list string early.
		urls = ", ".join(streamCount)
		if dsp:
			# Translators: Status message for metadata streaming.
			return _("Metadata streaming configured for DSP encoder and URL's {URL}").format(URL=urls)
		else:
			# Translators: Status message for metadata streaming.
			return _("Metadata streaming configured for URL's {URL}").format(URL=urls)


# Handle a case where instant profile switch occurs twice within the switch time-out.
_earlyMetadataAnnouncer: threading.Timer | None = None


# Internal metadata status announcer.
# The idea is to pause for a while and announce the status message and playing the accompanying wave file.
# This is necessary in order to allow extension points to work correctly
# and to not hold up other registered action handlers.
# A special startup flag will be used so other text sequences will not be cut off.
def _metadataAnnouncerInternal(status: str, startup: bool = False) -> None:
	if not startup:
		speech.cancelSpeech()
	queueHandler.queueFunction(queueHandler.eventQueue, ui.message, status)
	nvwave.playWaveFile(os.path.join(os.path.dirname(__file__), "..", "sounds", "SPL_Metadata.wav"))
	# #51: close link to metadata announcer thread when finished.
	global _earlyMetadataAnnouncer
	_earlyMetadataAnnouncer = None


def _earlyMetadataAnnouncerInternal(status: str, startup: bool = False) -> None:
	global _earlyMetadataAnnouncer
	if _earlyMetadataAnnouncer is not None:
		_earlyMetadataAnnouncer.cancel()
		_earlyMetadataAnnouncer = None
	_earlyMetadataAnnouncer = threading.Timer(
		2, _metadataAnnouncerInternal, args=[status], kwargs={"startup": startup}
	)
	_earlyMetadataAnnouncer.start()


# Delay the action handler if Studio handle is not found.
_delayMetadataAction = False


# Announce and connect to metadata streams at Studio startup.
def startupMetadataReminder(startupEvent: threading.Event) -> None:
	global _delayMetadataAction
	if splconfig.SPLConfig["General"]["MetadataReminder"] == "startup" or _delayMetadataAction:
		_delayMetadataAction = False
		# If told to remind and connect, metadata streaming will be enabled at this time
		# (call the metadata connector).
		metadataConnector()
		# #40: call the internal metadata announcer in order to not hold up action handler queue.
		# #82: wait until Studio window shows up (foreground or background) for the first time.
		# #83: if NVDA restarts while Studio is running and foreground window is
		# something other than playlist viewer, the below method won't work at all.
		# Thankfully, NVDA's notion of foreground window depends on a global variable,
		# and if it is not set, this is a restart with Studio running, so just announce it.
		if api.getForegroundObject() is not None:
			startupEvent.wait()
		_earlyMetadataAnnouncerInternal(metadataStatus(), startup=True)


# Connect and/or announce metadata status when broadcast profile switching occurs.
# The config dialog active flag is only invoked when being notified while add-on settings dialog is focused.
# Settings reset flag is used to prevent metadata server connection
# when settings are reloaded from disk or reset to defaults.
def metadata_actionProfileSwitched(configDialogActive: bool = False, settingsReset: bool = False) -> None:
	# Only connect if add-on settings is active in order to avoid wasting thread running time.
	if configDialogActive:
		metadataConnector(servers=splconfig.SPLConfig["MetadataStreaming"]["MetadataEnabled"])
		return
	global _delayMetadataAction
	# Ordinarily, errors would have been dealt with, but Action.notify will catch errors and log messages.
	# #40: the only possible error is if Studio handle is invalid, which won't be the case,
	# otherwise no point handling this action.
	# #49: no, don't announce this if the app module is told to announce metadata status at startup only.
	if splconfig.SPLConfig["General"]["MetadataReminder"] == "instant":
		# If told to remind and connect, metadata streaming will be enabled at this time.
		# Ask the handle finder to return to this place if Studio isn't ready.
		# This is typically the case when launching Studio
		# and profile switch occurs while demo registration screen is up.
		if not splbase.studioIsRunning(justChecking=True):
			_delayMetadataAction = True
			return
		if not settingsReset:
			metadataConnector()
		# #47: call the internal announcer via wx.CallLater
		# in order to not hold up action handler queue.
		# #51: wx.CallLater isn't enough - there must be ability to cancel it.
		_earlyMetadataAnnouncerInternal(metadataStatus())


# The only job of this action handler is to call profile switch handler above with special flags.
def metadata_actionSettingsReset(factoryDefaults: bool = False) -> None:
	metadata_actionProfileSwitched(settingsReset=True)

# Quickly configure metadata streaming settings and optionally save it to the active broadcast profile.
# The add-on settings UI is used for formal configuratoin )(save settings) including startup notificatoin.
class MetadataStreamingDialog(wx.Dialog):
	@classmethod
	def _instance(cls):
		return None

	def __new__(cls, *args, **kwargs):
		# Make this a singleton and prompt an error dialog if it isn't.
		if splconfui.configDialogOpened():
			raise RuntimeError("An instance of metadata streaming dialog is opened")
		instance = MetadataStreamingDialog._instance()
		if instance is None:
			return super().__new__(cls, *args, **kwargs)
		return instance

	def __init__(self, parent: gui.MainFrame):
		if MetadataStreamingDialog._instance() is not None:
			return
		# Use a weakref so the instance can die.
		MetadataStreamingDialog._instance = weakref.ref(self)

		# Translators: Title of a dialog to configure metadata streaming status
		# for DSP encoder and four additional URL's.
		super().__init__(parent, title=_("Metadata streaming options"))
		mainSizer = wx.BoxSizer(wx.VERTICAL)
		metadataSizerHelper = gui.guiHelper.BoxSizerHelper(self, orientation=wx.VERTICAL)
		splactions.SPLActionAppTerminating.register(self.onAppTerminate)

		# Translators: dialog description for metadata streaming options dialog.
		labelText = _("Check to enable metadata streaming, uncheck to disable.")
		metadataSizerHelper.addItem(wx.StaticText(self, label=labelText))

		streams = [splbase.studioAPI(pos, splbase.SPLMetadataStreaming) for pos in range(5)]
		self.checkedStreams = metadataSizerHelper.addLabeledControl(
			# Translators: the label for a setting in SPL add-on settings
			# to configure streaming status for metadata streams.
			_("&Stream:"),
			CustomCheckListBox,
			choices=splconfui.metadataStreamLabels,
		)
		for stream in range(5):
			self.checkedStreams.Check(stream, check=streams[stream])
		self.checkedStreams.SetSelection(0)

		# Translators: A checkbox to let metadata streaming status
		# be applied to the currently active broadcast profile.
		applyLabel = _("&Apply streaming changes to the selected profile")
		self.applyCheckbox = metadataSizerHelper.addItem(wx.CheckBox(self, label=applyLabel))
		self.applyCheckbox.SetValue(True)
		# Security: no, apply to config checkbox should be disabled in secure mode.
		# Although metadata streaming settings may appear to be saved, it is ultimately discarded in the end.
		if globalVars.appArgs.secure:
			self.applyCheckbox.Disable()

		metadataSizerHelper.addDialogDismissButtons(wx.OK | wx.CANCEL, separated=True)
		self.Bind(wx.EVT_BUTTON, self.onOk, id=wx.ID_OK)
		self.Bind(wx.EVT_BUTTON, self.onCancel, id=wx.ID_CANCEL)
		mainSizer.Add(metadataSizerHelper.sizer, border=gui.guiHelper.BORDER_FOR_DIALOGS, flag=wx.ALL)
		mainSizer.Fit(self)
		self.Sizer = mainSizer
		self.checkedStreams.SetFocus()
		self.CenterOnScreen()
		splconfui.setConfigDialogOpened(True)

	def onOk(self, evt: wx.CommandEvent):
		# Prepare checkbox values first for various reasons.
		# #76: traverse check list box and build boolean list accordingly.
		metadataEnabled = [self.checkedStreams.IsChecked(url) for url in range(5)]
		for url in range(5):
			dataLo = 0x00010000 if metadataEnabled[url] else 0xFFFF0000
			splbase.studioAPI(dataLo | url, splbase.SPLMetadataStreaming)
		# Store just toggled settings to profile if told to do so.
		if self.applyCheckbox.Value:
			splconfig.SPLConfig["MetadataStreaming"]["MetadataEnabled"] = metadataEnabled
		self.Destroy()
		splconfui.setConfigDialogOpened(False)

	def onCancel(self, evt: wx.CommandEvent):
		self.Destroy()
		splconfui.setConfigDialogOpened(False)

	def onAppTerminate(self):
		self.onCancel(None)
