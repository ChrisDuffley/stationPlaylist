# StationPlaylist Recorder
# An app module and global plugin package for NVDA
# Copyright 2026-2027 Joseph Lee, released under GPL.

# Basic support for StationPlaylist Recorder.

# Python 3.15/NVDA 2027.1 (compatibility with 3.14 and earlier): list lazily importable modules
__lazy_modules__ = [
	"appModules.splcommon",  # SPL common services
]

import appModuleHandler
from NVDAObjects import NVDAObject

from .splcommon import splbase


class AppModule(appModuleHandler.AppModule):
	def chooseNVDAObjectOverlayClasses(self, obj: NVDAObject, clsList: list[NVDAObject]) -> None:
		# Detect unlabeled controls whose labels are next to them (written to the screen).
		# Return right after detecting these.
		if splbase.useScreenLabelForUnlabeledObject(
			obj, [
				"TOptionsForm"  # Recorder options
			]
		):
			clsList.insert(0, splbase.SPLUnlabeledControl)
