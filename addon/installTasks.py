# StationPlaylist add-on installation tasks
# Copyright 2015-2027 Joseph Lee, released under GPL.

# Provides needed routines during add-on installation and removal.
# Partly based on other add-ons, particularly Place Markers by Noelia Martinez (thanks add-on authors).

import os
import shutil

import globalVars


def onInstall():
	# #188 (temporary): remove add-on config files from the top-level config folder (old location).
	# Ruff: no need to check for errors as this is temporary.
	for configFile in ["splstudio.ini", "splencoders.ini", "spltrackcomments.json"]:
		try:
			os.remove(os.path.join(globalVars.appArgs.configPath, configFile))
		except Exception:  # noqa
			pass
	profiles = os.path.join(os.path.dirname(__file__), "..", "stationPlaylist", "profiles")
	# Import old profiles.
	if os.path.exists(profiles):
		newProfiles = os.path.join(os.path.dirname(__file__), "profiles")
		try:
			shutil.copytree(profiles, newProfiles)
		except OSError:
			pass
