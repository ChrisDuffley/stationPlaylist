# Part of stationPlaylist add-on for NVDA
# Copyright 2026-2027 Marco Steinebach <studio@windyradio.de>, released under GPL.

# Provides a dialog to easily create command-break notes for studio and creator.
# Uses breakNotes.json to save the breakNotes itself and
# helpTexts.txt for the corresponding help texts.

import re
from dataclasses import dataclass
from enum import Enum


class bnType(Enum):
	noParm = "noParm"
	file = "file"
	dir = "dir"
	typeAndDir = "typeAndDir"
	typeAndFile = "typeAndFile"
	number = "number"
	onOff = "onOff"
	special = "special"
	menu = "menu"
	text = "text"


@dataclass
class BreakNoteElement:
	ID: int
	name: str
	type: bnType
	helpText: str
	code: str
	isFavorite: bool = False
	isLastSelected: bool = False
	value: int | str | tuple[str, str] | None = None
	position: str = ""
	minimum: int | float | None = None
	maximum: int | float | None = None
	kind: str = ""
	unit: str = ""
	allowEmpty: bool = False
	menuItems: tuple[str, ...] = ()
	isConcurrent: bool = False
	textInPlaylist: str = ""
	textValues: tuple[str, ...] = ()
	duration: str = ""
	version: str = ""

	def isAvailableInVersion(self, productVersion: str) -> bool:
		"""Return whether this break note is supported by the running application."""
		if not self.version:
			return True
		currentParts = parseVersion(productVersion)
		requiredParts = parseVersion(self.version)
		partCount = max(len(currentParts), len(requiredParts))
		return currentParts + (0,) * (partCount - len(currentParts)) >= requiredParts + (0,) * (
			partCount - len(requiredParts)
		)


DIR_FILE_TYPES = (
	("Songs", "0"),
	("Spots", "1"),
	("Jingles", "2"),
	("Commercials", "5"),
	("Voice Intros", "7"),
	("Voice Outros", "8"),
)
PLAYER_NAMES = (
	"Main Player",
	"Voice Track Player",
	"Cart Player 1",
	"Cart Player 2",
	"Microphone",
	"Line Output",
	"Mixer",
	"Monitor Output",
)
NUMBER_PATTERN = re.compile(r"^[+-]?(?:\d+\.?\d*|\.\d+)$")
VERSION_PATTERN = re.compile(r"^\d+(?:\.\d+)*$")
CART_TYPES = (
	("Main cart", "M"),
	("Shift cart", "S"),
	("Control cart", "C"),
	("Alt cart", "A"),
)
CART_NAMES = tuple(
	[f"F{index} -" for index in range(1, 13)]
	+ [f"{index} -" for index in range(1, 10)]
	+ ["0 -", "- -", "= -"]
)


def parseVersion(version: str) -> tuple[int, ...]:
	if not VERSION_PATTERN.fullmatch(version):
		raise ValueError(f"Invalid version: {version!r}.")
	return tuple(int(part) for part in version.split("."))
