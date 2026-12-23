"""Finder layout for the Gearshift drag-to-install disk image."""

format = "UDZO"
files = ["dist/Gearshift.app"]
symlinks = {"Applications": "/Applications"}

background = "builtin-arrow"
window_rect = ((100, 100), (640, 280))
icon_size = 112
grid_spacing = 80
icon_locations = {"Gearshift.app": (140, 120), "Applications": (500, 120)}
