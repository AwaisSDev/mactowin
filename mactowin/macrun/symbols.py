"""Icons for the symbol names programs ask the system for ("trash", "arrow.clockwise.circle.fill") and
for AppKit's named templates (NSAddTemplate...).

These are mactowin's own simple drawings, made of a few strokes each on a grid of 24 x 24 (y down); they
stand for the same things as the system's symbols without being copies of them. A name's parts build
on each other: "x.circle" is x in a ring, "x.fill" its solid form, "x.badge.plus" x with a small plus,
"x.slash" x struck out.
"""

from __future__ import annotations

import math
from functools import lru_cache
from typing import Dict, List, Optional, Tuple

# L: a line through points; P: a closed outline; F: a filled polygon; C: a ring (x, y, r); D: a disc;
# A: an arc (x, y, r, from, to in degrees, clockwise from the right); R: a rounded box (x, y, w, h, r);
# B: a filled one. "-" before a letter cuts out instead.
GLYPHS: Dict[str, str] = {
    "plus": "L 12,4 12,20; L 4,12 20,12",
    "minus": "L 4,12 20,12",
    "xmark": "L 5,5 19,19; L 19,5 5,19",
    "checkmark": "L 4,13 10,19 20,5",
    "multiply": "L 6,6 18,18; L 18,6 6,18",
    "info": "D 12,5,1.6; L 9,10 12,10 12,19; L 9,19 15,19",
    "questionmark": "A 12,8,4.5,180,400; L 14.8,11.2 12,14 12,16; D 12,19.5,1.5",
    "exclamationmark": "L 12,4 12,14; D 12,19,1.6",
    "ellipsis": "D 5,12,2; D 12,12,2; D 19,12,2",
    "chevron.left": "L 15,4 8,12 15,20",
    "chevron.right": "L 9,4 16,12 9,20",
    "chevron.up": "L 4,15 12,8 20,15",
    "chevron.down": "L 4,9 12,16 20,9",
    "chevron.up.chevron.down": "L 7,9 12,4 17,9; L 7,15 12,20 17,15",
    "arrow.left": "L 21,12 3,12; L 10,5 3,12 10,19",
    "arrow.right": "L 3,12 21,12; L 14,5 21,12 14,19",
    "arrow.up": "L 12,21 12,3; L 5,10 12,3 19,10",
    "arrow.down": "L 12,3 12,21; L 5,14 12,21 19,14",
    "arrow.up.arrow.down": "L 7,20 7,4; L 3,8 7,4 11,8; L 17,4 17,20; L 13,16 17,20 21,16",
    "arrow.clockwise": "A 12,13,8,-20,290; L 20,3 20,10 13,10",
    "arrow.counterclockwise": "A 12,13,8,-110,200; L 4,3 4,10 11,10",
    "arrow.2.circlepath": "A 12,12,8,-160,-20; A 12,12,8,20,160; L 20,4 20,9.5 14.5,9.5; L 4,20 4,14.5 9.5,14.5",
    "arrow.down.right.and.arrow.up.left": "L 20,20 13,13; L 13,18 13,13 18,13; L 4,4 11,11; L 11,6 11,11 6,11",
    "arrow.up.left.and.arrow.down.right": "L 10,10 4,4; L 4,10 4,4 10,4; L 14,14 20,20; L 20,14 20,20 14,20",
    "arrow.uturn.left": "L 9,4 4,9 9,14; L 4,9 15,9; A 15,14,5,-90,90; L 15,19 9,19",
    "arrow.uturn.right": "L 15,4 20,9 15,14; L 20,9 9,9; A 9,14,5,90,270; L 9,19 15,19",
    "square.and.arrow.up": "L 12,15 12,3; L 8,7 12,3 16,7; L 8,10 5,10 5,21 19,21 19,10 16,10",
    "square.and.arrow.down": "L 12,3 12,15; L 8,11 12,15 16,11; L 8,8 5,8 5,21 19,21 19,8 16,8",
    "square.and.pencil": "L 13,5 4,5 4,20 19,20 19,11; L 10,14 10.6,11.4 19,3 21,5 12.6,13.4 10,14",
    "circle": "C 12,12,9",
    "nosign": "C 12,12,9; L 5.6,5.6 18.4,18.4",
    "circle.fill": "D 12,12,10",
    "square": "R 4,4,16,16,3",
    "square.fill": "B 3,3,18,18,3",
    "triangle": "P 12,4 21,20 3,20",
    "triangle.fill": "F 12,3 22,21 2,21",
    "diamond": "P 12,3 21,12 12,21 3,12",
    "star": "P 12,3 14.7,9.2 21.4,9.8 16.3,14.2 17.8,20.8 12,17.3 6.2,20.8 7.7,14.2 2.6,9.8 9.3,9.2",
    "star.fill": "F 12,2 15,8.8 22.4,9.4 16.8,14.3 18.5,21.6 12,17.7 5.5,21.6 7.2,14.3 1.6,9.4 9,8.8",
    "heart": "A 8,9,4.6,135,340; A 16,9,4.6,200,405; L 4.8,12.3 12,20.5 19.2,12.3",
    "heart.fill": "D 7.6,8.6,5.2; D 16.4,8.6,5.2; F 3.4,11.6 12,21.5 20.6,11.6 12,6",
    "flag": "L 5,21 5,4; P 5,4 19,4 15.5,8.5 19,13 5,13",
    "flag.fill": "L 5,21 5,4; F 5,3 20,3 16.5,8.5 20,14 5,14",
    "bookmark": "P 6,3 18,3 18,21 12,16 6,21",
    "tag": "P 3,3 11,3 21,13 13,21 3,11; C 7.3,7.3,1",
    "pin": "L 9,3 15,3; L 10,3 10,10; L 14,3 14,10; L 10,10 7,14 17,14 14,10; L 12,14 12,21",
    "paperclip": "L 17,8 9.5,15.5; A 8.6,16.4,3.6,45,225; L 6,13.8 14,5.8; A 16,7.6,2.8,220,400",
    "link": "L 9,15 15,9; L 11,7 14,4; A 16.5,7.5,4.2,-135,45; L 19.5,10.5 17,13; L 13,17 10,20; "
            "A 7.5,16.5,4.2,45,225; L 4.5,13.5 7,11",
    "trash": "L 4,6 20,6; L 9,6 9,3.5 15,3.5 15,6; L 6,6 7,21 17,21 18,6; L 10,10 10.3,17.5; L 14,10 13.7,17.5",
    "trash.fill": "L 4,6 20,6; L 9,6 9,3.5 15,3.5 15,6; F 5,7.5 19,7.5 18,22 6,22; -L 10,11 10.3,18; -L 14,11 13.7,18",
    "folder": "P 3,6 9.5,6 11.5,8.5 21,8.5 21,19.5 3,19.5",
    "folder.fill": "F 2,5 10,5 12,7.5 22,7.5 22,20.5 2,20.5",
    "doc": "P 6,3 14,3 19,8 19,21 6,21; L 14,3 14,8 19,8",
    "doc.fill": "F 5,2 14,2 20,8 20,22 5,22; -L 14,2 14,8 20,8",
    "doc.on.doc": "P 9,7 16,7 20,11 20,21 9,21; L 6,17 4,17 4,3 13,3 15,5",
    "doc.text": "P 6,3 14,3 19,8 19,21 6,21; L 9,12 16,12; L 9,16 16,16",
    "note.text": "R 4,4,16,16,2; L 8,9 16,9; L 8,12.5 16,12.5; L 8,16 13,16",
    "tray": "L 3,13 6,5 18,5 21,13; P 3,13 8.5,13 9.5,16 14.5,16 15.5,13 21,13 21,20 3,20",
    "archivebox": "R 3,4,18,5,1; L 5,9 5,20 19,20 19,9; L 10,13 14,13",
    "envelope": "R 3,5,18,14,2; L 4,7 12,13.5 20,7",
    "printer": "L 7,9 7,3 17,3 17,9; R 3,9,18,8,2; R 7,14,10,7,0.5",
    "magnifyingglass": "C 10.5,10.5,6.5; L 15.5,15.5 21,21",
    "gearshape": "GEAR 12,12,9,6.6; C 12,12,3",
    "gearshape.fill": "GEARF 12,12,10.5,7.6; -D 12,12,3.2",
    "slider.horizontal.3": "L 3,6 21,6; D 9,6,2.4; L 3,12 21,12; D 16,12,2.4; L 3,18 21,18; D 7,18,2.4",
    "wrench": "L 6,18 14,10; A 16.5,7.5,4,30,330; C 5.5,18.5,2",
    "hammer": "L 5,20 13,10; P 9,6 13,3 20,10 17,13 14,9.5 12,10.5",
    "wrench.and.screwdriver": "L 5,5 19,19; A 5,5,2.6,60,390; L 19,5 5,19; L 17,3 21,7",
    "paintbrush": "L 20,3 11,12; F 8,12 12,16 9.5,20.5 3,21 5.5,17",
    "pencil": "P 4,20 5,15.5 16,4.5 19.5,8 8.5,19; L 13.6,7 17,10.4",
    "scissors": "C 6,18,2.6; C 18,18,2.6; L 7.5,16 17,3; L 16.5,16 7,3",
    "eye": "L 2.5,12 6,8 12,6 18,8 21.5,12 18,16 12,18 6,16 2.5,12; D 12,12,3",
    "eye.fill": "F 1.5,12 6,7 12,5 18,7 22.5,12 18,17 12,19 6,17; -C 12,12,3.4",
    "lock": "R 5,11,14,10,2; L 8,11 8,8; A 12,8,4,180,360; L 16,8 16,11",
    "lock.fill": "B 4.5,10.5,15,11,2; L 8,11 8,8; A 12,8,4,180,360; L 16,8 16,11",
    "lock.open": "R 5,11,14,10,2; L 8,11 8,7; A 12,7,4,180,350",
    "key": "C 7.5,12,4; L 11.5,12 21,12 21,16; L 17,12 17,15",
    "shield": "P 12,3 20,6 19,14 12,21 5,14 4,6",
    "bell": "L 5,17 19,17 17,14 17,10; A 12,10,5,180,360; L 7,10 7,14 5,17; L 10.5,20.5 13.5,20.5",
    "megaphone": "P 4,10 8,10 19,5 19,19 8,14 4,14; L 8,14 9.5,20 12,20 11,15.5",
    "speaker.wave.2": "F 3,9 7,9 12,5 12,19 7,15 3,15; A 12,12,4.5,-45,45; A 12,12,8.5,-45,45",
    "speaker": "F 5,9 9,9 14,5 14,19 9,15 5,15",
    "mic": "R 9,3,6,11,3; A 12,11,6.5,0,180; L 12,17.5 12,21",
    "play": "P 7,4 19,12 7,20", "play.fill": "F 6,3 21,12 6,21",
    "pause": "L 9,5 9,19; L 15,5 15,19", "pause.fill": "B 6,4,4.5,16,1; B 13.5,4,4.5,16,1",
    "stop": "R 6,6,12,12,1.5", "stop.fill": "B 5,5,14,14,1.5",
    "forward": "P 3,6 11,12 3,18; P 12,6 20,12 12,18", "backward": "P 21,6 13,12 21,18; P 12,6 4,12 12,18",
    "power": "A 12,13,8,-50,230; L 12,3 12,12",
    "clock": "C 12,12,9; L 12,6.5 12,12 16,14.5",
    "stopwatch": "C 12,13.5,7.5; L 12,9.5 12,13.5; L 10,3 14,3; L 12,3 12,6; L 18,6.5 19.5,8",
    "timer": "A 12,12,9,-60,240; L 12,12 7.5,7.5; L 12,3 12,6",
    "calendar": "R 3,5,18,16,2; L 3,10 21,10; L 8,3 8,6; L 16,3 16,6",
    "globe": "C 12,12,9; L 3,12 21,12; L 12,3 8,8 8,16 12,21; L 12,3 16,8 16,16 12,21",
    "network": "C 12,12,9; L 3,12 21,12; L 12,3 8,8 8,16 12,21; L 12,3 16,8 16,16 12,21",
    "safari": "C 12,12,9; F 16.5,7.5 13.2,13.2 7.5,16.5 10.8,10.8",
    "wifi": "A 12,18,13,-130,-50; A 12,18,8,-130,-50; D 12,18,2",
    "antenna.radiowaves.left.and.right": "D 12,12,2; A 12,12,5,-40,40; A 12,12,5,140,220; A 12,12,9,-40,40; "
                                         "A 12,12,9,140,220",
    "house": "L 3,12 12,4 21,12; L 5.5,10 5.5,20 18.5,20 18.5,10; L 10,20 10,14 14,14 14,20",
    "building.2": "R 4,4,9,17,0.5; R 13,10,7,11,0.5; L 7,8 10,8; L 7,12 10,12; L 7,16 10,16",
    "person": "C 12,8,4; A 12,21,8,180,360; L 4,21 20,21",
    "person.fill": "D 12,7.5,4.8; F 3,22 4,17 8,14 16,14 20,17 21,22",
    "person.2": "C 8.5,8.5,3.3; A 8.5,20,6,180,360; L 2.5,20 14.5,20; A 15.8,8.5,3.3,-120,120; L 17,20 21.5,20 20,16 17,14.3",
    "person.crop.circle": "C 12,12,9; C 12,9.5,3; A 12,20,6,200,340",
    "desktopcomputer": "R 3,4,18,12,1.5; L 12,16 12,20; L 8,20 16,20",
    "laptopcomputer": "R 5,5,14,10,1.5; L 2,18.5 22,18.5",
    "keyboard": "R 2,6,20,12,2; L 6,10 6.1,10; L 10,10 10.1,10; L 14,10 14.1,10; L 18,10 18.1,10; L 8,14 16,14",
    "externaldrive": "R 3,8,18,9,2; L 3,13 21,13; D 17.5,15,0.9",
    "battery.100": "R 2,7,18,10,2.5; B 4,9,14,6,1; L 22,10.5 22,13.5",
    "bolt": "P 13,3 5,13.5 11,13.5 10,21 19,10 12.5,10", "bolt.fill": "F 13.5,2 4,14 11,14 9.5,22 20,9.5 12.5,9.5",
    "tortoise": "A 11,15,7,180,360; L 4,15 18,15; A 20,13,2,180,450; L 7,15 7,19; L 15,15 15,19",
    "hare": "L 4,18 18,18; A 11,17,7,190,340; L 16,12 13,4; L 18,12 17,4; C 18.5,14,2",
    "list.bullet": "D 4.5,6,1.5; L 9,6 21,6; D 4.5,12,1.5; L 9,12 21,12; D 4.5,18,1.5; L 9,18 21,18",
    "line.3.horizontal": "L 3,6 21,6; L 3,12 21,12; L 3,18 21,18",
    "line.3.horizontal.decrease": "L 3,6 21,6; L 7,12 17,12; L 10,18 14,18",
    "square.grid.2x2": "R 4,4,6.5,6.5,1; R 13.5,4,6.5,6.5,1; R 4,13.5,6.5,6.5,1; R 13.5,13.5,6.5,6.5,1",
    "square.grid.3x3": "R 3,3,18,18,1; L 9,3 9,21; L 15,3 15,21; L 3,9 21,9; L 3,15 21,15",
    "square.grid.3x3.fill.square": "R 2.5,2.5,19,19,3; B 6,6,3.2,3.2,0; B 10.4,6,3.2,3.2,0; B 14.8,6,3.2,3.2,0; "
                                   "B 6,10.4,3.2,3.2,0; B 10.4,10.4,3.2,3.2,0; B 14.8,10.4,3.2,3.2,0; "
                                   "B 6,14.8,3.2,3.2,0; B 10.4,14.8,3.2,3.2,0; B 14.8,14.8,3.2,3.2,0",
    "sidebar.left": "R 3,5,18,14,2; L 9,5 9,19; L 5.5,9 6.5,9; L 5.5,12 6.5,12",
    "sidebar.right": "R 3,5,18,14,2; L 15,5 15,19; L 17.5,9 18.5,9; L 17.5,12 18.5,12",
    "macwindow": "R 3,4,18,16,2; L 3,9 21,9; D 6,6.5,0.8; D 8.6,6.5,0.8",
    "chart.bar": "R 4,12,4,8,0.5; R 10,7,4,13,0.5; R 16,3.5,4,16.5,0.5",
    "photo": "R 3,5,18,14,2; C 8,10,1.6; L 4,18 10,12.5 13,15 16,12 20.5,16.5",
    "camera": "L 3,8 7,8 9,5 15,5 17,8 21,8 21,19 3,19 3,8; C 12,13,3.5",
    "text.bubble": "P 3,4 21,4 21,16 11,16 7,20.5 7,16 3,16; L 7,8.5 17,8.5; L 7,12 14,12",
    "bubble.left": "P 3,4 21,4 21,16 11,16 7,20.5 7,16 3,16",
    "bubble.left.and.bubble.right": "P 2,3 15,3 15,12 8,12 5,15 5,12 2,12; L 17.5,8 22,8 22,17 19,17 19,20 16,17 10,17 10,14.5",
    "puzzlepiece": "L 4,8 9,8; A 11,6,2.4,130,410; L 13,8 18,8 18,12; A 20,14,2.4,-140,140; L 18,16 18,21 4,21 4,8",
    "bandage": "P 14.5,3 21,9.5 9.5,21 3,14.5; L 9,8.5 15.5,15; L 8.5,9 15,15.5; D 12,12,0.9",
    "hand.thumbsup": "R 3,11,4,9,0.8; L 7,12 11,4; L 11,4 13,5 12.5,10 20,10 18.5,20 7,19",
    "hand.thumbsdown": "R 3,4,4,9,0.8; L 7,12 11,20; L 11,20 13,19 12.5,14 20,14 18.5,4 7,5",
    "face.smiling": "C 12,12,9; D 9,10,1.1; D 15,10,1.1; A 12,12.5,4.5,20,160",
    "textformat": "L 3,19 8.5,5 14,19; L 5,14.5 12,14.5; C 18,15.5,3.2; L 21.2,12.3 21.2,19",
    "bold": "L 7,4 7,20 13,20; A 13,16,4,-90,90; L 7,12 13,12; L 7,4 12,4; A 12,8,4,-90,90",
    "italic": "L 10,4 17,4; L 7,20 14,20; L 14,4 10,20",
    "underline": "L 7,4 7,11; A 12,11,5,0,180; L 17,11 17,4; L 5,20.5 19,20.5",
    "delete.backward": "P 8,5 21,5 21,19 8,19 2.5,12; L 11.5,9 17.5,15; L 17.5,9 11.5,15",
    "app": "R 3,3,18,18,4.5",
    "finder": "R 3,3,18,18,3; L 8,8 8,10.5; L 16,8 16,10.5; A 12,12,6,30,150; L 13,3 10.5,13 13,13 13,21",
    "command": "R 8,8,8,8,0; A 6,6,2.4,90,360; A 18,6,2.4,180,450; A 18,18,2.4,270,540; A 6,18,2.4,0,270",
    "circle.dashed": "A 12,12,9,0,25; A 12,12,9,45,70; A 12,12,9,90,115; A 12,12,9,135,160; A 12,12,9,180,205; "
                     "A 12,12,9,225,250; A 12,12,9,270,295; A 12,12,9,315,340",
}

ALIASES = {
    "gear": "gearshape", "gearshape.2": "gearshape", "gear.circle": "gearshape.circle", "envelope.open": "envelope",
    "document": "doc", "document.fill": "doc.fill", "doc.plaintext": "doc.text", "doc.richtext": "doc.text",
    "arrow.triangle.2.circlepath": "arrow.2.circlepath", "arrow.trianglehead.2.counterclockwise": "arrow.2.circlepath",
    "arrow.trianglehead.2.clockwise": "arrow.2.circlepath", "arrow.trianglehead.clockwise": "arrow.clockwise",
    "arrow.down.forward.and.arrow.up.backward": "arrow.down.right.and.arrow.up.left",
    "arrow.up.backward.and.arrow.down.forward": "arrow.up.left.and.arrow.down.right",
    "arrow.forward": "arrow.right", "arrow.backward": "arrow.left", "chevron.forward": "chevron.right",
    "chevron.backward": "chevron.left", "xmark.bin": "trash", "document.on.trash": "trash",
    "hand.thumbsdown.hand.thumbsup": "hand.thumbsup", "circlebadge": "circle", "circlebadge.fill": "circle.fill",
    "circlebadge.2": "circle", "circlebadge.2.fill": "circle.fill", "network.slash": "globe.slash",
    "pencil.tip.crop.circle": "pencil.circle", "thumbnail.label": "photo", "applescript": "doc.text",
    "applescript.fill": "doc.fill", "slider.horizontal": "slider.horizontal.3", "list.dash": "list.bullet",
    "text.justify": "line.3.horizontal", "text.alignleft": "line.3.horizontal", "display": "desktopcomputer",
    "internaldrive": "externaldrive", "terminal": "macwindow", "speaker.wave.3": "speaker.wave.2",
    "person.2.fill": "person.2", "sparkles": "star", "bookmark.fill": "bookmark", "ellipsis.bubble": "text.bubble",
    "doc.on.clipboard": "doc.on.doc", "clipboard": "doc.on.doc", "square.on.square": "doc.on.doc",
    "folder.circle": "folder", "arrow.forward.folder": "folder.badge.arrow.right",
    "arrow.down.doc": "doc.badge.arrow.down", "arrow.up.doc": "doc.badge.arrow.up", "lock.shield": "shield",
}

# AppKit's named images: (symbol, whether it is a template, colour)
NAMED = {
    "NSAddTemplate": "plus", "NSRemoveTemplate": "minus", "NSActionTemplate": "gearshape.fill",
    "NSRefreshTemplate": "arrow.clockwise", "NSRefreshFreestandingTemplate": "arrow.clockwise.circle.fill",
    "NSStopProgressTemplate": "xmark", "NSStopProgressFreestandingTemplate": "xmark.circle.fill",
    "NSGoLeftTemplate": "chevron.left", "NSGoRightTemplate": "chevron.right", "NSGoBackTemplate": "chevron.left",
    "NSGoForwardTemplate": "chevron.right", "NSLeftFacingTriangleTemplate": "chevron.left",
    "NSRightFacingTriangleTemplate": "chevron.right", "NSMenuOnStateTemplate": "checkmark",
    "NSMenuCheckmark": "checkmark", "NSMenuMixedState": "minus", "NSMenuMixedStateTemplate": "minus",
    "NSShareTemplate": "square.and.arrow.up", "NSLockLockedTemplate": "lock.fill", "NSLockUnlockedTemplate": "lock.open",
    "NSFollowLinkFreestandingTemplate": "arrow.right.circle.fill", "NSRevealFreestandingTemplate":
    "magnifyingglass.circle.fill", "NSInvalidDataFreestandingTemplate": "exclamationmark.triangle.fill",
    "NSQuickLookTemplate": "eye.fill", "NSBookmarksTemplate": "bookmark", "NSSmartBadgeTemplate": "gearshape.fill",
    "NSTouchBarAddTemplate": "plus", "NSListViewTemplate": "line.3.horizontal", "NSIconViewTemplate": "square.grid.2x2",
    "NSColumnViewTemplate": "sidebar.left", "NSFlowViewTemplate": "photo", "NSPathTemplate": "folder",
    "NSEnterFullScreenTemplate": "arrow.up.left.and.arrow.down.right",
    "NSExitFullScreenTemplate": "arrow.down.right.and.arrow.up.left", "NSHomeTemplate": "house",
    "NSBluetoothTemplate": "antenna.radiowaves.left.and.right", "NSCaution": "exclamationmark.triangle.fill",
    "NSInfo": "info.circle.fill", "NSFolder": "folder.fill", "NSUser": "person.fill", "NSUserGuest": "person.fill",
    "NSUserGroup": "person.2", "NSEveryone": "person.2", "NSUserAccounts": "person.2", "NSNetwork": "globe",
    "NSAdvanced": "gearshape.fill", "NSPreferencesGeneral": "slider.horizontal.3", "NSComputer": "desktopcomputer",
    "NSTrashEmpty": "trash", "NSTrashFull": "trash.fill", "NSStatusAvailable": "circle.fill",
    "NSStatusPartiallyAvailable": "circle.fill", "NSStatusUnavailable": "circle.fill", "NSStatusNone": "circle",
    "NSColorPanel": "paintbrush", "NSFontPanel": "textformat", "NSMultipleDocuments": "doc.on.doc",
    "NSBonjour": "antenna.radiowaves.left.and.right", "NSMobileMe": "globe", "NSDotMac": "globe",
}
COLORS = {"NSCaution": (0.98, 0.75, 0.1), "NSInfo": (0.1, 0.48, 1.0), "NSFolder": (0.36, 0.7, 0.95),
          "NSStatusAvailable": (0.2, 0.78, 0.35), "NSStatusPartiallyAvailable": (1.0, 0.75, 0.1),
          "NSStatusUnavailable": (0.95, 0.25, 0.2), "NSStatusNone": (0.6, 0.6, 0.6), "NSNetwork": (0.2, 0.45, 0.85),
          "NSAdvanced": (0.45, 0.45, 0.48), "NSPreferencesGeneral": (0.4, 0.4, 0.44), "NSUser": (0.45, 0.5, 0.6),
          "NSUserGuest": (0.6, 0.6, 0.65), "NSEveryone": (0.45, 0.5, 0.6), "NSUserGroup": (0.45, 0.5, 0.6),
          "NSUserAccounts": (0.45, 0.5, 0.6), "NSComputer": (0.4, 0.4, 0.44), "NSTrashEmpty": (0.5, 0.5, 0.55),
          "NSTrashFull": (0.5, 0.5, 0.55), "NSColorPanel": (0.8, 0.35, 0.6), "NSFontPanel": (0.3, 0.3, 0.35),
          "NSMultipleDocuments": (0.5, 0.5, 0.55)}
WIDTH = 1.9                                               # a stroke's, on the grid

Shape = Tuple[bool, list]                                 # (cuts out, polygons filled where they wind)


# ======================================================================= from names to shapes

def _arc(x, y, r, a, b) -> list:
    n = max(6, int(abs(b - a) / 9))
    return [(x + r * math.cos(math.radians(a + (b - a) * i / n)), y + r * math.sin(math.radians(a + (b - a) * i / n)))
            for i in range(n + 1)]


def _box(x, y, w, h, r) -> list:
    if r <= 0:
        return [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
    return _arc(x + w - r, y + r, r, -90, 0) + _arc(x + w - r, y + h - r, r, 0, 90) + \
        _arc(x + r, y + h - r, r, 90, 180) + _arc(x + r, y + r, r, 180, 270)


def _gear(x, y, outer, inner) -> list:
    out = []
    for i in range(8):
        a = math.radians(45 * i)
        for da, r in ((-0.27, inner), (-0.17, outer), (0.17, outer), (0.27, inner)):
            out.append((x + r * math.cos(a + da), y + r * math.sin(a + da)))
    return out


def _parse(text: str, width: float) -> List[Shape]:
    from .graphics import outline

    shapes: List[Shape] = []
    for part in text.split(";"):
        words = part.split()
        if not words:
            continue
        cut, kind = words[0].startswith("-"), words[0].lstrip("-")
        numbers = [float(n) for w in words[1:] for n in w.split(",") if n and n != "A"]
        points = list(zip(numbers[::2], numbers[1::2]))
        if kind in ("C", "D"):
            points = _arc(*numbers, 0, 360)[:-1]
        elif kind == "A":
            points = _arc(*numbers)
        elif kind in ("R", "B"):
            points = _box(*numbers)
        elif kind.startswith("GEAR"):
            points = _gear(*numbers)
        if kind in ("F", "D", "B", "GEARF"):
            shapes.append((cut, [points]))
        else:
            shapes.append((cut, outline([(points, kind not in ("L", "A"))], width + (0.8 if cut else 0.0), 1, 1, 10.0)))
    return shapes


def _scaled(shapes: List[Shape], k: float, dx: float, dy: float, cut: bool = False) -> List[Shape]:
    return [(c != cut, [[(x * k + dx, y * k + dy) for x, y in p] for p in polys]) for c, polys in shapes]


def known(name: str) -> bool:
    return shapes_of(name) is not None


@lru_cache(maxsize=512)
def shapes_of(name: str) -> Optional[tuple]:
    """What to paint for a symbol, in order; None for a name with no drawing here."""
    name = ALIASES.get(name, name)
    if name in GLYPHS:
        return tuple(_parse(GLYPHS[name], WIDTH))
    base, _, badge = name.partition(".badge.")
    if badge:
        body, mark = shapes_of(base), shapes_of(badge) or shapes_of(badge.partition(".")[0])
        if body is None:
            return None
        disc = [(True, [_arc(18, 18, 7.4, 0, 360)[:-1]])]
        return tuple(_scaled(list(body), 0.88, 0, 0) + (disc + _scaled(list(mark), 0.46, 12.5, 12.5) if mark else []))
    for end, ring in ((".circle.fill", "D 12,12,11"), (".square.fill", "B 2,2,20,20,4.5"),
                      (".triangle.fill", "F 12,1.5 23,21.5 1,21.5"), (".circle", "C 12,12,10"),
                      (".square", "R 3,3,18,18,4"), (".triangle", "P 12,3 21.5,20.5 2.5,20.5")):
        if name.endswith(end):
            inner = shapes_of(name[:-len(end)])
            if inner is None:
                return None
            k, dy = (0.42, 9.0) if "triangle" in end else (0.56, 12 - 12 * 0.56)
            return tuple(_parse(ring, 1.7) + _scaled(list(inner), k, 12 - 12 * k, dy, cut=end.endswith("fill")))
    if name.endswith(".circle.dotted"):
        inner = shapes_of(name[:-len(".circle.dotted")])
        return tuple(_parse(GLYPHS["circle.dashed"], 1.7) + _scaled(list(inner), 0.56, 5.28, 5.28)) if inner else None
    if name.endswith(".slash"):
        inner = shapes_of(name[:-len(".slash")])
        return None if inner is None else inner + tuple(_parse("-L 5,2.5 21.5,19; L 3.5,3.5 20.5,20.5", WIDTH))
    if name.endswith(".fill"):                            # no solid form of its own: the outline, filled in
        inner = shapes_of(name[:-len(".fill")])
        return inner
    return None


# ======================================================================= pixels

def _coverage(polygons: list, n: int) -> List[float]:
    """How much of each pixel of an n x n picture of the grid some polygons cover (nonzero winding)."""
    k, fine = n / 24.0, 4
    out = [0.0] * (n * n)
    edges = []
    for p in polygons:
        for (x0, y0), (x1, y1) in zip(p, p[1:] + p[:1]):
            if y0 != y1:
                edges.append((x0 * k, y0 * k, x1 * k, y1 * k))
    for row in range(n * fine):
        y = (row + 0.5) / fine
        hits = sorted((x0 + (y - y0) * (x1 - x0) / (y1 - y0), 1 if y1 > y0 else -1) for x0, y0, x1, y1 in edges
                      if min(y0, y1) <= y < max(y0, y1))
        wind, start, base = 0, 0.0, row // fine * n
        for x, d in hits:
            if wind == 0:
                start = x
            wind += d
            if wind == 0:
                a, b = max(0.0, start), min(float(n), x)
                i = int(a)
                while i < b and i < n:
                    out[base + i] += (min(b, i + 1) - max(a, i)) / fine
                    i += 1
    return out


@lru_cache(maxsize=256)
def picture(name: str, n: int, color: Tuple[float, float, float] = (0.0, 0.0, 0.0)) -> Optional[bytes]:
    """A symbol as n x n pixels, RGBA."""
    shapes = shapes_of(name)
    if shapes is None:
        shapes = tuple(_parse(GLYPHS["circle.dashed"], WIDTH))        # something is there, though not what
    alpha = [0.0] * (n * n)
    for cut, polygons in shapes:
        for i, c in enumerate(_coverage(polygons, n)):
            if c > 0:
                c = min(1.0, c)
                alpha[i] = alpha[i] * (1 - c) if cut else alpha[i] + c - alpha[i] * c
    rgb = bytes(int(round(255 * c)) for c in color)
    return b"".join(rgb + bytes((int(round(255 * a)),)) for a in alpha)
